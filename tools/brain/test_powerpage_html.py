"""Power Test's page itself (#884, powerpage/index.html): its colours are the app's, and it holds and loads nothing it should not.
How it looks and that new steps appear by themselves is looked at in a browser (docs/agents/power-page.md, "After a change")."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def read(*path):
    with open(os.path.join(HERE, *path), encoding='utf-8') as f:
        return f.read()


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
