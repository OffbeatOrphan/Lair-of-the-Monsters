"""Tests for backup.sh (#114, #312): it backs up the check folders of ~/kaijuflow-notes to its private repo, with no
recording store, and never touches a recording.
    python3 -I -m unittest discover -s tools/brain -p 'test_backup.py'
"""
import fcntl
import gzip
import json
import os
import subprocess
import unittest

from test_settings import tempdir

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backup.sh')
SECRET = 'sk-0123456789abcdef'


GIT_ID = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}


def git(cwd, *args):
    # Its own identity: CI's runner has no git user, so a commit here would exit 128.
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env=dict(os.environ, **GIT_ID)).stdout


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.home = tempdir(self)
        self.origin = os.path.join(self.home, 'origin.git')
        self.notes = os.path.join(self.home, 'kaijuflow-notes')
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', self.origin], check=True)
        subprocess.run(['git', 'clone', '-q', self.origin, self.notes], check=True, capture_output=True)
        self.env = dict(os.environ, HOME=self.home, KF_NOTES=self.notes, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
                        GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t', GIT_CONFIG_GLOBAL=os.devnull)
        self.env.pop('KF_STORE', None)
        self.write('brain-runs/2026-11-24T122253Z-quick-check/report.md', 'Fail: 1 of 5 titles failed.\n')
        self.write('recordings/kf-265/RECORDING.json', '{"old": true}\n')  # an old copy: the lead deletes it, not backup.sh
        git(self.notes, 'add', '-A')
        git(self.notes, 'commit', '-qm', 'start')
        git(self.notes, 'push', '-q', 'origin', 'HEAD')
        test_dir = os.path.join(self.home, 'kaijuflow-test')
        os.makedirs(test_dir)
        with open(os.path.join(test_dir, 'indexers.json'), 'w') as f:
            json.dump({'indexers': {'ninjacentral': {'name': 'NinjaCentral', 'apikey': SECRET}}}, f)

    def write(self, rel, text):
        path = os.path.join(self.notes, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)

    def backup(self, **env):
        return subprocess.run(['bash', SCRIPT], env=dict(self.env, **env), capture_output=True, text=True, timeout=60)

    def pushed(self, rel):
        return git(self.origin, 'show', f'HEAD:{rel}')

    def test_with_no_notes_clone_it_names_the_notes_repo_by_its_new_address(self):
        # go 4 of the split (#718): the notes repo is OffbeatOrphan/Lair-Notes; the folder keeps its name
        r = self.backup(KF_NOTES=os.path.join(self.home, 'nowhere'))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('git clone https://github.com/OffbeatOrphan/Lair-Notes ', r.stderr)
        self.assertNotIn('kaijuflow-notes', r.stderr.replace(self.home, ''))
        self.assertNotIn('ReyesPascal', r.stderr)

    def test_a_new_check_folder_is_pushed_with_no_store_and_the_recordings_untouched(self):
        self.write('brain-runs/2026-11-25T100000Z-quick-check/report.md', 'Pass: 0 fails in 5 titles.\n')
        r = self.backup()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.pushed('brain-runs/2026-11-25T100000Z-quick-check/report.md'), 'Pass: 0 fails in 5 titles.\n')
        self.assertEqual(self.pushed('recordings/kf-265/RECORDING.json'), '{"old": true}\n')
        with open(os.path.join(self.notes, 'recordings', 'kf-265', 'RECORDING.json')) as f:
            self.assertEqual(f.read(), '{"old": true}\n')

    def test_only_what_checks_write_goes_in_another_sessions_notes_stay_as_they_were(self):
        self.write('leads/2.md', 'saved')
        git(self.notes, 'add', '-A')
        git(self.notes, 'commit', '-qm', 'lead')
        self.write('leads/2.md', 'half writ')
        self.write('leads/3.md', 'staged by another session')
        git(self.notes, 'add', 'leads/3.md')
        self.write('grill-x.md', 'new')
        self.write('brain-runs/titles-played.json', '{}\n')
        self.write('diagnosis/cases/x.json', '{"case": 1}\n')  # a check's Case log
        os.remove(os.path.join(self.notes, 'brain-runs/2026-11-24T122253Z-quick-check/report.md'))
        r = self.backup()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(git(self.origin, 'ls-tree', '-r', '--name-only', 'main').split(),
                         ['brain-runs/titles-played.json', 'diagnosis/cases/x.json', 'leads/2.md', 'recordings/kf-265/RECORDING.json'])
        self.assertEqual(self.pushed('leads/2.md'), 'saved')
        self.assertEqual(git(self.notes, 'status', '--porcelain', '-uall'), ' M leads/2.md\nA  leads/3.md\n?? grill-x.md\n')
        self.assertIn('Nothing new', self.backup().stdout)

    def test_it_takes_its_turn_with_kf_save_notes(self):
        self.write('brain-runs/titles-played.json', '{}\n')
        with open(os.path.join(self.notes, '.git', 'kf-save-notes.lock'), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            p = subprocess.Popen(['bash', SCRIPT], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.addCleanup(p.stdout.close)
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(2)
            self.assertNotIn('titles-played', git(self.origin, 'ls-tree', '-r', '--name-only', 'main'))
        self.assertEqual(p.wait(30), 0)
        self.assertEqual(self.pushed('brain-runs/titles-played.json'), '{}\n')

    def test_what_another_machine_pushed_is_taken_in_first_with_a_file_staged(self):
        other = os.path.join(self.home, 'other')
        git(self.home, 'clone', '-q', self.origin, other)
        git(other, 'commit', '-q', '--allow-empty', '-m', 'from the other machine')
        git(other, 'push', '-q', 'origin', 'HEAD')
        self.write('leads/3.md', 'staged by another session')
        git(self.notes, 'add', 'leads/3.md')
        self.write('brain-runs/titles-played.json', '{}\n')
        r = self.backup()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('from the other machine', git(self.origin, 'log', '--format=%s', 'main'))
        self.assertEqual(self.pushed('brain-runs/titles-played.json'), '{}\n')
        self.assertEqual(git(self.notes, 'status', '--porcelain', '-uall'), 'A  leads/3.md\n')

    def test_a_key_in_a_case_log_stops_the_backup(self):
        self.write('diagnosis/cases/x.json', SECRET)
        self.assertIn('A value from indexers.json is in', self.backup().stderr)
        self.assertNotIn('diagnosis', git(self.origin, 'ls-tree', '-r', '--name-only', 'main'))

    def test_a_store_folder_is_never_mirrored(self):
        store = os.path.join(self.home, 'kaijuflow-test', 'store')
        os.makedirs(os.path.join(store, 'kf-189'))
        with open(os.path.join(store, 'kf-189', 'RECORDING.json'), 'w') as f:
            f.write('{}\n')
        r = self.backup(KF_STORE=store)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(os.listdir(os.path.join(self.notes, 'recordings')), ['kf-265'])

    def test_a_key_files_value_in_a_check_folder_stops_the_backup(self):
        self.write('brain-runs/2026-11-25T100000Z-quick-check/logs/standin.log', f'GET /api?apikey={SECRET}\n')
        r = self.backup()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('A value from indexers.json is in', r.stdout + r.stderr)
        self.assertNotIn('2026-11-25T100000Z-quick-check', git(self.origin, 'log', '--stat', 'HEAD'))

    def test_a_key_files_value_inside_a_compressed_answer_stops_the_backup(self):
        path = os.path.join(self.notes, 'brain-runs', '2026-12-02T100000Z-quick-check', 'answers', 'ninjacentral', 'k.body.gz')
        os.makedirs(os.path.dirname(path))
        with open(path, 'wb') as f:
            f.write(gzip.compress(f'<link>https://x/api?t=get&apikey={SECRET}</link>'.encode()))
        r = self.backup()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('A value from indexers.json is in', r.stdout + r.stderr)

    def test_a_file_too_big_for_the_free_private_repo_stops_the_backup(self):
        path = os.path.join(self.notes, 'brain-runs', '2026-12-02T100000Z-quick-check', 'answers', 'big.body.gz')
        os.makedirs(os.path.dirname(path))
        with open(path, 'wb') as f:
            f.truncate(5000)
        r = self.backup(KF_BACKUP_MAX_FILE_BYTES='4000')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('big.body.gz is 5000 bytes, over the 4000 a file may have', r.stdout + r.stderr)
        self.assertNotIn('2026-12-02T100000Z-quick-check', git(self.origin, 'log', '--stat', 'HEAD'))


if __name__ == '__main__':
    unittest.main()
