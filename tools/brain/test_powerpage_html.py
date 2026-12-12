"""Power Test's page itself (#884, powerpage/index.html): its colours are the app's, it holds and loads nothing it should not, and
its script, run in node with a stand-in for the browser's page, shows the newest piece at each place and the answers as they are.
That its script knows powerpage.py's words is held in test_powerpage_send.py (ScriptWordsTest). How it looks and that new steps appear by themselves is looked at in a browser (docs/agents/power-page.md, "After a change")."""
import datetime
import json
import os
import re
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def read(*path):
    with open(os.path.join(HERE, *path), encoding='utf-8') as f:
        return f.read()


# The page's script with only as much of a browser as it uses. Gives for each element with an id every node in it: its tag,
# class and words. `press` is the id of a button pressed once the documents are there.
HOOK = r"""
class Node {
  constructor(tag = '') { Object.assign(this, {tagName: tag.toUpperCase(), className: '', kids: [], dataset: {}, style: {}, hidden: false}); }
  append(...kids) { this.kids.push(...kids); }
  replaceChildren(...kids) { this.kids = kids; }
  get textContent() { return this.kids.map(k => k instanceof Node ? k.textContent : String(k)).join(''); }
  set textContent(words) { this.kids = [words]; }
  get all() { return this.kids.flatMap(k => k instanceof Node ? [k, ...k.all] : []); }
  setAttribute() {} addEventListener() {} focus() {}
}
const {script, documents, press, title} = JSON.parse(require('fs').readFileSync(0, 'utf8')), at = {};
let push;
Object.assign(globalThis, {Node, setInterval() {}, setTimeout() {}, clearTimeout() {}, CSS: {escape: x => x},
  document: {title, activeElement: null, querySelector: () => null, getElementById: id => at[id] ||= new Node(), createElement: tag => new Node(tag)},
  window: {claude: {use: async () => ({collection: () => ({onSnapshot: f => { push = f; }})})}}});
require('vm').runInThisContext(script);
setImmediate(() => {
  push({docs: documents.map(d => ({data: () => d})), empty: !documents.length});
  if (press) Object.values(at).flatMap(n => n.all).find(n => n.id === press).onclick();
  const told = n => ({tag: n.tagName, cls: n.className, words: n.textContent, hidden: n.hidden});
  process.stdout.write(JSON.stringify(Object.fromEntries(Object.entries(at).map(([id, n]) => [id, [told(n), ...n.all.map(told)]]))));
});
"""


def shown(documents, press=None, title='Skip a copy (made up)'):
    """{id: [{tag, cls, words, hidden}]}: what the page shows when it holds these documents, [{'sent', 'pieces'}]."""
    if not shutil.which('node'):
        raise AssertionError("node is needed to run the page's script (npm run check installs it)")
    script = re.search(r'<script>(.*?)</script>', read('powerpage', 'index.html'), re.S)[1]
    done = subprocess.run(['node', '-e', HOOK], input=json.dumps({'script': script, 'documents': documents, 'press': press, 'title': title}),
                          capture_output=True, text=True, timeout=30, check=False)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


def words(nodes, tag=None, cls=None):
    """The words of the nodes with that tag, or that class."""
    return [n['words'] for n in nodes if (not tag or n['tag'] == tag) and (not cls or cls in n['cls'].split())]


