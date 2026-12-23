"""Fast local pre-push guard (~2-5 seconds; the first Rust or UI build takes minutes) for Codename: Kaiju.

Catches mechanical mistakes before they waste a 10-minute GitHub CI run:
  1. Syntax check (`node --check`) on changed .mjs/.js files (catches merge-conflict typos in integration tests).
  2. Clean-copy word/ticket/ADR check (`cleansearch.py` in repo-written mode) + `plainwords.py` on changed app/test files.
  3. Byte-compare guard (`tests/unit/byte-compare-guard.test.ts`) and fixed-sleep guard (`tests/unit/test-sleep-guard.test.ts`)
     when any test file changed.
  4. TypeScript test typecheck (`npm run typecheck:tests`) when any .ts file changed.
  5. Python compile & lint check (`py_compile`, plus `ruff check` when `ruff` is on PATH) on changed .py files.
  6. UI build (`npm --prefix ui run build`: colour check, UI TypeScript, Vite build) when any ui/ file changed or was
     deleted and ui/node_modules exists, so a UI build break such as TS6133 fails here and not on GitHub; without
     ui/node_modules it says that it skipped the build.
  7. `cargo fmt --check` and `cargo check --workspace --tests` in distributor/rust/ when a Rust file there (.rs, .toml or
     Cargo.lock) changed or was deleted. ~/.cargo/bin is looked in first, as a shell older than the Rust install has it
     nowhere on its PATH; without cargo it says that it skipped them.

    python3 -I tools/brain/fast_guard.py [--base origin/main] [--files path1 path2 ...]
    npm run check:fast

Exit 0 when all fast checks pass, 1 with plain-English failure lines otherwise.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, 'tools', 'brain'))  # python3 -I leaves it off sys.path
import cleancopy  # noqa: E402
import cleansearch  # noqa: E402
import plainwords  # noqa: E402

UI_BUILD = ['npm', '--prefix', 'ui', 'run', 'build']
RUST = 'distributor/rust'
CARGO_CHECKS = (['cargo', 'fmt', '--check'], ['cargo', 'check', '--workspace', '--tests'])


def _git_paths(repo, base, diff_filter, untracked):
    paths = set()
    for args in (
        ['diff', '--name-only', f'--diff-filter={diff_filter}', f'{base}...HEAD'],
        ['diff', '--name-only', f'--diff-filter={diff_filter}', '--cached'],
        ['diff', '--name-only', f'--diff-filter={diff_filter}'],
        *([['ls-files', '--others', '--exclude-standard']] if untracked else []),
    ):
        r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            paths.update(p.strip() for p in r.stdout.splitlines() if p.strip())
    return paths


def changed_files(repo, base='origin/main'):
    """Sorted list of existing repo-relative paths changed vs `base` (committed, staged, or unstaged)."""
    return sorted(p for p in _git_paths(repo, base, 'ACMR', True) if os.path.isfile(os.path.join(repo, p)))


def deleted_files(repo, base='origin/main'):
    """Sorted list of repo-relative paths deleted vs `base` (committed, staged, or unstaged) that are gone from disk: they
    have nothing to read, but a deleted ui/ file can still break the UI build."""
    return sorted(p for p in _git_paths(repo, base, 'D', False) if not os.path.exists(os.path.join(repo, p)))


def ui_changed(files, deleted=()):
    """Whether any changed or deleted file is under ui/ (step 6)."""
    return any(rel.startswith('ui/') for rel in (*files, *deleted))


def rust_changed(files, deleted=()):
    """Whether any changed or deleted file is a Rust file of the workspace: source, a .toml or Cargo.lock (step 7)."""
    return any(rel.startswith(RUST + '/') and (rel.endswith(('.rs', '.toml')) or os.path.basename(rel) == 'Cargo.lock')
               for rel in (*files, *deleted))


def cargo_path():
    """PATH with ~/.cargo/bin, where rustup puts cargo, in front."""
    return os.pathsep.join(p for p in (os.path.expanduser('~/.cargo/bin'), os.environ.get('PATH')) if p)


def check_clean_app_files(repo, files):
    """Run cleansearch in repo-written mode (same strictness as cleancopy's repo check: catches #NNN, ADR NNNN, tools/brain)
    on changed files that ship in the clean app copy."""
    app_files = []
    for p in files:
        try:
            if cleancopy.in_app(p):
                app_files.append(p)
        except cleancopy.Stop:
            return [f'{p}: not listed in tools/brain/cleancopy.py APP or LAIR']
    if not app_files:
        return []
    finds = {}
    look = cleansearch._Look(finds)
    look.written = True
    look.in_repo = True
    for rel in app_files:
        full = os.path.join(repo, rel)
        with open(full, 'rb') as f:
            data = f.read()
        try:
            data = cleancopy.edited(rel, data)
        except cleancopy.Stop as e:
            return [str(e)]
        look.bytes(f'a file name, {rel}', '', rel.encode('utf-8', 'surrogateescape'))
        look.file(rel, rel, data)
    return list(finds)


def check_plain_words(repo, files):
    """Run plainwords check on the repo when user-facing files changed."""
    if not any(p.startswith(('ui/src/', 'src/routes/', 'release/notes/')) or p in ('README.md', 'INSTALLATION.md', 'SETUP.md', 'DEVELOPING.md') for p in files):
        return []
    try:
        with open(os.path.join(repo, 'package.json'), encoding='utf-8') as f:
            version = json.loads(f.read()).get('version', '0.0.0')
        return plainwords.finds(repo, version)
    except Exception as e:  # noqa: BLE001
        return [f'plainwords check failed: {e}']


def _run(argv, cwd, env=None, timeout=180):
    r = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if r.returncode == 0:
        return None
    out = '\n'.join(part.strip() for part in (r.stdout, r.stderr) if part and part.strip()) or f'exit {r.returncode}'
    return f"{' '.join(argv)} failed:\n{out}"


def run_checks(repo, files, deleted=()):
    """Returns list of failure messages (empty list = all fast checks passed). `deleted`: paths gone from disk, for steps 6 and 7."""
    failures = []
    if not files and not deleted:
        return failures

    # 1. JS / MJS syntax check (catches duplicate lines / merge-conflict syntax errors in integration tests in 20 ms)
    for rel in files:
        if rel.endswith(('.mjs', '.js', '.cjs')):
            err = _run(['node', '--check', rel], repo)
            if err:
                failures.append(err)

    # 2. Python syntax & lint check on changed brain/release/installer Python files
    py_files = [rel for rel in files if rel.endswith('.py')]
    if py_files:
        err = _run([sys.executable, '-m', 'py_compile', *py_files], repo)
        if err:
            failures.append(err)
        elif shutil.which('ruff'):
            err = _run(['ruff', 'check', *py_files], repo)
            if err:
                failures.append(err)
        if any(rel.startswith('tools/brain/test_') for rel in py_files) and os.path.isfile(os.path.join(repo, 'tools/brain/test_small_test.py')):
            err = _run([sys.executable, '-I', '-m', 'unittest', 'discover', '-s', 'tools/brain', '-p', 'test_small_test.py'], repo)
            if err:
                failures.append(err)

    # 3. Clean-copy word / ticket / ADR / tools-path check on changed app files
    clean_finds = check_clean_app_files(repo, files)
    if clean_finds:
        failures.append('cleansearch found private/Lair words in app files:\n  ' + '\n  '.join(clean_finds))

    plain_finds = check_plain_words(repo, files)
    if plain_finds:
        failures.append('plainwords found internal glossary terms in user-facing files:\n  ' + '\n  '.join(plain_finds))

    has_node_modules = os.path.isdir(os.path.join(repo, 'node_modules'))

    # 4. Deterministic test guards when any tests/ file changed
    if has_node_modules and any(rel.startswith('tests/') for rel in files):
        guards = [g for g in ('tests/unit/byte-compare-guard.test.ts', 'tests/unit/test-sleep-guard.test.ts')
                  if os.path.isfile(os.path.join(repo, g))]
        if guards:
            err = _run(['node', '--import', 'tsx', '--test', '--test-force-exit', *guards], repo)
            if err:
                failures.append(err)

    # 5. TypeScript test typecheck when any .ts file changed
    if has_node_modules and any(rel.endswith(('.ts', '.tsx')) for rel in files):
        err = _run(['npm', 'run', 'typecheck:tests'], repo)
        if err:
            failures.append(err)

    # 6. UI build (colour check + UI TypeScript + Vite build) when any ui/ file changed
    if os.path.isdir(os.path.join(repo, 'ui', 'node_modules')) and ui_changed(files, deleted):
        err = _run(UI_BUILD, repo)
        if err:
            failures.append(err)

    # 7. Rust format and type check (tests too) when a Rust file changed; a cold check builds every package first
    if rust_changed(files, deleted) and shutil.which('cargo', path=cargo_path()):
        for argv in CARGO_CHECKS:
            err = _run(argv, os.path.join(repo, RUST), env={**os.environ, 'PATH': cargo_path()}, timeout=900)
            if err:
                failures.append(err)

    return failures


def main(argv=None):
    ap = argparse.ArgumentParser(prog='fast_guard.py', description=__doc__)
    ap.add_argument('--repo', default=REPO)
    ap.add_argument('--base', default='origin/main')
    ap.add_argument('--files', nargs='*', help='Explicit repo-relative files to check instead of git diff')
    a = ap.parse_args(argv)
    files = list(a.files) if a.files is not None else changed_files(a.repo, a.base)
    deleted = [] if a.files is not None else deleted_files(a.repo, a.base)
    if not files and not deleted:
        print('fast_guard: no changed files to check.')
        return 0
    if ui_changed(files, deleted) and not os.path.isdir(os.path.join(a.repo, 'ui', 'node_modules')):
        print('fast_guard: UI build skipped: no ui/node_modules (run npm --prefix ui ci).')
    if rust_changed(files, deleted) and not shutil.which('cargo', path=cargo_path()):
        print('fast_guard: Rust checks skipped: no cargo (install Rust with rustup).')
    failures = run_checks(a.repo, files, deleted)
    if failures:
        print(f'fast_guard FAILED ({len(failures)} check(s) on {len(files)} file(s)):', file=sys.stderr)
        for msg in failures:
            print('---', file=sys.stderr)
            print(msg, file=sys.stderr)
        return 1
    print(f"fast_guard OK ({len(files)} changed file(s) checked{f', {len(deleted)} deleted' if deleted else ''}).")
    return 0


if __name__ == '__main__':
    sys.exit(main())
