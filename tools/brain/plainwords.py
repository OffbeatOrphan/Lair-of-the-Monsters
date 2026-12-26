"""What users read is in plain English (#1155): finds the GLOSSARY's words in this Version's notes, the README, the install and
setup guides and the settings app's pages, with the messages the server gives them. A word on plain-words.txt, the names of
features, is fine. cleancopy.py asks it, so a Version with such a word is not ready.

    python3 -I tools/brain/plainwords.py [VERSION]      one line a find; exit 0 only when there is none

A word that is also everyone's (EVERYDAY) counts only with a capital in the middle of a sentence: "the newest Version".
In code only quoted words of two or more, and text between tags, are read, so a message put together in another way can slip by.
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
GUIDES = ('README.md', 'INSTALLATION.md', 'SETUP.md')
PAGES = ('ui/src/', 'src/routes/', 'src/setup/', 'src/status/', 'src/config/distributorSettings.ts')
EVERYDAY = {'Version', 'Release', 'Indexer', 'Player', 'Stream', 'Step', 'Entry', 'List', 'Title', 'Provider', 'Install', 'Update', 'Setup', 'Level'}


def _read(repo, path):
    with open(os.path.join(repo, path), encoding='utf-8') as f:
        return f.read()


def terms(glossary, names):
    """The GLOSSARY's words (each entry's bold head) that are not a feature's name."""
    heads = [h.strip().rstrip(':') for h in re.findall(r'(?m)^\*\*([^*\n]+)\*\*', glossary)]
    fine = {n.strip().lower() for n in names.splitlines() if n.strip() and not n.startswith('#')}
    return sorted({h for h in heads if h.lower() not in fine}, key=len, reverse=True)


def _blank(m):
    return re.sub(r'[^\n]', ' ', m[0])


def said(code):
    """Code with everything but the words it shows blanked out, its lines and columns kept."""
    code = re.sub(r'/\*.*?\*/', _blank, code, flags=re.S)
    code = re.sub(r'(?m)(?<![:\'"`\w])//.*$', _blank, code)
    out = re.sub(r'[^\n]', ' ', code)
    for m in re.finditer(r"'((?:[^'\\\n]|\\.)* (?:[^'\\\n]|\\.)*)'|\"([^\"\n]* [^\"\n]*)\"|`([^`]* [^`]*)`|>([^<>{}=;]*[A-Za-z][^<>{}=;]*)<", code):
        i = next(n for n in range(1, 5) if m[n] is not None)
        out = out[:m.start(i)] + re.sub(r'\$\{[^}]*\}', _blank, m[i]) + out[m.end(i):]
    return out


def look(text, words, allowed=()):
    """[(line, word)] of the `words` in a text."""
    if not words:
        return []
    for phrase in sorted(allowed, key=len, reverse=True):
        if ' ' in phrase:
            text = re.sub(re.escape(phrase), _blank, text, flags=re.I)
    found = []
    for m in re.finditer(r'(?<![\w-])(' + '|'.join(map(re.escape, words)) + r')(?:e?s)?(?![\w-])', text):
        if m[1] in EVERYDAY and not re.search(r'[a-z,)] \**$', text[max(0, m.start() - 6):m.start()]):
            continue
        if re.match(r'\W{0,3} in \d+\.\d+\.\d+', text[m.end():]):  # "called the Distributor in 0.4.0": what an older one said
            continue
        found.append((text.count('\n', 0, m.start()) + 1, m[0]))
    return found


def finds(repo, version, words_from=REPO):
    """The finds in `repo` (this one or a clean copy); the GLOSSARY and the features' names are this repo's."""
    names_text = _read(words_from, 'tools/brain/plain-words.txt')
    allowed = [n.strip() for n in names_text.splitlines() if n.strip() and not n.startswith('#')]
    words = terms(_read(words_from, 'GLOSSARY.md'), names_text)
    files = subprocess.run(['git', '-C', repo, 'ls-files'], capture_output=True, text=True, check=True).stdout.splitlines()
    out = []
    for path in files:
        if path in GUIDES or path == f'release/notes/{version}.md':
            text = _read(repo, path)
        elif path.startswith(PAGES) and path.endswith(('.ts', '.tsx')):
            text = said(_read(repo, path))
        else:
            continue
        out += [f"{path}:{line}: our own word \"{word}\": say it in plain English, or ask the owner whether it names a feature" for line, word in look(text, words, allowed)]
    return out


def main(argv):
    version = argv[0] if argv else json.loads(_read(REPO, 'package.json'))['version']
    got = finds(REPO, version)
    print('\n'.join(got + [f'{len(got)} found' if got else 'nothing found']))
    return 1 if got else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
