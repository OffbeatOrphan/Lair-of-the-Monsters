Two Drill-downs the quick check's judge (`quickcheck.judge`) got wrong although KaijuFlow did the right thing (#359; `test_quickcheck.py`, `DrillDownJudgeTest`). Each folder is the Drill-down's one visit, cut from `~/kaijuflow-notes/brain-runs/<check>/`:

- `check.json`: `commit`, `indexers`, `titles` and `started` from its `meta.json`; its `raw.json`'s visit without `steps` and `imports` (the test takes the steps from `steps.jsonl` through `quickcheck.visit_steps`, as the check does: they come out the same as the steps `raw.json` kept); and `outcomes_then`, the outcome the check wrote then.
- `steps.jsonl`: the play's evidence folder's `steps.jsonl` (KaijuFlow's `[KF-STEP]` lines, dev switch on), unchanged.

Left out: `settings.json`, `answers/`, `nzbs/` and the logs. Both files run through `brainreport.scrub_text` (nothing changed); they hold no key, address or link.

| Folder | Cut from | What happened |
|---|---|---|
| `043004Z-soul-mate-s01e71` | `2026-12-01T043004Z-drill-down`, `evidence/01-soul-mate-s01e71`, commit b9c906d (#346's fix in) | Soul Mate S01E71 (the 2005 telenovela). The list held two Sources of one release name, two NinjaCentral NZBs of the 2026 Netflix Soul Mate's S01 pack; the Play-time check blocked both (two `play_check` lines). The judge counted checked Sources by distinct name, 1 of 2, and said **fail**, `only 1 of 2 Sources were checked`, not nothing to play (Case log `fail-play-check-2a72e9d4`, Casebook `check-counts-sources-by-name`, PR #358, which cut the same play's evidence folder for its Clue). |
| `042845Z-battle-through-the-heavens` | `2026-12-01T042845Z-drill-down`, `evidence/01-battle-through-the-heavens-the-battle-of-two-emperors`, commit 1c4f675 | Battle Through the Heavens: The Battle of Two Emperors (tt51165610, 2026). KaijuFlow played `[Shridhuu] Battle Through the Heavens Movie - Battle of the Two Emperors [2160p HEVC + DDP2.0, AAC2.0, AAC2.0 HiFi]`, kept as a **maybe** under #345's yearless film rule (its played line's `flow`); it is the film. The judge's strict rule needs the label's name whole and said **wrong title**, `the name ... is not in it` (Case log `wrong-title-first-byte-6f7606e1`). |
