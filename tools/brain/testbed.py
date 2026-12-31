"""Reset and emptiness check for the test copies (spec #58, ticket #60).

    python3 -I tools/brain/testbed.py up [side ...]|stop|status
    python3 -I tools/brain/testbed.py reset [side ...]    cold reset, then the emptiness check
        (up, reset and check without a side: Codename: Kaiju alone; name altmount-kf too for a Version up to 0.8.0)
    python3 -I tools/brain/testbed.py check [side ...]    emptiness check only
    python3 -I tools/brain/testbed.py settings [--limit 100]   every test copy's settings and the connection budget, read from its config files
    python3 -I tools/brain/testbed.py apply <copy> [--expected FILE]   back up one copy's config, write the expected settings
        (tools/brain/expected-settings.json) into it and print each setting that changed (ticket #163; the owner's go)
    python3 -I tools/brain/testbed.py read-settings [side]   the settings reader's output as JSON, secrets as ***
    python3 -I tools/brain/testbed.py indexer add <slug> --stash <entry> --searches <n> --downloads <n> [--drop o]
        [--reset rolling-24h|HH:MM] [--timezone ZONE] [--name NAME]   add an indexer, or write it again (#302): its key from
        the owner's stash into the key file with its daily limits, its stand-in address into KaijuFlow's config
    python3 -I tools/brain/testbed.py indexer on|off|remove <slug>   switch it, or remove it, in both
    python3 -I tools/brain/testbed.py indexer pace <slug> <seconds>   ask it one request at a time in a check, with that
        many seconds of rest after each answer (0 to 60; 0 takes the pace away)
    python3 -I tools/brain/testbed.py indexer list   names, switches, limits and paces
        Every indexer write backs each changed file up into backups/, switches the test copy of AltMount's indexers off,
        and prints no key or address.
    python3 -I tools/brain/testbed.py tvdb off|on|status   (#399) stop KaijuFlow's test copy, back its config up and move
        its TVDB key (and PIN) aside into the test folder, or put back exactly that; status says which. Prints no key.

Sides: kaijuflow (its health/dead caches, and what the Yamata Reactor in it prepared and cached), the one a check runs
(#185), and altmount-kf (its AltMount copy), which only a check of a Version that ships AltMount starts (check_sides). The other test copies of the runs before #185 (Upstream, NzbDAV, AltMount direct) stay stopped and
on disk, but nothing here sets them up, resets or reads them any more (#187).
Config folders (with secrets) live in TEST_DIR (default ~/kaijuflow-test), never in the repo.
Every Docker command is pinned to compose project `kaijuflow-test` and to the two test services
(compose_cmd), so nothing here can act on a live container.
"""
import base64
import json
import os
import re
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainreport as br  # noqa: E402
import livefeed  # noqa: E402
from common import DEFAULT_TEST_DIR, PACE_MAX_S, pace_of  # noqa: E402

PROJECT = "kaijuflow-test"
NETWORK = "kaijuflow-test-net"
COMPOSE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "compose.test.yaml")
TEST_CONTAINERS = ["kaijuflow-test", "altmount-kf-test"]

# side -> compose service, kind, config folder, template folder, port
SIDES = {
    "altmount-kf": dict(kind="altmount", conf="altmount-kf/config", tpl="altmount", port=8087),
    "kaijuflow": dict(kind="cache", conf="config", tpl="kaijuflow", port=1338),
}


def check_sides(version=None):
    """The sides a check resets and starts. From 0.9.0 on Codename: Kaiju is one container; only a check of an older Version,
    whose Version file (`version`) names an AltMount, runs AltMount's test copy too."""
    return ["altmount-kf", "kaijuflow"] if "altmount" in (version or {}) else ["kaijuflow"]


CACHE_FILES = ("healthy-nzbs.json", "dead-nzbs.json")
# The plays the Play entry remembers (its sessions, kept 2 h across restarts): a cold reset removes
# them, or a cold round would replay a Source the reset AltMount no longer holds (#190).
SESSIONS_FILE = "play-sessions.json"
REGEN_GROUPS_FILE = "regeneration-groups.json"
# Search memory (#387): how each show's played Source was found. A reset removes it as it restores Source memory, or a
# round would ask a show the way an earlier round's play found it.
SEARCH_MEMORY_FILE = "search-memory.json"
# The Sources the stream lists' links name (#1126): a reset removes them as it does the lists.
STREAM_LINKS_FILE = "stream-links.jsonl"
# Per-indexer Cooldown, Key refused, last reset and day counts, and kept NZB files on disk: a reset removes both so a
# Cooldown, a day's count or a kept NZB of one check never reaches the next.
INDEXER_STATE_FILE = "indexer-state.json"
NZB_CACHE_DIR = "nzb-cache"
# What the Yamata Reactor prepared and what it cached (src/backends/kaiju.ts, #1317): a cold round must play neither.
REACTOR_DIRS = ("reactor-catalog", "reactor-cache")


def compose_cmd(test_dir, verb, *services):
    """argv of one `docker compose` call; refuses anything but the test folder and test services."""
    if os.path.basename(os.path.normpath(test_dir)) != PROJECT:
        raise ValueError("TEST_DIR must be the %s folder, got %s" % (PROJECT, test_dir))
    for s in services:
        if s not in SIDES:
            raise ValueError("not a test service: %s" % s)
    cmd = ["docker", "compose", "-p", PROJECT, "--env-file", os.path.join(test_dir, ".env"), "-f", COMPOSE_FILE, verb]
    if verb == "up":
        cmd.append("-d")
    if verb == "run":  # only ever to remove folders a root container made (_clear_reactor); the image's own user is not root
        cmd += ["--rm", "--no-deps", "--user", "0:0", "--entrypoint", "rm"]
    return cmd + list(services)


def _run(argv):
    import subprocess
    return subprocess.call(argv, timeout=300)


def wait_ready(side, timeout=180):
    """Waits until the side answers HTTP on its port (any status counts)."""
    url = "http://127.0.0.1:%d/" % SIDES[side]["port"]
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=5)
            return
        except urllib.error.HTTPError:
            return
        except OSError:
            time.sleep(2)
    raise RuntimeError("%s did not answer on %s within %d s" % (side, url, timeout))


