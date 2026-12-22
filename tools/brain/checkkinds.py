"""The kinds of real-use check, the one home of their names (retro of 2026-11-30): meta.json's `kind`, the run folder's
name and the report's title. Every tool that writes or reads a check folder takes them from here; test_checkkinds.py
refuses a copy anywhere else."""

QUICK = 'quick check'  # #270
FULL = 'full check'  # #271
DRILL = 'drill-down'  # #272

NAMES = {QUICK: 'Quick check', FULL: 'Full check', DRILL: 'Drill-down'}  # kind -> the name the report and the page give it
PASS_COUNTS = (QUICK, FULL)  # a pass of these is a "last good check" (caselog); a Drill-down plays one title only