class ScriptTest(unittest.TestCase):
    def now(self, **more):
        return {'n': 0, 'what': 'now', 'ticket': 900, 'stage': 'It is being built', 'waits': [], 'missing': [], 'lines': [], 'tests': [], 'runs': [], **more}

    def line(self, number, answer):
        return {'id': f'L{number}', 'number': number, 'see': f'Lamp {number}', 'was': [], 'fooled': ['x'], 'after_merge': '', 'answer': answer, 'wanted': 'A light',
                'got': 'It lit', 'when': '2026-12-12T06:30:00Z', 'run': 1, 'why': 'nobody looked', 'let_in': False}

    def test_the_newest_piece_at_each_place_is_shown_once(self):
        step = {'n': 5, 'what': 'step', 'run': 1, 'when': '2026-12-12T06:30:00Z'}
        old = {'sent': '2026-12-12T12:00:00.000Z', 'pieces': [self.now(stage='The old one'), {**step, 'words': 'The lamp was hit'}]}
        new = {'sent': '2026-12-12T12:00:01.000Z', 'pieces': [self.now(stage='The new one'), {**step, 'words': 'The lamp was lit'}]}
        for documents in ([old, new], [new, old], [old, new, new]):
            page = shown(documents)
            self.assertEqual(page['stage'][0]['words'], 'The new one')
            self.assertEqual(page['name'][0]['words'], 'Ticket 900: Skip a copy')
            self.assertEqual([w[-16:] for w in words(page['testing-in'], cls='step')], ['The lamp was lit'])

    def test_only_a_yes_is_a_yes(self):
        answers = ['yes', 'no', 'not checked', 'Yes, I think', '', None]
        page = shown([{'sent': '2026-12-12T12:00:00.000Z', 'pieces': [self.now(lines=[self.line(i, a) for i, a in enumerate(answers, 1)], runs=[{'run': 1, 'how': 'passed'}])]}])
        self.assertEqual(words(page['results-in'], cls='pill'), ['Yes', 'No'] + ['Not checked'] * 4)
        self.assertEqual((len(words(page['results-in'], cls='yes')), len(words(page['results-in'], cls='no'))), (1, 1))
        self.assertIn('1 yes, 1 no, 4 not checked', page['track'][0]['words'])

    def test_a_test_gone_quiet_is_said(self):
        for minutes, how, quiet in ((1, '', False), (4, '', True), (4, 'passed', False)):
            with self.subTest(minutes=minutes, how=how):
                sent = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)
                page = shown([{'sent': sent.isoformat(timespec='milliseconds').replace('+00:00', 'Z'), 'pieces': [self.now(runs=[{'run': 1, 'how': how}])]}])
                self.assertEqual((not page['quiet'][0]['hidden'], page['quiet'][0]['words'].startswith('Nothing heard since')), (quiet, quiet))

    def test_what_the_owner_changed_stands_beside_their_yes(self):
        page = shown([{'sent': '2026-12-12T12:00:00.000Z', 'pieces': [self.now(yes={'state': 'missing', 'when': None, 'why': '', 'changes': [{'when': '2026-12-12T06:30:00Z', 'words': 'Every lamp'}]})]}])
        self.assertIn('Every lamp', page['yes-in'][0]['words'])


class PageFileTest(unittest.TestCase):
    def setUp(self):
        self.html = read('powerpage', 'index.html')

    def test_its_colours_are_the_apps(self):
        light, dark = read('..', '..', 'ui', 'src', 'app', 'tokens.css').split('@media (prefers-color-scheme: dark)')
        light, dark = (dict(re.findall(r'--([\w-]+): (#\w+);', part)) for part in (light, dark))
        mine = re.findall(r'--([\w-]+):light-dark\((#\w+),(#\w+)\)', self.html)
        self.assertGreater(len(mine), 10)
        for name, *colours in mine:
            with self.subTest(name=name):
                self.assertEqual(colours, [light.get(name), dark.get(name)])
        rest = re.sub(r'--[\w-]+:light-dark\([^)]*\)', '', self.html.split('</style>')[0])
        self.assertEqual(re.findall(r'[:,( ](#[0-9a-f]{3,8})\b(?=[;},) ])', rest), [], 'a colour that is not one of the app\'s')

    def test_it_loads_only_its_fonts_and_puts_nothing_in_as_markup(self):
        self.assertEqual(set(re.findall(r'https?://([^/"\s]+)', self.html)), {'fonts.googleapis.com'})
        self.assertEqual(re.findall(r'innerHTML|outerHTML|insertAdjacentHTML|document\.write', self.html), [])


if __name__ == '__main__':
    unittest.main()
