# AltMount ships beside KaijuFlow, set up by KaijuFlow

KaijuFlow's one compose file runs two containers: KaijuFlow and AltMount's official image, pinned to a version KaijuFlow is tested with. On first start KaijuFlow sets AltMount up itself (its user and key, its Stremio integration switched on, the Usenet provider the user entered once in KaijuFlow) and hides it: a stranger installs with one `docker compose up`, never opens AltMount's own UI, and sees AltMount only as a status line. Decided by the owner on 2026-11-30 in the settings UI grilling ("it should be built into KaijuFlow"; of the two ways to build that, "B sounds good").

## Why

KaijuFlow plays only through AltMount (ADR 0001, ADR 0009), and a stranger can't be expected to install and configure a second app correctly: its Stremio integration is off by default, and the Usenet provider had to be typed twice, once in AltMount and once in KaijuFlow for the Play-time check. Putting AltMount inside KaijuFlow's own image was the other way to build it in. It was turned down because KaijuFlow would then build and patch a Go program in its Node image, and AltMount's fixes would reach users only through KaijuFlow's releases. Beside, in the same compose file, feels the same to the user and keeps AltMount's image AltMount's.

## Consequences

- KaijuFlow's compose file, install docs and auto-installers are rewritten for KaijuFlow plus AltMount (they still set up NzbDAV today).
- KaijuFlow owns AltMount's first-start setup: registering its user, reading its key, writing its `config.yaml` (providers, `stremio.enabled`). AltMount's API never returns a provider's password, so the provider login is entered once in KaijuFlow and written to both.
- Moving the pinned AltMount version is KaijuFlow's job, done after a check passes on the new version. A new AltMount version is told to the owner by itself, as a `chore` issue on the status board (#640, `tools/brain/altmountwatch.py`); nothing moves the pin by itself.
- Pointing KaijuFlow at an AltMount the user already runs is put off (not decided).

**Amended 2026-12-17** (#913). Codename: Kaiju's image now holds a Go program of its own, the Distributor (ADR 0019), which the Why above counted against building AltMount in. The reason still holds for AltMount: it stays its own image, unpatched and pinned. With the Distributor in use, the provider's login is no longer written to AltMount, which gets the Distributor's address and a login of its own instead.
