# A right episode under a mis-decoded name, failed by the check (#776)

`visit.json` is Kuruluş Osman S06E30's visit in `2026-12-09T073005Z-full-check`'s `raw.json`: KaijuFlow played
`KuruluAY.Osman.S06E30...`, the show's native name whose UTF-8 was read as Windows-1252 (`KuruluÅŸ`) and then lost
its accents, and the check failed it as the wrong title. Cut down to the visit's first `search`, `list_filter`,
`play_check` and `played` lines; the check's TMDB names of the show were `Founder: Osman` and `Establishment: Osman`.
