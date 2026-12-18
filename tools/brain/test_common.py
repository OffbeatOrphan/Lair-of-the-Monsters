import os, sys, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common

PUBLIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'ui', 'public')


class NoticeVideoTest(unittest.TestCase):
    """The videos the app serves in place of a title's: told by their size, and never counted as a play."""

    def test_each_is_known_by_the_size_of_the_app_s_file(self):
        for name, size in (('nzb_failure_video.mp4', common.FAILURE_SIZE), ('open_title_again_video.mp4', common.OPEN_AGAIN_SIZE)):
            self.assertEqual(os.path.getsize(os.path.join(PUBLIC, name)), size, name)

    def test_neither_is_a_play(self):
        for size, note in ((common.FAILURE_SIZE, 'failure video'), (common.OPEN_AGAIN_SIZE, 'open the title again video')):
            answer = (206, {'Content-Range': f'bytes 0-65535/{size}'}, b'x' * 65536, {'ready': 0.1})
            with mock.patch.object(common, 'get', return_value=answer):
                played = common.play_stream({'name': 'x', 'title': 'x', 'url': 'http://127.0.0.1:9/x'})
            self.assertEqual((played['plays'], played['note']), (False, note))


if __name__ == '__main__':
    unittest.main()
