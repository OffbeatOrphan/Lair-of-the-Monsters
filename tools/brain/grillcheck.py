"""The grilling-files check (#480), run by `npm run check:brain` through test_grill_check.py.

A grilling (the questions and answers of a /grilling session) lives in the notes repo, `~/kaijuflow-notes/`, never in
this one (rules.md, "Grillings live in the notes repo"): four grilling files at the repo root rode on `title-lookup-369`
to one merge from main (#394). The check refuses any tracked file named `grill-*.md`, in any folder.
"""
import fnmatch
import posixpath


def problems(paths):
    """One line per tracked grilling file in `paths` (repo-relative, as `git ls-files` prints them); empty when none."""
    return [f'{p}: a grilling file is tracked; grillings go in ~/kaijuflow-notes/'
            for p in paths if fnmatch.fnmatchcase(posixpath.basename(p), 'grill-*.md')]
