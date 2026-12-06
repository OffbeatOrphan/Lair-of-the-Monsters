"""Tests for videolength.py (#611): a video's length read from its first bytes, on real files (fixtures/2026-12-06-video-lengths/).
    python3 -I -m unittest discover -s tools/brain -p 'test_videolength.py'
"""
import os
import unittest

import videolength

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-06-video-lengths')


def video(name):
    with open(os.path.join(FOLDER, name), 'rb') as f:
        return f.read()


class VideoLengthTest(unittest.TestCase):
    def test_a_matroska_files_length_is_read(self):
        self.assertEqual(videolength.seconds(video('film.mkv')), 190.0)

    def test_an_mp4_files_length_is_read_when_it_comes_first(self):
        self.assertEqual(videolength.seconds(video('front.mp4')), 190.0)
        self.assertEqual(videolength.seconds(video('front.mp4')[:200]), 190.0)  # a film's moov is longer than what is read

    def test_a_length_the_first_bytes_do_not_hold_is_not_known(self):
        data = video('end.mp4')
        self.assertIsNone(videolength.seconds(data[:data.index(b'moov') - 4]))
        self.assertIsNone(videolength.seconds(video('piped.mkv')))
        self.assertIsNone(videolength.seconds(video('fragmented.mp4')))

    def test_bytes_that_are_no_video_or_are_cut_anywhere_never_break_it(self):
        for data in (b'', b'\0' * 4096, b'RIFF' + b'\xff' * 100, b'\x47' + b'\0' * 187):
            self.assertIsNone(videolength.seconds(data))
        for name in ('film.mkv', 'front.mp4', 'fragmented.mp4'):
            data = video(name)
            for n in range(0, 1500):
                self.assertIn(videolength.seconds(data[:n]), (None, 190.0), f'{name} cut at {n}')


if __name__ == '__main__':
    unittest.main()
