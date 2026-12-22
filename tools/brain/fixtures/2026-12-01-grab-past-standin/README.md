Captured for the Clue `grab-past-standin` (#287, Case log `fail-indexer-page-463a95c3`; `test_diagnosis.py` CLUE_CAPTURES).

| Folder | Cut from | What happened |
|---|---|---|
| `01-battle-through-the-heavens` | `2026-12-01T040000Z-drill-down`, `evidence/01-battle-through-the-heavens-the-battle-of-two-emperors` (a Drill-down's own evidence folder, #280) | Battle Through the Heavens: The Battle of Two Emperors (tt51165610). The list held 14 Sources, all DrunkenSlug's. The stand-in's key file named DrunkenSlug `https://api.drunkenslug.com` while its answers' links are on `https://drunkenslug.com`, so the stand-in left the links as they were (its rewrite matches the key file's host only) and scrubbed the key in them to `***`. KaijuFlow fetched every NZB from `https://drunkenslug.com/getnzb/...`, past the stand-in, and DrunkenSlug refused each grab: `Incorrect user credentials (code 100)`. DrunkenSlug was then skipped for the Walk, and the failure video played. Cause present: yes. Kept as `evidence.save` wrote it, less `settings.json` and `answers/` (the Clue reads KaijuFlow's log only); its logs run through `brainreport.scrub_text` (nothing changed). |

The cause-absent capture is `../2026-11-24-diagnosis/287-girlfriends-log-cut`: every grab there, DrunkenSlug's too, went to the stand-in (`http://host.docker.internal:1340/<indexer>/nzb/<token>`).
