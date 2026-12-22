Captured for the Case log `check-miss-import-wait-fa960df0` (#1216, #287): X-Men: Days of Future Past in the quick check `2026-12-20T173255Z-quick-check`. The folder is the check's own evidence folder (`evidence.save`, #280), kept as written less `settings.json`, `pool.jsonl` and `diagnosis.json`; its three logs run through `brainreport.scrub_text` (nothing changed). `answers/` keeps only one search answer of each indexer that links the failed release (altHUB's `5193c385…`, its IMDb search; NinjaCentral's `c45bb66b…`, its name search from offset 98), each cut to its `<item>`s titled with the release, the poster set to `poster@example.invalid`, and the release's two NZBs (stored as `89be9ef9…` and `db0ca10b…` in the capture), each cut to five of its 265 files (`.par2`, `.part001.rar`, `.part002.rar`, `.part199.rar`, `.vol000+001.par2`) and scrubbed for a public repository with `tests/fixtures/nzbs/scrub.py` (13 MB and 7.8 MB to 4 KB each): message-ids replaced by `f<file>-<segment>@fixture` (a number's second posting `f<file>-<segment>.2@fixture`), posters by `poster@example.invalid`, five segment numbers kept a file with every posting of each. The subjects, dates, groups, numbers and byte counts are as the indexers gave them. An indexer's download link names the account (`&i=<user id>`), so every link token in the folder (the answers' and KaijuFlow's log's) is re-encoded with `i=0`, and each NZB is renamed to the key its new link gives (altHUB's `a0aed7f6…`, NinjaCentral's `24f7258d…`), its `.meta.json` request and `standin.log` line with it.

| Folder | Source | What happened |
|---|---|---|
| `01-x-men-days-of-future-past` | `X-Men.Days.of.Future.Past.2014.UHD.BluRay.2160p.DTS-HD.MA.7.1.HEVC.REMUX-FraMeSToR` (check miss; DepraveD played) | A RAR set of 255 volumes, on altHUB and on NinjaCentral. altHUB's NZB (`a0aed7f6…`) lists two postings of 198 of its 255 RAR volumes (and of the `.par2`) under one `<file>` each: every segment number twice, with message-ids from two posting runs. Listed: 93,227,486,247 bytes (AltMount's `file_size`); counted once per number: 52,517,292,772. NinjaCentral's (`24f7258d…`) lists each number once: 52,511,126,840. The Play-time check passed altHUB's Source (`verified_stored`), Unscramble left it as it came, and AltMount refused it: `RAR archive "…part001.rar" is truncated: followed 50842231357 of 90342049687 volume bytes across 255 of 255 volumes` (AltMount v0.4.0 sizes a file as the sum of its listed segments, and refuses a set it followed under 80% of). Its import_wait line names `"source": "altHUB"`; both NZBs name `part001.rar`, so `evidence.failed_nzb` picks altHUB's by that line (`SameFilesOnTwoIndexersTest` in `test_evidence.py`). In the fixture, altHUB's `.par2`, `part001.rar` and `part002.rar` keep both postings and `part199.rar` and the `.vol` par2 one. |

Cause present: the Clue `nzb-segments-listed-twice` (yes). Absent: The Iron Giant's PoF in `../2026-12-03-rar-part-names/07-the-iron-giant` (a refused RAR import, each number once; its NZB is scrubbed the same way from the same full check's capture).

To cut it again, from the repo root, with the capture's folder and a new folder for the fixture (the script writes its cut NZBs beside itself before scrubbing them):

