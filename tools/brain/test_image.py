"""Tests for KaijuFlow's image (#557): what its build gets to see, the Node it is built and checked on, and the compose files
that run it.

The build context is the repository's tracked files (`git archive HEAD`, as brainrun.build_image and a checkout build it) plus
the leftovers a local build would also see, filtered by `.dockerignore` the way Docker filters it (moby's patternmatcher).
    python3 -I -m unittest discover -s tools/brain -p 'test_image.py'
"""
import os
import re
import subprocess
import unittest

import brainrun

# The allow-list (spec #554, "The image"): the source, the settings app, the package files, the start-up script. These are the
# build inputs the Dockerfile copies (test_preflight.py holds BUILD_INPUTS in line with the Dockerfile's COPY lines).
ALLOW_LIST = tuple(i for i in brainrun.BUILD_INPUTS if i not in ('Dockerfile', '.dockerignore', '.gitattributes'))
# Made-up leftovers of a local build or a local copy, never tracked, that a `docker build .` would also see.
LEFTOVERS = ('node_modules/express/index.js', 'ui/node_modules/react/index.js', 'dist/server.js', 'ui/dist/index.html',
             '.env', 'config/config.json', 'src/server.log', 'notes.md',
             'distributor/target/release/kaiju-distributor')


def _pattern_regex(pattern):
    """One .dockerignore pattern as Docker reads it: `**` any number of folders, `*` and `?` within one name."""
    out, i = '^', 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith('**/', i):
            out, i = out + '(.*/)?', i + 3
        elif pattern.startswith('**', i):
            out, i = out + '.*', i + 2
        elif c == '*':
            out, i = out + '[^/]*', i + 1
        elif c == '?':
            out, i = out + '[^/]', i + 1
        else:
            out, i = out + re.escape(c), i + 1
    return re.compile(out + '$')


def read_dockerignore(text):
    """[(exclusion, regex)] in the file's order, cleaned as Docker cleans them (a leading `/` and a trailing `/` dropped)."""
    patterns = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        exclusion = line.startswith('!')
        line = os.path.normpath(line.lstrip('!').strip()).lstrip('/')
        patterns.append((exclusion, _pattern_regex(line)))
    return patterns


def let_in(path, patterns):
    """Whether Docker sends `path` to the build: the last pattern matching it, or one of its folders, decides."""
    ignored = False
    folders = path.split('/')[:-1]
    for exclusion, regex in patterns:
        if exclusion != ignored:  # moby: an exclusion only matters once ignored, a pattern only while not
            continue
        if regex.match(path) or any(regex.match('/'.join(folders[:n])) for n in range(1, len(folders) + 1)):
            ignored = not exclusion
    return not ignored


def tracked_files():
    out = subprocess.run(['git', '-C', brainrun.REPO, 'ls-files', '-z'], capture_output=True, text=True, check=True).stdout
    return [p for p in out.split('\0') if p]


def in_allow_list(path):
    return any(path == a or path.startswith(a + '/') for a in ALLOW_LIST)


class BuildContextTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(brainrun.REPO, '.dockerignore')) as f:
            self.patterns = read_dockerignore(f.read())

    def test_the_build_sees_only_the_allow_list(self):
        files = tracked_files()
        self.assertIn('README.md', files)  # the repository was read
        sent = [p for p in files + list(LEFTOVERS) if let_in(p, self.patterns)]
        outside = sorted(p for p in sent if not in_allow_list(p))
        self.assertEqual(outside, [], 'the image ignore list lets these in, but they are not on the allow-list')

    def test_a_local_builds_leftovers_inside_the_allowed_folders_stay_out(self):
        for path in ('ui/node_modules/react/index.js', 'ui/dist/index.html', 'src/server.log',
                     'distributor/target/release/kaiju-distributor'):
            self.assertFalse(let_in(path, self.patterns), path)

    def test_everything_on_the_allow_list_reaches_the_build(self):
        files = tracked_files()
        for allowed in ALLOW_LIST:
            mine = [p for p in files if p == allowed or p.startswith(allowed + '/')]
            self.assertTrue(mine, allowed)
            self.assertEqual([p for p in mine if not let_in(p, self.patterns)], [], allowed)

    def test_the_ignore_list_is_read_as_docker_reads_it(self):
        patterns = read_dockerignore('*\n!src/\nsrc/**/*.log\n**/node_modules\n!/scripts/run.sh\n')
        cases = {'README.md': False, 'docs/a.md': False, 'src/a.ts': True, 'src/deep/b.ts': True, 'src/x.log': False,
                 'src/deep/x.log': False, 'src/node_modules/m.js': False, 'scripts/run.sh': True, 'scripts/other.sh': False}
        self.assertEqual({p: let_in(p, patterns) for p in cases}, cases)


# Node 20 reached its end of life in 2026 (spec #554, "The image"); 24 is the LTS the image is built and run on.
NODE = '24'


class NodeTest(unittest.TestCase):
    def test_every_stage_of_the_image_is_built_and_run_on_node_24(self):
        with open(os.path.join(brainrun.REPO, 'Dockerfile')) as f:
            stages = re.findall(r'^FROM node:(\S+?)(?:-\S*)? AS (\S+)', f.read(), re.M)
        self.assertEqual({name for _, name in stages}, {'ui-builder', 'backend-builder', 'runtime'})
        self.assertEqual({name: major for major, name in stages}, dict.fromkeys(('ui-builder', 'backend-builder', 'runtime'), NODE))

    def test_cis_main_check_runs_on_the_node_the_image_ships(self):
        with open(os.path.join(brainrun.REPO, '.github', 'workflows', 'ci.yml')) as f:
            ci = f.read()
        self.assertIn('npm run test:unit', ci)
        versions = re.findall(r'node-version:\s*[\'"]?([^\'"\s]+)', ci)
        self.assertTrue(versions)
        self.assertEqual(set(versions), {NODE})


