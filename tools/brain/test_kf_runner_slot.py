"""kf-runner-slot (#765): a GitHub job on the ThinkPad's test VM takes one of the three slots kf-remote-test uses, and
gives it back when the job ends, even when the runner never says so."""
import fcntl
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name('kf-runner-slot')
SLOTS = ('.kf-remote.lock', '.kf-remote2.lock', '.kf-remote3.lock')


class RunnerSlot(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix='ck-runner-slot-'))
        self.workers = []

    def tearDown(self):
        for w in self.workers:
            w.kill()
            w.wait()
        for name in ('thinkpad-1', 'thinkpad-2', 'thinkpad-3', 'thinkpad-4'):
            self.run_slot('give', name, check=False)

    def worker(self):
        """A stand-in for the runner's Runner.Worker, the process the job lives in."""
        w = subprocess.Popen(['sleep', '60'])
        self.workers.append(w)
        return w

    def run_slot(self, what, name, worker=None, timeout=10, check=True):
        env = {**os.environ, 'HOME': str(self.home), 'RUNNER_NAME': name, 'KF_RUNNER_SLOT_WAIT_S': '0.2'}
        if worker:
            env['KF_RUNNER_SLOT_WORKER'] = str(worker.pid)
        r = subprocess.run([str(SCRIPT), what], env=env, capture_output=True, text=True, timeout=timeout)
        if check:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def free(self):
        """The slots another run could take now, as kf-remote-test --state counts them."""
        n = []
        for name in SLOTS:
            with open(self.home / name, 'a') as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                fcntl.flock(f, fcntl.LOCK_UN)
                n.append(name)
        return n

    def test_take_holds_a_slot_until_give(self):
        r = self.run_slot('take', 'thinkpad-1', self.worker())
        self.assertIn('.kf-remote.lock', r.stdout)
        self.assertEqual(self.free(), list(SLOTS[1:]))
        self.run_slot('give', 'thinkpad-1')
        self.assertEqual(self.free(), list(SLOTS))

    def test_three_jobs_take_three_slots_and_a_fourth_waits(self):
        for i in (1, 2, 3):
            self.run_slot('take', f'thinkpad-{i}', self.worker())
        self.assertEqual(self.free(), [])
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_slot('take', 'thinkpad-4', self.worker(), timeout=1.5)
        self.run_slot('give', 'thinkpad-2')
        self.run_slot('take', 'thinkpad-4', self.worker())
        self.assertEqual(self.free(), [])

    def test_a_slot_taken_by_kf_remote_test_is_skipped(self):
        with open(self.home / SLOTS[0], 'a') as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            r = self.run_slot('take', 'thinkpad-1', self.worker())
        self.assertIn('.kf-remote2.lock', r.stdout)

    def test_the_slot_comes_back_when_the_job_ends_without_give(self):
        w = self.worker()
        self.run_slot('take', 'thinkpad-1', w)
        w.kill()
        w.wait()
        deadline = time.monotonic() + 8
        while self.free() != list(SLOTS) and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertEqual(self.free(), list(SLOTS))

    def test_give_without_take_is_quiet(self):
        self.assertEqual(self.run_slot('give', 'thinkpad-1').returncode, 0)


if __name__ == '__main__':
    unittest.main()