def _rm(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def _empty_dir(path):
    if os.path.isdir(path):
        for name in os.listdir(path):
            _rm(os.path.join(path, name))


def _clear_dirs(test_dir, runner, names, label):
    """Removes container-written folders in kaijuflow's config. Older images ran as root, so this user may not be allowed
    to empty the folders they left: then a throwaway container of the same service does, as root."""
    conf = os.path.join(test_dir, SIDES["kaijuflow"]["conf"])
    stuck = []
    for name in names:
        try:
            _rm(os.path.join(conf, name))
        except PermissionError:
            stuck.append(name)
    if stuck and runner(compose_cmd(test_dir, "run", "kaijuflow") + ["-rf"] + ["/app/config/" + name for name in stuck]) != 0:
        raise RuntimeError("%s could not be removed; kaijuflow was not started" % label)


def _restore(test_dir, side):
    spec = SIDES[side]
    conf = os.path.join(test_dir, spec["conf"])
    tpl = os.path.join(test_dir, "templates", spec["tpl"])
    if spec["kind"] == "altmount":
        for name in ("altmount.db", "altmount.db-wal", "altmount.db-shm", ".nzbs"):
            _rm(os.path.join(conf, name))
        _empty_dir(os.path.join(conf, "metadata"))
        _empty_dir(os.path.join(conf, "segment-cache"))
        # No database: AltMount makes an empty one, and Codename: Kaiju its user in it, as on a new install (#1006)
    else:
        for name in CACHE_FILES:
            _rm(os.path.join(conf, name))
            shutil.copyfile(os.path.join(tpl, name), os.path.join(conf, name))
        _rm(os.path.join(conf, "stats.json"))
        _rm(os.path.join(conf, SESSIONS_FILE))
        _rm(os.path.join(conf, REGEN_GROUPS_FILE))
        _rm(os.path.join(conf, SEARCH_MEMORY_FILE))
        _rm(os.path.join(conf, STREAM_LINKS_FILE))
        _rm(os.path.join(conf, INDEXER_STATE_FILE))


def forget_lists(test_dir, runner=_run, wait=wait_ready, log=None):
    """Makes Kaiju's test copy forget open lists without waiting 2.5 h (#1006): stops only `kaijuflow`, removes
    play-sessions.json and regeneration-groups.json, starts `kaijuflow` again and waits for HTTP ready."""
    log = log or (lambda msg: None)
    if runner(compose_cmd(test_dir, "stop", "kaijuflow")) != 0:
        raise RuntimeError("docker compose stop kaijuflow failed; lists were not forgotten")
    conf = os.path.join(test_dir, SIDES["kaijuflow"]["conf"])
    for name in (SESSIONS_FILE, REGEN_GROUPS_FILE):
        _rm(os.path.join(conf, name))
    log("forget lists: removed play-sessions.json and regeneration-groups.json while kaijuflow was stopped")
    if runner(compose_cmd(test_dir, "up", "kaijuflow")) != 0:
        raise RuntimeError("docker compose up kaijuflow failed after forgetting lists")
    wait("kaijuflow")
    log("forget lists: kaijuflow up")


def reset(test_dir, sides=None, runner=_run, wait=wait_ready, log=None):
    """Cold reset: stop each side, restore it from its template, start it again."""
    log = log or (lambda msg: None)
    sides = list(sides) if sides else list(SIDES)
    for s in sides:
        if s not in SIDES:
            raise ValueError("not a test side: %s" % s)
    for s in sides:
        if runner(compose_cmd(test_dir, "stop", s)) != 0:
            raise RuntimeError("docker compose stop %s failed; nothing wiped for it" % s)
        _restore(test_dir, s)
        if s == "kaijuflow":
            _clear_dirs(test_dir, runner, (*REACTOR_DIRS, NZB_CACHE_DIR),
                        "what the Yamata Reactor prepared and cached and the kept NZBs")
        log("reset %s: restored from template" % s)
        if runner(compose_cmd(test_dir, "up", s)) != 0:
            raise RuntimeError("docker compose up %s failed" % s)
        wait(s)
        log("reset %s: up" % s)


SET_UP_LINE = "AltMount is set up (built in)"  # src/backends/altmountSetup.ts, once every step of it worked
DOOR_HOST = "codename-kaiju"  # the Distributor's door as AltMount knows it (compose.test.yaml's alias)


# src/setup/startupCheck.ts, once the Reactor answered and the provider's login was settled (test_testbed ties the two)
REACTOR_LINE = re.compile(r"Start-up check: (Yamata Reactor (?:not )?reached), the Usenet (provider .+?)\s*$", re.M)


def distributor_problem(test_dir, kf_log, live):
    """Why the program that reaches Usenet is not in use, or None when it is, by Codename: Kaiju's log since its start.
    With the Yamata Reactor as the Backend (#1317): reactor_problem. With AltMount (#1006): the log says AltMount is set
    up, and AltMount's one provider is the Distributor's door."""
    if REACTOR_LINE.search(kf_log):
        return reactor_problem(kf_log, live)
    if SET_UP_LINE not in kf_log:
        return "Codename: Kaiju has not said that it reached its Yamata Reactor, and has not set its AltMount up"
    text = _read_text(os.path.join(test_dir, CONFIG_FILES["altmount-kf"])) or ""
    hosts = [r["host"] for r in provider_rows(br.flatten_yaml(text))]
    if hosts != [DOOR_HOST]:  # never the hosts themselves: one is the provider's
        return "AltMount has %d Usenet providers and not the Distributor alone" % len(hosts)
    return None


def reactor_problem(kf_log, live):
    """Why the Yamata Reactor is not in use, or None when it is: the start-up check reached it and logged in to the
    provider, it has not stopped since, and it answers now with its provider's connections (`live`, its GET /v1/live)."""
    reached, provider = REACTOR_LINE.findall(kf_log)[-1]
    if reached != "Yamata Reactor reached" or provider != "provider logged in":
        return "Codename: Kaiju's start-up check said: %s, the Usenet %s" % (reached, provider)
    states = [m.group(1) for m in map(livefeed.DISTRIBUTOR_LINE.search, kf_log.splitlines()) if m]
    if states and states[-1] != "ready":
        return "the Yamata Reactor stopped and is not back"
    now = live()
    if now is None:
        return "the Yamata Reactor does not answer"
    if not now.get("plan"):
        return "the Yamata Reactor has no Usenet provider"
    return None


def wait_distributor(test_dir, read_log, timeout=90, clock=time.monotonic, sleep=time.sleep, live=None):
    """Waits until the program that reaches Usenet is in use (distributor_problem); RuntimeError with the reason when it is
    not in time."""
    live = live or (lambda: livefeed.fetch_distributor_live(TEST_CONTAINERS[0]))
    end = clock() + timeout
    while True:
        problem = distributor_problem(test_dir, read_log(), live)
        if problem is None:
            return
        if clock() >= end:
            raise RuntimeError("the Distributor is not in use, so nothing was played: %s after %d s" % (problem, timeout))
        sleep(1)


def default_http(method, url, headers=None):
    req = urllib.request.Request(url, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def _ro(path):
    return sqlite3.connect("file:%s?mode=ro" % path, uri=True)


def _count(db, sql):
    return db.execute(sql).fetchone()[0]


ALTMOUNT_TABLES = ("import_queue", "import_history", "media_files", "file_health", "nzb_store_refs", "duplicate_lookup_catalog")


def _yaml_value(text, section, key):
    m = re.search(r"^%s:\n(?:    .*\n)*?    %s: (.*)$" % (section, key), text, re.M)
    return m.group(1).strip().strip('"') if m else ""


def _files_under(path):
    found = []
    for root, _dirs, files in os.walk(path):
        found += [os.path.join(root, f) for f in files]
    return found


def _check_altmount(test_dir, side, http):
    spec = SIDES[side]
    conf = os.path.join(test_dir, spec["conf"])
    out = []
    try:
        db = _ro(os.path.join(conf, "altmount.db"))
        for t in ALTMOUNT_TABLES:
            n = _count(db, 'select count(*) from "%s"' % t)
            if n:
                out.append("%s: database table %s has %d rows" % (side, t, n))
        db.close()
    except sqlite3.Error as e:
        out.append("%s: cannot read database (%s)" % (side, e))
    for sub in ("metadata", ".nzbs", "segment-cache"):
        n = len(_files_under(os.path.join(conf, sub)))
        if n:
            out.append("%s: %d files left in %s" % (side, n, sub))
    try:
        with open(os.path.join(conf, "config.yaml")) as f:
            text = f.read()
        auth = base64.b64encode(("%s:%s" % (_yaml_value(text, "webdav", "user"), _yaml_value(text, "webdav", "password"))).encode()).decode()
        status, body = http("PROPFIND", "http://127.0.0.1:%d/webdav/" % spec["port"], {"Depth": "1", "Authorization": "Basic " + auth})
        entries = len(re.findall(r"<[A-Za-z]*:?href>", body, re.I))
        if status not in (200, 207):
            out.append("%s: webdav answered status %s" % (side, status))
        elif entries > 1:
            out.append("%s: webdav lists %d entries below /webdav/" % (side, entries - 1))
    except OSError as e:
        out.append("%s: webdav unreadable (%s)" % (side, type(e).__name__))
    return out


def _check_cache(test_dir, side, _http):
    out = []
    for name in CACHE_FILES:
        path = os.path.join(test_dir, SIDES[side]["conf"], name)
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            out.append("%s: %s unreadable (%s)" % (side, name, type(e).__name__))
            continue
        if data:
            out.append("%s: %s holds %d entries" % (side, name, len(data)))
    sessions = os.path.join(test_dir, SIDES[side]["conf"], SESSIONS_FILE)
    try:
        with open(sessions) as f:
            held = json.load(f)
    except FileNotFoundError:
        held = []
    except (OSError, ValueError) as e:
        out.append("%s: %s unreadable (%s)" % (side, SESSIONS_FILE, type(e).__name__))
        held = []
    if held:
        out.append("%s: %s holds %d entries" % (side, SESSIONS_FILE, len(held)))
    if os.path.exists(os.path.join(test_dir, SIDES[side]["conf"], SEARCH_MEMORY_FILE)):
        out.append("%s: %s is left from an earlier round" % (side, SEARCH_MEMORY_FILE))
    if os.path.exists(os.path.join(test_dir, SIDES[side]["conf"], INDEXER_STATE_FILE)):
        out.append("%s: %s is left from an earlier round" % (side, INDEXER_STATE_FILE))
    kept_nzbs = len(_files_under(os.path.join(test_dir, SIDES[side]["conf"], NZB_CACHE_DIR)))
    if kept_nzbs:
        out.append("%s: %s holds %d kept NZB files" % (side, NZB_CACHE_DIR, kept_nzbs))
    prepared = len(_files_under(os.path.join(test_dir, SIDES[side]["conf"], REACTOR_DIRS[0])))  # its cache is never empty once it runs
    if prepared:
        out.append("%s: %s holds %d prepared files" % (side, REACTOR_DIRS[0], prepared))
    return out


def check_empty(test_dir, sides=None, http=default_http):
    """Returns a list of problems; empty means every named side holds no imported item."""
    problems = []
    for side in (sides or list(SIDES)):
        kind = SIDES[side]["kind"]
        fn = {"altmount": _check_altmount, "cache": _check_cache}[kind]
        problems += fn(test_dir, side, http)
    return problems


# --------------------------------------------------------------------------- settings reader (spec #72, ticket #74)

STANDIN_PORT = 1340
PROVIDER_LIMIT = 100  # NewsHosting plan, owner 2026-11-09
DEFAULT_PLAN = 20  # the plan when the provider names none (DEFAULT_PLAN_CONNECTIONS, src/backends/kaiju.ts; test_testbed ties the two)
STANDIN_HOST = "host.docker.internal"
# One table of the sides in the settings table, in column order: title (column head), short name, and the JSON config
# (relative to the test folder) of the sides that have one.
SETTINGS = {
    "kaijuflow": dict(title="Codename: Kaiju (1338)", short="Codename: Kaiju", json="config/config.json"),
    "altmount-kf": dict(title="Codename: Kaiju's AltMount (8087)", short="Codename: Kaiju's AltMount"),
}
SETTINGS_SIDES = list(SETTINGS)
JSON_CONFIGS = {side: v["json"] for side, v in SETTINGS.items() if "json" in v}
YAML_CONFIGS = ("altmount-kf",)  # the copies whose config is AltMount's config.yaml


def _read_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def _secret_strings(obj, name="", every=False):
    """The text values in a JSON value that are secrets: under a secret name (brainreport.is_secret_name), or, with
    `every`, every one but names, hosts and addresses (a key file holds nothing else worth keeping out)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _secret_strings(v, str(k), every)
    elif isinstance(obj, list):
        for v in obj:
            yield from _secret_strings(v, name, every)
    elif isinstance(obj, str) and obj and (br.is_secret_name(name) or (every and name.lower() not in KEY_FILE_PLAIN)):
        yield obj


KEY_FILE_PLAIN = {"name", "host", "port", "ssl", "url", "connections", "slug", "reset", "timezone", "drop_params"}  # as backup.sh skips them


def secret_values(test_dir):
    """Every secret value the test folder holds (#280), for scrubbing what a check keeps: the key files' values
    (`<test dir>/*.json`, as backup.sh reads them), the test copies' secret-named settings (config.json and AltMount's
    config.yaml) and the .env's values. Never printed or written."""
    out = set()
    try:
        names = sorted(os.listdir(test_dir))
    except OSError:
        names = []
    for n in names:
        if n.endswith(".json"):
            out.update(_secret_strings(br.read_json(os.path.join(test_dir, n)), every=True))
    for rel in JSON_CONFIGS.values():
        out.update(_secret_strings(br.read_json(os.path.join(test_dir, rel))))
    for side in YAML_CONFIGS:
        for line in (_read_text(os.path.join(test_dir, side, "config/config.yaml")) or "").splitlines():
            key, sep, value = line.strip().lstrip("- ").partition(":")
            value = value.strip().strip("'\"")
            if sep and value and br.is_secret_name(key.strip()):
                out.add(value)
    for line in (_read_text(os.path.join(test_dir, ".env")) or "").splitlines():
        key, sep, value = line.partition("=")
        if sep and value.strip() and br.is_secret_name(key.strip()):
            out.add(value.strip())
    return sorted(out)


def read_settings(test_dir):
    """Settings of every test copy with secrets removed: {side: {dotted key: value}}."""
    snap = {}
    for side, rel in JSON_CONFIGS.items():
        data = br.read_json(os.path.join(test_dir, rel))
        snap[side] = br.flatten(data) if data is not None else {"(file missing)": rel}
    for side in YAML_CONFIGS:
        text = _read_text(os.path.join(test_dir, side, "config/config.yaml"))
        snap[side] = br.flatten_yaml(text) if text is not None else {"(file missing)": side}
    return snap


def standin_slug(url, port=STANDIN_PORT):
    """The indexer slug of a stand-in address (http://host.docker.internal:<port>/<slug>[/api]), else None."""
    try:
        u = urllib.parse.urlparse(url)
        if u.scheme != "http" or u.hostname != STANDIN_HOST or u.port != port:
            return None
    except ValueError:
        return None
    parts = [p for p in u.path.split("/") if p]
    if len(parts) == 1 or (len(parts) == 2 and parts[1] == "api"):
        return parts[0]
    return None


def _bare(url):
    """An address without query or login, so no key can ride along."""
    try:
        u = urllib.parse.urlparse(str(url))
        return urllib.parse.urlunparse((u.scheme, u.netloc.rsplit("@", 1)[-1], u.path, "", "", ""))
    except ValueError:
        return "(unreadable address)"


PACING_LIMITS = (
    ("burst", "burst"),
    ("perMinute", "requests per minute"),
    ("maxConcurrent", "most at once"),
)


def _rate_limits(entry):
    """The numeric Rate limits on an indexer entry, with no strings or secrets copied."""
    rl = entry.get("rateLimits") if isinstance(entry, dict) else None
    if not isinstance(rl, dict):
        return {}
    return {k: v for k, v in rl.items() if type(v) in (int, float) and v >= 0}


def pacing_limits_of(indexer):
    """The pacing Rate limits set on a Codename: Kaiju indexer entry (burst, perMinute, maxConcurrent):
    [(field_name, plain_label, value)]. Cooldown, daily limits and ambushGrabs do not pace requests."""
    rl = indexer.get("rateLimits") if isinstance(indexer, dict) else None
    if not isinstance(rl, dict):
        return []
    return [(k, label, rl[k]) for k, label in PACING_LIMITS if type(rl.get(k)) in (int, float) and rl[k] > 0]


def pacing_limits_text(limits):
    """Plain text listing pacing limits from pacing_limits_of, e.g. 'burst 5, requests per minute 20'."""
    return ", ".join("%s %s" % (label, value) for _k, label, value in limits)


def read_indexers(test_dir):
    """{side: [{"name", "url", "enabled"}] or None when the config cannot be read}; no keys, no queries. KaijuFlow's rows
    also say whether the indexer is a backup (`backup`, #448) and any numeric Rate limits (`rateLimits`).

    Also lists any other route to an indexer that is switched on (AltMount's Prowlarr), under its own name.
    """
    out = {}
    for side, rel in JSON_CONFIGS.items():
        data = br.read_json(os.path.join(test_dir, rel))
        if not isinstance(data, dict):
            out[side] = None
            continue
        rows = []
        for i in data.get("indexers", []):
            if not isinstance(i, dict):
                continue
            row = {"name": str(i.get("name", "?")), "url": _bare(i.get("url", "")), "enabled": bool(i.get("enabled")),
                   "backup": i.get("backup") is True}  # a backup indexer (#448): asked only when the others found no sure Source
            rl = _rate_limits(i)
            if rl:
                row["rateLimits"] = rl
            rows.append(row)
        out[side] = rows
    for side in YAML_CONFIGS:
        text = _read_text(os.path.join(test_dir, side, "config/config.yaml"))
        if text is None:
            out[side] = None
            continue
        flat = br.flatten_yaml(text)
        rows = [r for _n, r in _altmount_indexers(flat)]
        for k in ("stremio.indexers.prowlarr.enabled", "stremio.prowlarr.enabled"):
            if _true(flat.get(k, "")):
                rows.append({"name": "Prowlarr", "url": "(Prowlarr)", "enabled": True})
        out[side] = rows
    return out


def indexer_slug(row, port=STANDIN_PORT):
    """An indexer row's slug: its stand-in slug, or ?name when its address is not the stand-in's (so it is still told
    apart, and never taken for a stand-in indexer)."""
    return standin_slug(row["url"], port) or "?" + row["name"]


def enabled_slugs(rows, port=STANDIN_PORT):
    """Sorted slugs of the switched-on indexers (indexer_slug)."""
    return sorted({indexer_slug(r, port) for r in rows if r["enabled"]})


def _int(v):
    try:
        return int(str(v))
    except ValueError:
        return None


def _true(v):
    """A true/false setting as read from a YAML or JSON flat map."""
    return str(v).lower() == "true"


def _altmount_indexers(flat):
    """[(index, {"name", "url", "enabled"})] of AltMount's newznab indexers, from its flattened config."""
    nums = sorted({int(m.group(1)) for k in flat for m in [re.match(r"stremio\.indexers\.newsnab\[(\d+)\]\.", k)] if m})
    out = []
    for n in nums:
        p = "stremio.indexers.newsnab[%d]." % n
        out.append((n, {"name": str(flat.get(p + "name", "?")), "url": _bare(flat.get(p + "url", "")), "enabled": _true(flat.get(p + "enabled", ""))}))
    return out


def provider_rows(flat):
    """The Usenet provider entries of AltMount as [{"host", "max", "main"}]: its enabled providers; main = not flagged as a
    backup provider."""
    rows = []
    for i in range(20):
        p = "providers[%d]." % i
        if _true(flat.get(p + "enabled")):
            rows.append({"host": flat.get(p + "host"), "max": _int(flat.get(p + "max_connections")),
                         "main": not _true(flat.get(p + "is_backup_provider"))})
    return rows


def counted_rows(rows):
    """(entries on the main provider's host, entries on another host). Backup flag or not, an entry on the same Usenet host
    as a main provider draws on the same connection limit; an entry on another host (a backup login) has its own."""
    hosts = {r["host"] for r in rows if r["main"]}
    return [r for r in rows if r["host"] in hosts], [r for r in rows if r["host"] not in hosts]


def connection_caps(settings):
    """NewsHosting connections each test copy may open: {side: int or None when it cannot be read}.

    Everything goes through the Distributor (#1006), whose pool never goes over the plan: Codename: Kaiju's cap is its
    provider's `connections` (DEFAULT_PLAN when its config names none), and AltMount opens none of its own.
    """
    kf = settings.get("kaijuflow") or {}
    plans = [n for k, v in kf.items() if re.match(r"healthChecks\.providers\[[^\]]+\]\.connections$", k)
             for n in (_int(v),) if n and n > 0]
    caps = {"kaijuflow": (plans[0] if plans else DEFAULT_PLAN) if kf else None}
    for side in YAML_CONFIGS:
        caps[side] = 0 if settings.get(side) else None
    return caps


def settings_report(test_dir, limit=PROVIDER_LIMIT):
    """Everything the settings command prints and the preflight checks, from the test copies' own files."""
    settings = read_settings(test_dir)
    indexers = read_indexers(test_dir)
    caps = connection_caps(settings)
    return {"settings": settings, "indexers": indexers,
            "enabled": {s: enabled_slugs(r) if r is not None else None for s, r in indexers.items()},
            "caps": caps, "total": sum(c for c in caps.values() if c is not None), "limit": limit}


def _cell(flat, *keys):
    vals = [str(flat[k]) for k in keys if k in flat]
    return " / ".join(vals) if vals else "-"


def _per_indexer(flat, key, names):
    """Name and value of each switched-on indexer of a KaijuFlow config."""
    vals = []
    for k in sorted(flat):
        m = re.match(r"indexers\[(.+)\]\.%s$" % re.escape(key), k)
        if m and m.group(1) in names:
            vals.append("%s %s" % (m.group(1), flat[k]))
    return ", ".join(vals) if vals else "-"


def _am_timeouts(flat):
    vals = sorted({str(v) for k, v in flat.items() if re.match(r"stremio\.indexers\.newsnab\[\d+\]\.timeout_seconds$", k)})
    return " / ".join(v + " s" for v in vals) if vals else "-"


def _rows(rep):
    st = rep["settings"]
    kf = ("kaijuflow",)
    am = YAML_CONFIGS

    def g(s):
        return st.get(s, {})

    def on(s):
        return {r["name"] for r in (rep["indexers"].get(s) or []) if r["enabled"]}

    def per(sides, fn):
        return {s: fn(g(s)) for s in sides}

    def conns(s):
        if rep["caps"].get(s) is None:
            return "-"
        _mine, other = counted_rows(provider_rows(g(s)))
        return "max %s%s" % (rep["caps"][s], "".join(" (+ other host max %s, own limit)" % r["max"] for r in other))

    yield "Usenet connections (NewsHosting)", {s: conns(s) for s in SETTINGS_SIDES}
    yield "Play-time check: Sources at a time / samples per Source", per(kf, lambda f: _cell(
        f, "play.candidateCount", "play.sampleCount"))
    yield "Pages per enabled indexer (maxPages)", {s: _per_indexer(g(s), "maxPages", on(s)) for s in kf}
    yield "Pages: season pack / series pack extra pages", per(kf, lambda f: _cell(f, "searchConfig.seasonPackAdditionalPages", "searchConfig.seriesPackAdditionalPages"))
    yield "Indexer timeout (s)", {**{s: _per_indexer(g(s), "timeout", on(s)) for s in kf}, **per(am, _am_timeouts)}
    yield "Enabled indexers (slugs)", {s: ", ".join(rep["enabled"].get(s) or []) or "-" for s in SETTINGS_SIDES}
    yield "Backup indexers (asked only when the others found no sure Source)", {
        s: ", ".join(r["name"] for r in (rep["indexers"].get(s) or []) if r["enabled"] and r.get("backup")) or "-" for s in SETTINGS_SIDES}
    yield "Import workers (max_processor_workers)", per(am, lambda f: _cell(f, "import.max_processor_workers"))
    yield "Import samples % / health samples % / health system on", per(am, lambda f: _cell(f, "import.segment_sample_percentage", "health.segment_sample_percentage", "health.enabled"))
    yield "Prefetch: streaming.max_prefetch / import.max_download_prefetch", per(am, lambda f: _cell(f, "streaming.max_prefetch", "import.max_download_prefetch"))
    yield "In-flight per connection: normal / stat / stream", per(am, lambda f: _cell(f, "providers[0].inflight_requests", "providers[0].stat_inflight_requests", "providers[0].stream_inflight_requests"))
    yield "AltMount segment cache: on / GB / hours / MB memory", per(am, lambda f: _cell(f, "segment_cache.enabled", "segment_cache.max_size_gb", "segment_cache.expiry_hours", "segment_cache.memory_mb"))
    yield "AltMount: fast_fail_header_only / skip_repair", per(am, lambda f: _cell(f, "stremio.fast_fail_header_only", "stremio.skip_repair"))
    yield "AltMount: PAR2 repair / failure masking / mount type", per(am, lambda f: _cell(f, "par2_repair.enabled", "streaming.failure_masking.enabled", "mount_type"))


def render_settings(rep):
    """The settings table and the connection budget, as Markdown with no secret in it."""
    lines = ["| Setting | " + " | ".join(SETTINGS[s]["title"] for s in SETTINGS_SIDES) + " |",
             "|---|" + "---|" * len(SETTINGS_SIDES)]
    for label, cells in _rows(rep):
        lines.append("| %s | " % label + " | ".join(str(cells.get(s, "-")) for s in SETTINGS_SIDES) + " |")
    caps = rep["caps"]
    per = ", ".join("%s %s" % (SETTINGS[s]["short"], caps[s] if caps.get(s) is not None else "unreadable") for s in SETTINGS_SIDES)
    verdict = "fits the provider limit" if rep["total"] <= rep["limit"] else "over the provider limit"
    lines += ["", "Connection budget (configured caps, not actual use)", "",
              "Per copy: %s." % per,
              "Total: %d of %d NewsHosting connections: %s." % (rep["total"], rep["limit"], verdict)]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- applying the expected settings (ticket #163)

# The config file of every copy the apply command can write, relative to the test folder.
CONFIG_FILES = {**JSON_CONFIGS, **{side: side + "/config/config.yaml" for side in YAML_CONFIGS}}
BACKUP_DIR = "backups"
YAML_STEP = 4  # AltMount writes its config.yaml four spaces per level


def _flat(rel, text):
    """A config file's settings as the settings reader gives them (secrets replaced by ***)."""
    return br.flatten(json.loads(text)) if rel.endswith(".json") else br.flatten_yaml(text)


def _json_put(node, parts, value):
    """Sets the setting `parts` (a dotted name, split) in a JSON object; `indexers[*]` sets it in every entry of the list,
    `indexers[DrunkenSlug]` in the entry of that name (#448: one indexer's Backup switch); ValueError when there is none."""
    part, rest = parts[0], parts[1:]
    if part.endswith("[*]"):
        for item in node.get(part[:-3]) or []:
            if isinstance(item, dict) and rest:
                _json_put(item, rest, value)
        return
    named = re.match(r"(.+)\[([^\]]+)\]$", part)
    if named and rest:
        head, entry = named.groups()
        item = next((i for i in node.get(head) or [] if isinstance(i, dict) and i.get("name") == entry), None)
        if item is None:
            raise ValueError("the copy has no %s entry called %s" % (head, entry) if head != "indexers" else "the copy has no indexer called %s" % entry)
        _json_put(item, rest, value)
        return
    if not rest:
        node[part] = value
        return
    if not isinstance(node.get(part), dict):
        node[part] = {}
    _json_put(node[part], rest, value)


def _json_set(text, settings):
    """The JSON config with each setting (a dotted name) replaced by its value; everything else as it was."""
    data = json.loads(text)
    for name, value in settings.items():
        _json_put(data, name.split("."), value)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _yaml_text(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (dict, list)):  # only empty ones are written on one line
        return "{}" if isinstance(value, dict) else "[]"
    return json.dumps(value, ensure_ascii=False)  # a JSON string is a YAML double-quoted one, so no pattern needs escaping by hand


def _yaml_lines(key, value, indent):
    """`key: value` as YAML lines at `indent`: maps and lists nested YAML_STEP deeper, list entries as AltMount writes them."""
    pad = " " * indent
    if isinstance(value, dict) and value:
        return [pad + key + ":"] + [x for k, v in value.items() for x in _yaml_lines(k, v, indent + YAML_STEP)]
    if isinstance(value, list) and value:
        out, item_pad = [pad + key + ":"], indent + YAML_STEP
        for item in value:
            if isinstance(item, dict) and item:
                lines = [x for k, v in item.items() for x in _yaml_lines(k, v, item_pad + 2)]
                out += [" " * item_pad + "- " + lines[0][item_pad + 2:]] + lines[1:]
            elif isinstance(item, list) and item:
                raise ValueError("a list inside a list cannot be written to config.yaml")
            else:
                out.append(" " * item_pad + "- " + _yaml_text(item))
        return out
    return [pad + key + ": " + _yaml_text(value)]


def _indent(line):
    return len(line) - len(line.lstrip())


def _blank(line):
    return not line.strip() or line.lstrip().startswith("#")


def _yaml_key(line):
    c = line.strip()
    return None if c.startswith("-") else c.partition(":")[0].strip()


def _block_end(lines, i):
    """The index after the key on line i and everything under it (deeper lines, and list entries at its own indent)."""
    ind, j = _indent(lines[i]), i + 1
    while j < len(lines) and (_blank(lines[j]) or _indent(lines[j]) > ind or (_indent(lines[j]) == ind and lines[j].lstrip().startswith("-"))):
        j += 1
    while j > i + 1 and _blank(lines[j - 1]):
        j -= 1
    return j


def _yaml_set_one(lines, name, value):
    """The lines of a config.yaml with the setting `name` (a.b.c) replaced by `value`, or added under its section."""
    parts = name.split(".")
    lo, hi, ind = 0, len(lines), 0
    for depth, part in enumerate(parts):
        kids = [j for j in range(lo, hi) if not _blank(lines[j])]
        ind = _indent(lines[kids[0]]) if kids else ind
        hit = next((j for j in kids if _indent(lines[j]) == ind and _yaml_key(lines[j]) == part), None)
        if hit is None:  # missing: added at the end of its section, with the sections it needs
            nested = value
            for p in reversed(parts[depth + 1:]):
                nested = {p: nested}
            return lines[:hi] + _yaml_lines(part, nested, ind) + lines[hi:]
        end = _block_end(lines, hit)
        if depth == len(parts) - 1:
            return lines[:hit] + _yaml_lines(part, value, ind) + lines[end:]
        if lines[hit].partition(":")[2].strip():  # a section written on one line (`scoring: {}`) gets its settings below it
            lines = lines[:hit] + [" " * ind + part + ":"] + lines[hit + 1:]
        lo, hi, ind = hit + 1, end, ind + YAML_STEP
    return lines


def _yaml_set(text, settings):
    lines = text.splitlines()
    for name, value in settings.items():
        lines = _yaml_set_one(lines, name, value)
    return "\n".join(lines) + "\n"


def _changes(before, after, names):
    """One line per setting that differs between two flat settings maps, below the named settings: `name: old -> new`, or
    a setting, rule or section that one of them lacks as a whole, named once (as the preflight names it)."""
    import expected_settings as es  # it imports this module; its settings comparison is the preflight's own (#952)
    out = []
    for name in names:
        was, now = es._settings_at(before, name), es._settings_at(after, name)
        named = []
        for k in now:
            if k in was:
                if was[k] != now[k]:
                    out.append("%s: %s -> %s" % (k, es._show(was[k]), es._show(now[k])))
                continue
            gap = es._whole_gap(k, name, was)
            if gap not in named:
                named.append(gap)
                out.append("%s: added%s" % (gap, ", " + es._show(now[k]) if gap == k else ""))
        for k in was:
            if k in now or (was[k] in es.EMPTY and es._settings_at(now, k)):
                continue
            gap = es._whole_gap(k, name, now)
            if gap not in named:
                named.append(gap)
                out.append("%s: removed%s" % (gap, " (was %s)" % es._show(was[k]) if gap == k else ""))
    return out


def _backup(test_dir, side, path, stamp):
    folder = os.path.join(test_dir, BACKUP_DIR)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    base = "%s-%s-%s" % (side, stamp, os.path.basename(path))
    name, n = base, 1
    while os.path.exists(os.path.join(folder, name)):
        n += 1
        name = "%s.%d" % (base, n)
    shutil.copy2(path, os.path.join(folder, name))
    return os.path.join(BACKUP_DIR, name)


def apply_expected(test_dir, side, expected_path=None, stamp=None):
    """Writes the expected settings into one test copy's config: backs the config up first (into the test folder's
    backups/), then returns the lines to print, one per setting that changed, none with a secret in it. Nothing is
    written or backed up when the copy already holds them. ValueError when the copy or the file cannot be used."""
    import expected_settings as es
    if side not in CONFIG_FILES:
        raise ValueError("%s is not a test copy with a config file (%s)" % (side, ", ".join(CONFIG_FILES)))
    entries = es.load_expected_settings(expected_path or es.EXPECTED_SETTINGS_FILE)
    settings = {}
    for entry in entries:
        if side in entry["copies"]:
            settings.update(entry["settings"])
    name, rel = SETTINGS[side]["short"], CONFIG_FILES[side]
    if not settings:
        raise ValueError("the expected settings file holds no settings for %s" % name)
    path = os.path.join(test_dir, rel)
    text = _read_text(path)
    if text is None:
        raise ValueError("%s cannot be read" % rel)
    new = (_json_set if rel.endswith(".json") else _yaml_set)(text, settings)
    before, after = _flat(rel, text), _flat(rel, new)
    names = [n for wild in settings for n in es.expand_names(wild, before)]  # indexers[*]: one name per indexer
    if outside_named(before, names) != outside_named(after, names):
        raise ValueError("writing the expected settings would change other settings of %s; nothing was written" % name)
    changes = _changes(before, after, names)
    if not changes:
        return ["%s: nothing changed; %s already holds the expected settings." % (name, rel)]
    saved = _backup(test_dir, side, path, stamp or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    with open(path, "w") as f:
        f.write(new)
    return (["%s: %s backed up to %s." % (name, rel, saved)] + ["%s: %s" % (name, c) for c in changes]
            + ["%s: %d setting%s changed in %s." % (name, len(changes), "" if len(changes) == 1 else "s", rel)])


def outside_named(flat, names):
    """The settings of a flat map that are not at or below one of `names`."""
    return {k: v for k, v in flat.items() if not any(k == n or k.startswith((n + ".", n + "[")) for n in names)}


HEAD_START_ON = "on-results"
HEAD_START_OFF = "on-tile-selection"


def set_head_start(test_dir, enabled):
    """Updates ONLY `play.whenToResolve` (`"on-results"` if enabled else `"on-tile-selection"`) in KaijuFlow's
    `config/config.json` using `_json_set`, leaving every other setting untouched. Returns the previous value
    (or None if unset). Never prints secrets (#1009)."""
    rel = JSON_CONFIGS["kaijuflow"]
    path = os.path.join(test_dir, rel)
    text = _read_text(path)
    if text is None:
        raise ValueError("%s cannot be read" % rel)
    data = json.loads(text)
    play = data.get("play")
    prev = play.get("whenToResolve") if isinstance(play, dict) else None
    value = HEAD_START_ON if enabled else HEAD_START_OFF
    updates = {"play.whenToResolve": value}
    if not enabled and data.get("headStartMigrated") is not True:
        updates["headStartMigrated"] = True
    new = _json_set(text, updates)
    if not json_same(text, new, rel):
        with open(path, "w") as f:
            f.write(new)
    return prev


# --------------------------------------------------------------------------- the indexer command (#302)

KEY_FILE = "indexers.json"  # the stand-in's key file in the test folder: real addresses, keys and each indexer's limits
STANDIN_API_KEY = "stand-in"  # what KaijuFlow sends the stand-in, which drops it and sends the real key (indexer_standin.py)
KF_COPIED = ("pagination", "maxPages")  # a new KaijuFlow entry takes these from the first one
SLUG = re.compile(r"[a-z0-9][a-z0-9-]*$")
ALLOWANCE_RESET = "rolling-24h"
INDEXER_USAGE = ("Usage: testbed.py indexer add <slug> --stash <entry> --searches <n a day> --downloads <n a day> "
                 "[--reset rolling-24h|HH:MM] [--timezone ZONE] [--drop <parameter>]... [--name <shown name>]\n"
                 "       testbed.py indexer on|off|remove <slug>\n"
                 "       testbed.py indexer pace <slug> <seconds of rest after each answer, 0 for no pace>\n"
                 "       testbed.py indexer list")


class IndexerError(ValueError):
    """A plain sentence for the owner; nothing has been written."""


def stash_dir():
    return os.environ.get("STASH_DIR") or os.path.expanduser("~/.stash")


def stash_entry(name, folder=None):
    """The text of a stash entry, found as the stash command finds it: the exact name, or the only one containing it."""
    folder = folder or stash_dir()
    want = name.lower()
    try:
        names = sorted(n for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n)))
    except OSError:
        raise IndexerError("there is no stash at %s" % folder)
    hits = [want] if want in names else [n for n in names if want in n]
    if len(hits) != 1:
        raise IndexerError("no stash entry matches %r (the entries: %s)" % (name, ", ".join(names) or "none") if not hits
                           else "%r matches several stash entries (%s): name one" % (name, ", ".join(hits)))
    return hits[0], _read_text(os.path.join(folder, hits[0])) or ""


def stash_indexer(text, entry):
    """(address, key) of an indexer from its stash entry: the value after "API key:" and the first word after "API URL:",
    the address without a trailing /api (the stand-in adds it). Never puts a value in an error."""
    key = url = None
    for line in text.splitlines():
        label, sep, value = line.partition(":")
        if not sep:
            continue
        label = label.lower()
        if "api key" in label and key is None:
            key = value.strip().split()[0] if value.strip() else None
        elif ("api url" in label or label.strip() == "url") and url is None and value.strip():
            url = value.strip().split()[0]
    if not key:
        raise IndexerError("the stash entry %r has no \"API key:\" line" % entry)
    if not url or not re.match(r"https?://[^/\s]+", url):
        raise IndexerError("the stash entry %r has no \"API URL:\" line with an http(s) address" % entry)
    url = url.rstrip("/")
    if url.endswith("/api"):
        url = url[:-4]
    return url, key


def _limits_text(e):
    if "search_per_day" not in e:
        return "no daily limits"
    zone = " %s" % e["timezone"] if e.get("timezone") else ""
    return "%s searches and %s downloads a day (reset %s%s)" % (e["search_per_day"], e["download_per_day"], e.get("reset", ALLOWANCE_RESET), zone)


def _pace_text(e):
    return "; one request at a time, %s s of rest after each answer" % e["pace_s"] if pace_of(e) else ""


def _summary(slug, e, verb):
    drop = "; dropped parameters: %s" % ", ".join(e["drop_params"]) if e.get("drop_params") else ""
    return "%s: %s, %s; %s%s%s." % (slug, verb, "on" if e.get("enabled", True) else "off", _limits_text(e), drop, _pace_text(e))


def _parse_add(args):
    opts, drop, i = {}, [], 0
    names = {"--stash": "stash", "--searches": "searches", "--downloads": "downloads", "--reset": "reset",
             "--timezone": "timezone", "--name": "name", "--drop": "drop"}
    while i < len(args):
        flag = args[i]
        if flag not in names or i + 1 >= len(args):
            raise IndexerError("%s is not a setting of indexer add (or has no value)" % flag)
        if names[flag] == "drop":
            drop.append(args[i + 1])
        else:
            opts[names[flag]] = args[i + 1]
        i += 2
    for need in ("stash", "searches", "downloads"):
        if need not in opts:
            raise IndexerError("indexer add needs --%s" % need)
    for kind in ("searches", "downloads"):
        if not re.fullmatch(r"\d+", opts[kind]):
            raise IndexerError("--%s needs a whole number" % kind)
    reset = opts.get("reset", ALLOWANCE_RESET)
    if reset != ALLOWANCE_RESET and not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", reset):
        raise IndexerError('--reset needs "%s" or a clock time like "04:00"' % ALLOWANCE_RESET)
    opts["reset"], opts["drop"] = reset, drop
    return opts


def _kf_index(entries, slug):
    """The position of the slug's entry in KaijuFlow's indexers (its address is the stand-in's /<slug>), or None."""
    return next((n for n, e in enumerate(entries) if isinstance(e, dict) and standin_slug(_bare(e.get("url", ""))) == slug), None)


def _altmount_off(text):
    """AltMount's config.yaml with every newznab indexer switched off: only `enabled: true` lines whose flipping changes
    exactly one stremio.indexers.newsnab[n].enabled setting are changed, so nothing else can be touched."""
    lines = text.splitlines()
    before = br.flatten_yaml(text)
    for n, line in enumerate(lines):
        if not re.fullmatch(r"\s*(- )?enabled:\s*true\s*", line):
            continue
        tried = lines[:n] + [line.replace("true", "false")] + lines[n + 1:]
        after = br.flatten_yaml("\n".join(tried) + "\n")
        changed = [k for k in set(before) | set(after) if before.get(k) != after.get(k)]
        if len(changed) == 1 and re.fullmatch(r"stremio\.indexers\.newsnab\[\d+\]\.enabled", changed[0]):
            lines, before = tried, after
    return "\n".join(lines) + "\n"


def _write_private(path, text):
    """Writes a key file readable only by its owner, as the preflight wants it."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(path, 0o600)


def indexer_command(test_dir, args, stamp=None):
    """Runs `indexer add|on|off|remove|pace|list`; returns the lines to print (names, switches, limits and paces only: never a key or
    an address). Everything is worked out before anything is written; each file that changes is backed up first into the
    test folder's backups/. Every write also switches the test copy of AltMount's indexers off (once: then it is off).
    IndexerError (nothing written) when the command cannot be done."""
    if not args or args[0] not in ("add", "on", "off", "remove", "pace", "list"):
        raise IndexerError("choose add, on, off, remove, pace or list\n" + INDEXER_USAGE)
    verb = args[0]
    key_path = os.path.join(test_dir, KEY_FILE)
    kf_path = os.path.join(test_dir, JSON_CONFIGS["kaijuflow"])
    am_path = os.path.join(test_dir, CONFIG_FILES["altmount-kf"])
    key_text = _read_text(key_path)
    keys = json.loads(key_text) if key_text else {"indexers": {}}
    if not isinstance(keys, dict) or not isinstance(keys.get("indexers"), dict):
        raise IndexerError('the key file %s has no "indexers" list' % key_path)
    kf_text = _read_text(kf_path)
    if kf_text is None:
        raise IndexerError("Codename: Kaiju's config %s cannot be read" % JSON_CONFIGS["kaijuflow"])
    kf = json.loads(kf_text)
    kf_list = kf.setdefault("indexers", [])
    if verb == "list":
        out = []
        for slug in sorted(set(keys["indexers"]) | {standin_slug(_bare(e.get("url", ""))) for e in kf_list if isinstance(e, dict)} - {None}):
            e, n = keys["indexers"].get(slug), _kf_index(kf_list, slug)
            where = "key file %s" % ("on" if e.get("enabled", True) else "off") if isinstance(e, dict) else "not in the key file"
            where += ", Codename: Kaiju %s" % (("on" if kf_list[n].get("enabled") else "off") if n is not None else "has none")
            out.append("%s: %s; %s." % (slug, where, _limits_text(e) + _pace_text(e) if isinstance(e, dict) else "no daily limits"))
        return out or ["No indexers yet: add one with testbed.py indexer add."]
    if len(args) < 2 or not SLUG.match(args[1]):
        raise IndexerError("name the indexer by its slug (lower-case letters, digits and dashes)\n" + INDEXER_USAGE)
    slug, n = args[1], _kf_index(kf_list, args[1])
    entry = keys["indexers"].get(slug)
    warning = None
    if verb == "add":
        opts = _parse_add(args[2:])
        entry_name, text = stash_entry(opts["stash"])
        url, key = stash_indexer(text, entry_name)
        new = {"url": url, "apikey": key, "enabled": True}
        if opts["drop"]:
            new["drop_params"] = opts["drop"]
        new.update(search_per_day=int(opts["searches"]), download_per_day=int(opts["downloads"]), reset=opts["reset"])
        if opts.get("timezone"):
            new["timezone"] = opts["timezone"]
        if entry and pace_of(entry):
            new["pace_s"] = entry["pace_s"]  # set by `indexer pace` alone
        keys["indexers"][slug] = new
        if n is None:
            first = next((e for e in kf_list if isinstance(e, dict)), {})
            kf_list.append({"name": opts.get("name") or slug, "url": "http://%s:%d/%s/api" % (STANDIN_HOST, STANDIN_PORT, slug),
                            "apiKey": STANDIN_API_KEY, "enabled": True, **{k: first[k] for k in KF_COPIED if k in first}})
        else:
            kf_list[n]["enabled"] = True
            if opts.get("name"):
                kf_list[n]["name"] = opts["name"]
        said = _summary(slug, new, "added" if entry is None else "written again")
    else:
        if entry is None and n is None:
            raise IndexerError("%s is in neither the key file nor Codename: Kaiju's config: add it with testbed.py indexer add %s ..." % (slug, slug))
        if verb != "remove" and (entry is None or n is None):
            raise IndexerError("%s is %s: add it with testbed.py indexer add %s ..." % (
                slug, "not in the key file" if entry is None else "not in Codename: Kaiju's config", slug))
        if verb == "remove":
            keys["indexers"].pop(slug, None)
            if n is not None:
                kf_list.pop(n)
            said = "%s: removed." % slug
        elif verb == "pace":
            seconds = float(args[2]) if len(args) == 3 and re.fullmatch(r"[0-9]+(\.[0-9]+)?", args[2]) else None
            if seconds is None or seconds > PACE_MAX_S:
                raise IndexerError("indexer pace needs the seconds of rest after each answer, from 0 to %d (0 for no pace)" % PACE_MAX_S)
            entry.pop("pace_s", None)
            if seconds:
                entry["pace_s"] = int(seconds) if seconds.is_integer() else seconds
                pacing = pacing_limits_of(kf_list[n])
                if pacing:
                    warning = ("Warning: %s already has Rate limits set in Codename: Kaiju (%s): the preflight refuses "
                               "a check while both are set, so either take the stand-in pace away "
                               "(python3 -I tools/brain/testbed.py indexer pace %s 0) or clear those Rate limits on "
                               "Codename: Kaiju's Indexers page.") % (slug, pacing_limits_text(pacing), slug)
            said = _summary(slug, entry, "pace set" if seconds else "pace taken away")
        else:
            entry["enabled"] = kf_list[n]["enabled"] = verb == "on"
            said = _summary(slug, entry, "switched " + verb)
    am_text = _read_text(am_path)
    writes = [("standin", key_path, key_text, json.dumps(keys, indent=2) + "\n", KEY_FILE),
              ("kaijuflow", kf_path, kf_text, json.dumps(kf, indent=2, ensure_ascii=False) + "\n", JSON_CONFIGS["kaijuflow"])]
    if am_text is not None:
        writes.append(("altmount-kf", am_path, am_text, _altmount_off(am_text), CONFIG_FILES["altmount-kf"]))
    stamp = stamp or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = [said]
    for side, path, was, now, rel in writes:
        if was is not None and json_same(was, now, rel):
            continue
        if was is not None:
            out.append("%s backed up to %s." % (rel, _backup(test_dir, side, path, stamp)))
        if side == "standin":
            _write_private(path, now)
        else:
            with open(path, "w") as f:
                f.write(now)
        if side == "altmount-kf":
            out.append("AltMount's test copy: its indexers are switched off (Codename: Kaiju searches; AltMount only streams).")
    if len(out) == 1:
        out.append("Nothing changed: the files already say so.")
    if warning:
        out.append(warning)
    return out


# --------------------------------------------------------------------------- switching the TVDB key off and on (#399)

TVDB_ASIDE = "tvdb-moved-aside.json"  # in the test folder, readable only by its owner: what `tvdb off` moved
TVDB_NAMES = ("tvdbApiKey", "tvdbPin")  # under KaijuFlow's searchConfig
TVDB_ON = "python3 -I tools/brain/testbed.py tvdb on"
TVDB_OFF_SENTENCE = ("TVDB is off: Codename: Kaiju's TVDB key is moved aside (testbed.py tvdb off), so its plays look titles up "
                     "without TVDB; put it back with %s unless the check plays without TVDB on purpose." % TVDB_ON)
TVDB_USAGE = "usage: testbed.py tvdb off|on|status"


class TvdbError(ValueError):
    pass


def _kf_config(test_dir):
    path = os.path.join(test_dir, JSON_CONFIGS["kaijuflow"])
    text = _read_text(path)
    if text is None:
        raise TvdbError("Codename: Kaiju's config %s cannot be read" % JSON_CONFIGS["kaijuflow"])
    return path, text, json.loads(text)


def _kf_dump(data, like):
    """The config's text in the layout of `like` (KaijuFlow's: JSON.stringify(data, null, 2), whatever ends it)."""
    second = like.split("\n", 2)[1] if "\n" in like.strip() else None
    indent = len(second) - len(second.lstrip(" ")) if second is not None else None
    return json.dumps(data, indent=indent or None, ensure_ascii=False) + like[len(like.rstrip()):]


def tvdb_state(test_dir):
    """'off' when `tvdb off` moved the key aside, 'on' when KaijuFlow's config holds a TVDB key, else 'none'."""
    if os.path.exists(os.path.join(test_dir, TVDB_ASIDE)):
        return "off"
    data = br.read_json(os.path.join(test_dir, JSON_CONFIGS["kaijuflow"]))
    search = data.get("searchConfig") if isinstance(data, dict) else None
    return "on" if isinstance(search, dict) and search.get("tvdbApiKey") else "none"


def tvdb_command(test_dir, args, stop=None, stamp=None):
    """Runs `tvdb off|on|status`; returns the lines to print (never a key or a PIN). `off` stops KaijuFlow's test copy
    (`stop`, so a running copy cannot write the key it holds back), backs its config up into backups/ and moves
    searchConfig.tvdbApiKey (and tvdbPin) into TVDB_ASIDE, remembering where each stood; `on` puts back exactly that, in
    its place, and removes the file. KaijuFlow reads its config at start: the check's reset starts the copy again.
    TvdbError (nothing written) when it cannot be done."""
    if not args or args[0] not in ("off", "on", "status") or len(args) > 1:
        raise TvdbError("choose off, on or status (%s)" % TVDB_USAGE)
    verb, aside = args[0], os.path.join(test_dir, TVDB_ASIDE)
    state = tvdb_state(test_dir)
    rel = JSON_CONFIGS["kaijuflow"]
    if verb == "status":
        return [{"off": TVDB_OFF_SENTENCE,
                 "on": "TVDB is on: Codename: Kaiju's config holds a TVDB key.",
                 "none": "TVDB is off: Codename: Kaiju's config holds no TVDB key, and nothing is moved aside."}[state]]
    if verb == "off" and state == "off":
        return ["TVDB is already off: its key is in %s; nothing moved. %s puts it back." % (TVDB_ASIDE, TVDB_ON)]
    if verb == "off" and state == "none":
        return ["Codename: Kaiju's config holds no TVDB key: nothing to move."]
    if verb == "on" and state != "off":
        return ["TVDB is on: nothing to put back (no %s in the test folder)." % TVDB_ASIDE]
    path, text, data = _kf_config(test_dir)
    search = data.get("searchConfig")
    if verb == "off":
        order = list(search)
        moved = {n: {"value": search[n], "at": order.index(n)} for n in TVDB_NAMES if n in search}
        data["searchConfig"] = {k: v for k, v in search.items() if k not in moved}
    else:
        moved = br.read_json(aside)
        if not isinstance(moved, dict) or not all(isinstance(m, dict) and "value" in m for m in moved.values()):
            raise TvdbError("%s is not what tvdb off writes; put the key back in Codename: Kaiju's settings by hand" % TVDB_ASIDE)
        items = [(k, v) for k, v in (search if isinstance(search, dict) else {}).items() if k not in moved]
        for name, m in sorted(moved.items(), key=lambda nm: nm[1].get("at", len(items))):
            items.insert(min(int(m.get("at", len(items))), len(items)), (name, m["value"]))
        data["searchConfig"] = dict(items)
    stop = stop or (lambda: _run(compose_cmd(test_dir, "stop", "kaijuflow")))
    if stop() != 0:
        raise TvdbError("Codename: Kaiju's test copy could not be stopped, so it could write its config over the switch; nothing "
                        "moved: run python3 -I tools/brain/testbed.py stop kaijuflow, then testbed.py tvdb %s again" % verb)
    out = ["Codename: Kaiju's test copy stopped, so it cannot write its config over the switch."]
    out.append("%s backed up to %s." % (rel, _backup(test_dir, "kaijuflow", path, stamp or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))))
    what = " and ".join({"tvdbApiKey": "key", "tvdbPin": "PIN"}[n] for n in TVDB_NAMES if n in moved)
    if verb == "off":
        _write_private(aside, json.dumps(moved, indent=2) + "\n")
        with open(path, "w") as f:
            f.write(_kf_dump(data, text))
        out.append("TVDB is off: Codename: Kaiju's TVDB %s moved out of %s into %s (readable only by you)." % (what, rel, TVDB_ASIDE))
    else:
        with open(path, "w") as f:
            f.write(_kf_dump(data, text))
        os.remove(aside)
        out.append("TVDB is on: Codename: Kaiju's TVDB %s put back into %s; %s removed." % (what, rel, TVDB_ASIDE))
    out.append("Codename: Kaiju reads it at start: the next check's reset starts the copy (or python3 -I tools/brain/testbed.py up kaijuflow).")
    return out


