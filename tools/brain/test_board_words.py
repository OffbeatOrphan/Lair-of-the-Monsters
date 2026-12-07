"""Tests for board_words.py: the status board's shared words (#501): times in the 12-hour clock in US Central, plain
words from markdown, what a ticket is for (never cut off), and what-to-say text with its commands in code.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_words.py'
"""
import unittest

import board_words as w


class Times(unittest.TestCase):
    def test_a_time_is_said_in_the_12_hour_clock_in_us_central(self):
        self.assertEqual(w.clock('2026-12-03T02:14:00Z'), '8:14 PM')  # CST, UTC-6, the evening before
        self.assertEqual(w.clock('2026-07-01T17:05:00Z'), '12:05 PM')  # CDT, UTC-5
        self.assertEqual(w.clock('2026-12-02T06:00:00Z'), '12:00 AM')
        self.assertEqual(w.clock('not a time'), '')

    def test_a_day_and_time_names_the_day(self):
        self.assertEqual(w.day_clock('2026-12-03T02:14:00Z'), 'Dec 2, 8:14 PM')

    def test_ago(self):
        self.assertEqual(w.ago('2026-12-02T23:00:00Z', '2026-12-02T23:50:00Z'), '50 min ago')
        self.assertEqual(w.ago('2026-12-02T23:49:40Z', '2026-12-02T23:50:00Z'), 'just now')


class Purpose(unittest.TestCase):
    def test_first_sentence_of_what_or_why(self):
        self.assertEqual(w.purpose('Part of #183. From the retro.\n\n## Why\n\nOwner said so. Then more.'), 'Owner said so.')
        self.assertEqual(w.purpose('## What\n\nA **status board**: a [page](http://x) that `runs`.\n'),
                         'A status board: a page that runs.')
        self.assertEqual(w.purpose(''), '')
        self.assertEqual(w.purpose('## Where\n\nKaijuFlow.\n\n## What\n\nThe list keeps one order.'), 'The list keeps one order.')
        self.assertEqual(w.purpose('## Component\n\nBrain tools.'), '')
        self.assertEqual(w.purpose('KaijuFlow. Grilled on Monday in a file.\n\n## Why\n\nA long why.\n\n'
                                   '## What to build\n\n- Auto-play is fixed: always on.\n- More.'),
                         'Auto-play is fixed: always on.')  # #451: the first item of "What to build"
        self.assertEqual(w.purpose('KaijuFlow. Grilled on Monday in a file.'), 'Grilled on Monday in a file.')

    def test_nothing_is_cut_off(self):
        long = 'word ' * 100
        self.assertEqual(w.purpose('## What\n\n' + long), long.strip())  # #501: nothing ever cut off with "…"


class Say(unittest.TestCase):
    def test_words_to_say_show_their_command_in_code_and_are_escaped(self):
        self.assertEqual(w.say('Type in a new session: `work on #490` (a <grilling>)'),
                         'Type in a new session: <code>work on #490</code> (a &lt;grilling&gt;)')
        self.assertEqual(w.say('`<b>`'), '<code>&lt;b&gt;</code>')
        self.assertEqual(w.say(None), '')


if __name__ == '__main__':
    unittest.main()