```python
"""Cut the X-Men capture into the #1216 fixture. Usage: python3 -I trim.py <capture folder> <fixture folder> <repo>"""
import json, os, re, shutil, subprocess, sys
src, dst, repo = sys.argv[1:]
sys.path.insert(0, os.path.join(repo, 'tools/brain'))
import brainreport as br  # noqa: E402

RELEASE = 'X-Men.Days.of.Future.Past.2014.UHD.BluRay.2160p.DTS-HD.MA.7.1.HEVC.REMUX-FraMeSToR'
FILES = ('.par2', '.part001.rar', '.part002.rar', '.part199.rar', '.vol000+001.par2')
KEEP = {'althub': ('5193c38519fd5f99004be1276b7db85729cdd70ebf26a36f54f09ce30d051b7d',
                   '89be9ef951683c78e6d2b527998c2db926746ee7986a93ac4ba65f4b3bf83502'),
        'ninjacentral': ('c45bb66b1a2d614e938aaf67bfe6fc310f29519fe63b77b07daebbac7432302b',
                         'db0ca10bd35822a21612b16631fca2c182f5466f0a395c38ed91ae7fc3c14a7a')}

os.makedirs(os.path.join(dst, 'logs'), exist_ok=True)
for name in ('evidence.json', 'steps.jsonl'):
    shutil.copyfile(os.path.join(src, name), os.path.join(dst, name))
for name in ('kaijuflow-test.log', 'altmount-kf-test.log', 'standin.log'):
    text = open(os.path.join(src, 'logs', name), encoding='utf-8').read()
    clean = br.scrub_text(text)
    print(name, 'changed by scrub_text' if clean != text else 'unchanged by scrub_text')
    open(os.path.join(dst, 'logs', name), 'w', encoding='utf-8').write(clean)

for slug, (search, nzb) in KEEP.items():
    a, b = os.path.join(src, 'answers', slug), os.path.join(dst, 'answers', slug)
    os.makedirs(b, exist_ok=True)
    body = open(os.path.join(a, search + '.body'), encoding='utf-8').read()
    first = body.index('<item>')
    items = [i for i in re.findall(r'<item>.*?</item>\n*', body, re.S) if f'<title>{RELEASE}</title>' in i]
    items = [re.sub(r'(name="poster" value=")[^"]*', r'\1poster@example.invalid', i) for i in items]
    end = body.rindex('</item>') + len('</item>')
    open(os.path.join(b, search + '.body'), 'w', encoding='utf-8').write(body[:first] + ''.join(items) + body[end:].lstrip('\n'))
    print(slug, search[:8], len(items), 'items')
    nzb_text = open(os.path.join(a, nzb + '.body'), encoding='utf-8').read()
    kept = [f for f in re.findall(r'<file .*?</file>\n?', nzb_text, re.S)
            if any(f'{RELEASE}{x}&quot;' in f for x in FILES)]
    start, stop = nzb_text.index('<file '), nzb_text.rindex('</file>') + len('</file>\n')
    cut = os.path.join(os.path.dirname(os.path.abspath(__file__)), slug + '.nzb')
    open(cut, 'w', encoding='utf-8').write(nzb_text[:start] + ''.join(kept) + nzb_text[stop:])
    subprocess.run(['python3', '-I', os.path.join(repo, 'tests/fixtures/nzbs/scrub.py'), cut, os.path.join(b, nzb + '.body')], check=True)
    for key in (search, nzb):
        shutil.copyfile(os.path.join(a, key + '.meta.json'), os.path.join(b, key + '.meta.json'))
    print(slug, nzb[:8], len(kept), 'files')
# An indexer's download link names the account (&i=<user id>): each link token is re-encoded with i=0, and each NZB
# renamed to the key its new link gives (indexer_standin.cache_key), with its .meta.json request and standin.log line.
import base64, indexer_standin  # noqa: E402


def stand_in(token):
    url = base64.urlsafe_b64decode(token + '=' * (-len(token) % 4)).decode()
    new = re.sub(r'([?&]i=)[^&]*', r'\g<1>0', url)
    return token if new == url else base64.urlsafe_b64encode(new.encode()).decode().rstrip('=')


tokens = {}
for root, _, names in os.walk(dst):
    for name in names:
        path = os.path.join(root, name)
        text = open(path, encoding='utf-8').read()
        new = re.sub(r'(/nzb/)([A-Za-z0-9_-]{20,})', lambda m: m.group(1) + tokens.setdefault(m.group(2), stand_in(m.group(2))), text)
        if new != text:
            open(path, 'w', encoding='utf-8').write(new)
standin_log = os.path.join(dst, 'logs', 'standin.log')
for slug in KEEP:
    for old, new in tokens.items():
        was, now = (indexer_standin.cache_key('nzb', [('token', t)]) for t in (old, new))
        folder = os.path.join(dst, 'answers', slug)
        if was == now or not os.path.exists(os.path.join(folder, was + '.body')):
            continue
        for ext in ('.body', '.meta.json'):
            os.rename(os.path.join(folder, was + ext), os.path.join(folder, now + ext))
        for path in (os.path.join(folder, now + '.meta.json'), standin_log):
            text = open(path, encoding='utf-8').read()
            open(path, 'w', encoding='utf-8').write(text.replace(f'{slug} nzb {was[:12]}', f'{slug} nzb {now[:12]}')
                                                    .replace(f'"nzb {was[:12]}"', f'"nzb {now[:12]}"'))
        print(slug, was[:8], '->', now[:8])
```