def json_same(was, now, rel):
    """Whether a file's new text says what the old one said (JSON compared as data, so a rewrite in another layout is no change)."""
    if rel.endswith(".json"):
        try:
            return json.loads(was) == json.loads(now)
        except ValueError:
            return False
    return was.rstrip("\n") == now.rstrip("\n")


def main(argv):
    test_dir = os.environ.get("TEST_DIR", DEFAULT_TEST_DIR)
    if len(argv) >= 3 and argv[1] == "apply":
        expected = argv[argv.index("--expected") + 1] if "--expected" in argv else None
        try:
            print("\n".join(apply_expected(test_dir, argv[2], expected)))
        except ValueError as e:
            print("Nothing applied: %s." % e)
            return 1
        return 0
    if len(argv) >= 2 and argv[1] == "indexer":
        try:
            print("\n".join(indexer_command(test_dir, argv[2:])))
        except ValueError as e:  # IndexerError, or a file that is not JSON: nothing was written
            print("Nothing changed: %s." % e)
            return 1
        return 0
    if len(argv) >= 2 and argv[1] == "tvdb":
        try:
            print("\n".join(tvdb_command(test_dir, argv[2:])))
        except ValueError as e:  # TvdbError, or a config that is not JSON: nothing was written
            print("Nothing changed: %s." % e)
            return 1
        return 0
    if len(argv) >= 2 and argv[1] == "settings":
        limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else PROVIDER_LIMIT
        print(render_settings(settings_report(test_dir, limit)), end="")
        return 0
    if len(argv) >= 2 and argv[1] == "read-settings":
        snap = read_settings(test_dir)
        if len(argv) > 2:
            if argv[2] not in snap:
                print("No test copy %r: choose one of %s." % (argv[2], ", ".join(snap)))
                return 2
            snap = {argv[2]: snap[argv[2]]}
        print(json.dumps(snap, indent=1, sort_keys=True))
        return 0
    if len(argv) < 2 or argv[1] not in ("up", "stop", "status", "reset", "check"):
        print(__doc__)
        return 2
    cmd, sides = argv[1], argv[2:]
    if cmd not in ("stop", "status"):  # those two are for every copy
        sides = sides or check_sides()
    start = time.time()
    code = 0
    if cmd in ("up", "stop", "status"):
        verb = {"up": "up", "stop": "stop", "status": "ps"}[cmd]
        argv_ = compose_cmd(test_dir, verb, *sides)
        code = _run(argv_)
    else:
        if cmd == "reset":
            reset(test_dir, sides, log=print)
        problems = check_empty(test_dir, sides)
        for p in problems:
            print("NOT EMPTY: " + p)
        if problems:
            code = 1
        else:
            print("EMPTY: every checked test Backend holds no imported item")
    print("done in %d s" % (time.time() - start))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
