Captured for the Case log `fail-play-check-2a72e9d4` (#287): the Drill-down `2026-12-01T043004Z-drill-down`'s one play, kept as `evidence.save` wrote it less `settings.json`, `nzbs/`, `answers/` and `logs/standin.log`; its logs run through `brainreport.scrub_text` (nothing changed).

| Folder | Play | What happened |
|---|---|---|
| `01-soul-mate-s01e71` | Soul Mate S01E71 (the 2005 telenovela, 227 episodes), commit b9c906d (#346's fix in) | KaijuFlow's list held two Sources of one release name, two NZBs of the 2026 Netflix Soul Mate's S01 pack (S01E01 to S01E08). The Play-time check fetched and blocked both (two `play_check` lines, `blocked`), so nothing could play. The quick check counts the checked Sources by distinct release name, counted 1 of 2 and called it a fail, `only 1 of 2 Sources were checked`, instead of nothing to play. Cause present: `sources-counted-by-name`; absent: `../2026-12-01-episode-match/05-soul-mate-s01e71` (the same two Sources, a fail for another reason). |