DEV_COMPOSE = os.path.join(brainrun.REPO, 'docker-compose.yml')
TEST_COMPOSE = os.path.join(brainrun.REPO, 'tools', 'brain', 'compose.test.yaml')


def read(path):
    with open(path) as f:
        return f.read()


def top(text, key):
    return re.findall(rf'^{key}:\s*(\S+)\s*$', text, re.M)


def images(text):
    return re.findall(r'^\s+image:\s*(\S+)\s*$', text, re.M)


class ComposeTest(unittest.TestCase):
    def test_the_development_copy_is_never_taken_for_the_everyday_kaijuflow(self):
        dev = read(DEV_COMPOSE)
        self.assertEqual(top(dev, 'name'), ['codename-kaiju-dev'])  # the everyday KaijuFlow is project codename-kaiju (ADR 0016)
        self.assertIn('codename-kaiju:dev', images(dev))
        self.assertEqual(top(read(TEST_COMPOSE), 'name'), ['kaijuflow-test'])

    def test_codename_kaiju_is_one_container(self):
        """The Yamata Reactor runs inside it (#1314). What only the development copy runs is in a dev block, which a Version's
        compose file leaves out whole: `depends_on:` too, as Compose refuses an empty one."""
        dev = read(DEV_COMPOSE)
        self.assertEqual(services(dev), ['codename-kaiju', 'config-owner'])
        self.assertEqual(set(images(dev)), {'codename-kaiju:dev'})
        version = re.sub(r'(?ms)^# dev-block: begin\n.*?^# dev-block: end\n', '', dev)
        self.assertEqual(services(version), ['codename-kaiju'])
        self.assertNotIn('depends_on', version)
        self.assertNotIn('altmount', dev.lower())


def services(text):
    """The names of a compose file's services, in its order."""
    return re.findall(r'(?m)^  ([\w-]+):$', re.search(r'(?ms)^services:\n(.*?)(?=^\w|\Z)', text)[1])


def service(text, name):
    """The lines of one service of a compose file (up to the next service or the next top-level key)."""
    found = re.search(rf'(?ms)^  {name}:\n(.*?)(?=^  \w[\w-]*:\n|^\w|\Z)', text)
    assert found, name
    return found.group(1)


class PowersTest(unittest.TestCase):
    """Security work, part T5: each container keeps only the powers it uses; none runs as root unless the folder says so."""

    def test_codename_kaiju_keeps_no_power_and_runs_as_the_folders_user(self):
        kaiju = service(read(DEV_COMPOSE), 'codename-kaiju')
        self.assertIn('user: "${CODENAME_KAIJU_UID:-1000}:${CODENAME_KAIJU_GID:-1000}"', kaiju)
        self.assertIn('cap_drop: [ALL]', kaiju)
        self.assertNotIn('cap_add', kaiju)
        self.assertIn('no-new-privileges:true', kaiju)
        self.assertIn('read_only: true', kaiju)
        self.assertIn('tmpfs: ["/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777"]', kaiju)
        self.assertIn('pids_limit: 2048', kaiju)
        self.assertIn('volumes: ["./config:/app/config"]', kaiju)
        self.assertNotIn('mem_limit', kaiju)
        self.assertNotIn('memory:', kaiju)

    def test_test_copy_matches_read_only_root_and_process_limit(self):
        kaiju = service(read(TEST_COMPOSE), 'kaijuflow')
        self.assertIn('read_only: true', kaiju)
        self.assertIn('tmpfs: ["/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777"]', kaiju)
        self.assertIn('pids_limit: 2048', kaiju)

    def test_no_container_gets_the_machine_itself(self):
        code = re.sub(r'(?m)\s*#.*$', '', read(DEV_COMPOSE))  # the lines, not the comments about them
        for never in ('privileged', 'SYS_ADMIN', '/dev/fuse', 'devices', 'docker.sock', 'network_mode', 'pid:'):
            self.assertNotIn(never, code, never)

    def test_the_development_copys_old_root_made_folder_is_given_to_its_user_before_it_starts(self):
        text = read(DEV_COMPOSE)
        owner = service(text, 'config-owner')
        self.assertIn('chown -R -h', owner)
        self.assertIn('chmod -R go-rwx', owner)
        self.assertIn('cap_add: [CHOWN, DAC_OVERRIDE, FOWNER]', owner)
        self.assertIn('cap_drop: [ALL]', owner)
        self.assertIn('read_only: true', owner)
        self.assertIn('pids_limit: 2048', owner)
        self.assertNotIn('ports', owner)
        self.assertIn('config-owner: { condition: service_completed_successfully }', service(text, 'codename-kaiju'))
        # the owner it gives is the one Codename: Kaiju runs as
        self.assertEqual(re.findall(r'CODENAME_KAIJU_[UG]ID: "\$\{(CODENAME_KAIJU_[UG]ID:-\d+)\}"', owner),
                         ['CODENAME_KAIJU_UID:-1000', 'CODENAME_KAIJU_GID:-1000'])


if __name__ == '__main__':
    unittest.main()
