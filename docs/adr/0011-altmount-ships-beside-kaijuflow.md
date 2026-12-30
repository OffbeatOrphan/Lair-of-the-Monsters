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

**Superseded 2026-12-22** (spec #1313, #1314, the owner's decision). From 0.9.0 Codename: Kaiju is one container and ships no AltMount: the Yamata Reactor inside the app's own image prepares and serves the film (ADR 0001, ADR 0019). So there is no second image to pin, no AltMount to set up on first start, and no watch for its new versions (the tool and its workflow are deleted). What a stranger does stays as decided here: one install, one place to enter the Usenet provider.

What is left of AltMount is the way back to 0.8.0. An update from 0.8.0 copies the `altmount` folder with the settings before AltMount's container goes, and leaves the folder where it is; going back, by itself after a failed update or by hand, puts both folders back. The installer handles that folder only where it is found and never makes one, so a first install of 0.9.0 has none. `startup-check.json` still says `altmount: "reached"`, because 0.8.0's helper asks for it; it now tells whether the Yamata Reactor was reached.

**Note 2026-12-28** (spec #1409, #1412, #1413). From 0.9.5 the two remnants above no longer hold: the helper copies and puts back the settings folder alone (any `altmount` folder left by 0.8.0 or older is never copied or touched), and `startup-check.json` writes `reactor` and `reactorDetail` in place of `altmount` (the helper of 0.9.5 still accepts `altmount`, for going back to 0.9.4; from 0.9.6 on it does not, #1435; ADR 0017).
