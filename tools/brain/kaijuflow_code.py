"""KaijuFlow's own code, run for a brain tool (ADR 0015: the tools read what KaijuFlow wrote, or run its own code;
never a Python copy of one of its rules). One `node` per call, from the repository, its TypeScript run by tsx (a
dev dependency: `npm ci` at the root first), so the answer is the checked-out commit's rule.
"""
import json
import os
import subprocess

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def call(module, function, calls):
    """[`function(*args)` for each `args` in `calls`], `function` exported by KaijuFlow's `src/<module>.ts`, its
    arguments and results as JSON. Raises RuntimeError when node cannot run it."""
    script = (f"import {{ {function} as f }} from './src/{module}.ts';"
              "let s = ''; for await (const c of process.stdin) s += c;"
              "console.log(JSON.stringify(JSON.parse(s).map(a => f(...a))));")
    try:
        r = subprocess.run(['node', '--import', 'tsx', '--input-type=module', '-e', script], cwd=REPO, input=json.dumps(calls),
                           capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"Codename: Kaiju's {function} could not run: {e}") from e
    if r.returncode != 0 and "Cannot find package 'tsx'" in r.stderr:
        raise RuntimeError(f"Codename: Kaiju's {function} could not run: tsx could not load; "
                           f"run `npm ci` in {REPO} first (tsx is a dev dependency)")
    if r.returncode != 0:
        raise RuntimeError(f"Codename: Kaiju's {function} could not run: {(r.stderr or r.stdout).strip().splitlines()[-1:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])
