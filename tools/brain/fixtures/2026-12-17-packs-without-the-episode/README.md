Captured for the Case log `check-miss-import-wait-f98e6990` (#287): two check misses in which the Play-time check passed a season pack that does not hold the asked episode, and AltMount then answered "No media file in Stremio release matched the requested episode". Each folder is the check's own evidence folder (`evidence.save`, #280), kept as written less `settings.json`, `pool.jsonl`, `nzbs/`, `answers/`, `diagnosis.json` and `logs/standin.log`; its logs run through `brainreport.scrub_text` (nothing changed). Both hold the tag Codename: Kaiju puts on the name of each NZB it hands AltMount since #989 (`….kj-24386df7.nzb`).

| Folder | Check, Source | What happened |
|---|---|---|
| `05-inuyasha-s01e73` | `2026-12-17T155127Z-quick-check`, `InuYasha.S01.1080p.NF.WEB-DL.AAC2.0.x264-Erai-raws` | 27 loose videos named `[Erai-raws] InuYasha - 001 …` to `027`, no season or episode marker. The pass rule lets files with no marker pass, so the check sampled 001 and passed the pack for episode 73. Cause present: `check-passed-numbered-pack-without-episode`. |
| `11-slam-dunk-s01e43` | `2026-12-17T135857Z-full-check-no-head-start`, `Slam.Dunk.S01.Bluray.EAC3.2.0.1080p.x265-iVy` | A RAR set of 127 parts holding S01E01 to S01E26. The check read one part's header, which names S01E15 alone, and judges an archive's names only when the list is the whole release's, so it passed the pack for S01E43. Cause present: `check-passed-archive-pack-read-in-part`. |

Each is the other's cause-absent capture.
