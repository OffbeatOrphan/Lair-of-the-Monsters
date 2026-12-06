# A film played as its sample, and passed by the check (#611)

`visit.json` is UNABOMBER's visit in `2026-12-02T135955Z-full-check`'s `raw.json`: KaijuFlow played the Source's
`Sample.mkv` (315 MB of a 25.7 GB Source) and the check counted the play as right. Cut down to the played release in
`found` and its first `played` line; `runtime_min` is TMDB's, from the check's `search-record.json`. The check kept no
video length then, so it is judged by size.
