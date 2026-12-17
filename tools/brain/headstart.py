"""The Head start's recorded test (#1035): would trying other copies first make a play start sooner?

    python3 -I tools/brain/headstart.py forecast                     titles, requests and days by the key file's limits; asks nothing
    python3 -I tools/brain/headstart.py record <name>                record, or go on with, <runs root>/<name>; needs the owner's go
    python3 -I tools/brain/headstart.py report <name>                replay the five rules on a recording and judge them; asks nothing
    python3 -I tools/brain/headstart.py dry-run [--folder DIR] [--depth N]
                                                                     the whole path over stand-ins on this machine; asks nothing

`record` asks TMDB, the indexers and the Usenet provider (headstart_record.py). Ctrl-C (or SIGTERM) stops it cleanly; the
same command goes on where it was. How many copies of each indexer it fetches: DEPTH, there. A dry run can try another number
for every indexer but DrunkenSlug (--depth), on the same stand-ins. `report` writes <runs root>/<name>/report.md and prints it
(headstart_judge.py).
Format of a recording: docs/formats.md, "The Head start recording". The steps: RUNBOOK.md, "The Head start recording".
"""
import argparse
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off sys.path
import allowance  # noqa: E402
import common  # noqa: E402
import headstart_judge  # noqa: E402
import headstart_record  # noqa: E402

DEFAULT_RUNS_ROOT = os.path.expanduser('~/kaijuflow-notes/brain-runs')
REPORT = 'report.md'
DRY_UPLOADS, DRY_MAYBES = 9, 2  # what each stand-in indexer has of a title, whatever the depth: so two depths can be compared


def write_report(folder):
    """The report of a recording, written beside it; returns its text."""
    text = headstart_judge.report(folder)
    with open(os.path.join(folder, REPORT), 'w') as f:
        f.write(text)
    return text


def forecast_lines(limits):
    """What a recording asks of each indexer and how long it takes by their limits, one line each."""
    f = headstart_record.forecast(limits)
    out = [f"{f['titles']} titles, before swaps and titles done again, at the most requests seen for one title:"]
    for slug, need in f['by'].items():
        out.append(f"  {limits[slug]['name']}: {need['search']} of {limits[slug]['search']} searches a day, "
                   f"{need['download']} of {limits[slug]['download']} downloads a day: {need['days']} days")
    slug, kind = f['tight']
    return out + [f"About {f['days']} days of allowance; {limits[slug]['name']}'s {allowance.KIND_NAMES[kind]} decide."]


def dry_run(folder, say=print, each=2, depth=None):
    """Records `each` titles of every kind over the stand-in world, with a limit, a refusal and a swap on the way, then
    replays and judges them. `depth`: how many copies of each indexer but DrunkenSlug; DEPTH's without it. Returns the report's text."""
    sys.path.insert(0, os.path.join(HERE, 'headstart'))
    import standins
    with standins.world(folder, dict.fromkeys(headstart_record.KINDS, each), limit={'slug': 'ninjacentral', 'search': 16},
                        error={'slug': 'nzbgeek', 'search': 8}, alone=[2], say=say, uploads=DRY_UPLOADS, maybes=DRY_MAYBES) as w:
        if depth:
            w.cfg['depth'] = {s: n if s == 'drunkenslug' else depth for s, n in headstart_record.DEPTH.items()}
        headstart_record.record(w.cfg, w.io)
        strays = w.strays()
        if strays:
            raise headstart_record.Refused(f'The dry run asked for something outside its stand-ins: {strays}')
        return write_report(os.path.join(w.cfg['runs_root'], w.cfg['name']))


def build_parser():
    ap = argparse.ArgumentParser(prog='headstart.py', description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    for cmd, what in (('forecast', 'how long a recording takes by the limits'), ('record', 'record, or go on with, a recording'),
                      ('report', 'replay the rules on a recording and judge them')):
        p = sub.add_parser(cmd, help=what)
        if cmd != 'forecast':
            p.add_argument('name', help='the folder in the runs root, e.g. head-start-2026-12-18')
        p.add_argument('--test-dir', default=os.environ.get('TEST_DIR', common.DEFAULT_TEST_DIR))
        p.add_argument('--runs-root', default=DEFAULT_RUNS_ROOT)
    p = sub.add_parser('dry-run', help='the whole path over stand-ins')
    p.add_argument('--folder', help='kept after; without it a temporary folder, removed')
    p.add_argument('--depth', type=int, choices=range(1, DRY_UPLOADS + 1), metavar='N',
                   help=f'copies of each indexer but DrunkenSlug, 1 to {DRY_UPLOADS}; without it what a recording has')
    return ap


def main(argv):
    a = build_parser().parse_args(argv)
    try:
        if a.cmd == 'dry-run':
            if a.folder and os.path.isdir(a.folder) and os.listdir(a.folder):
                raise headstart_record.Refused(f'{a.folder} is not empty: the dry run needs a folder of its own.')
            with tempfile.TemporaryDirectory(prefix='head-start-dry-run-') as tmp:
                print(dry_run(a.folder or tmp, say=lambda line: print(line, flush=True), depth=a.depth))
            return 0
        cfg = {'test_dir': a.test_dir, 'runs_root': a.runs_root}
        if a.cmd == 'forecast':
            limits, problem = allowance.load_limits(allowance.limits_path(cfg))
            missing = [] if problem else [s for s in headstart_record.INDEXERS if s not in limits]
            if problem or missing:
                raise headstart_record.Refused(problem or f"The key file has no daily limits for {', '.join(missing)}.")
            print('\n'.join(forecast_lines(limits)))
            return 0
        if a.cmd == 'report':
            folder = os.path.join(a.runs_root, a.name)
            if not os.path.isfile(os.path.join(folder, 'recording.jsonl')):
                raise headstart_record.Refused(f'There is no recording in {folder}.')
            print(write_report(folder))
            return 0
        return 0 if headstart_record.record({**cfg, 'name': a.name}) == 'done' else 130
    except (headstart_record.Refused, RuntimeError) as e:
        print(e)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
