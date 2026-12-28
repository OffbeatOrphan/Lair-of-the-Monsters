# The Installer is a compose folder made by one copied command

The Installer is one line the owner copies from a Version's Release page into a terminal, once. It makes `~/kaijuflow`, holding KaijuFlow's own compose file (KaijuFlow and AltMount, both pinned to the Version) and the settings of both, picks a free port (1337 when free) and says which, starts KaijuFlow, and adds a KaijuFlow icon. It uses the Docker already on the laptop and never installs or changes it. A second line removes KaijuFlow and keeps the folder. Decided by the owner on 2026-12-03 in the grilling of #490 ("I already have Docker. Gonna mess it up. What if I wanted it to be automatically installed into a compose file", "I don't really want to deal with an app center"; then "A" of four ways to do it). Record: `grill-installer-490.md` in the notes repo.

## Why

The research for #485 recommended a `.deb` file: a double-click opens Ubuntu's App Center, nothing is typed, and the package brings Docker with it. The owner turned it down: the other laptop already has Docker, which a package that depends on Docker could disturb, and the owner does not want the App Center. Of the compose ways, pasting the file into a tool like Portainer needs such a tool on the laptop, and adding KaijuFlow's containers into a compose file of the owner's own was out, because an install or an update would rewrite part of a file that is not KaijuFlow's. KaijuFlow's own folder keeps the file the Updater (#491) changes KaijuFlow's alone.

## Consequences

- The Beta's bar on map #484 and the glossary's "Installer" say "one command copied from the Release page, once" instead of "no terminal".
- Starting with the laptop rests on Docker starting at boot and the containers' restart setting; the command checks the first and says so when it is off, without changing it.
- The TV reaches KaijuFlow at the laptop's address over plain `http://` (tried with 0.1.0 on 2026-12-06: the owner's TCL TV, in Nuvio 1.1.1, took the plain link and played); KaijuFlow warns when the laptop's address no longer matches the TV's link. The secure link comes after the Beta.
- A `.deb`, or any no-terminal Installer, can come back after the Beta if strangers need one.
- The Installer also sets up the Updater's helper service, its one piece outside `~/kaijuflow`, and the removal line removes it (ADR 0017, #491).
- The line asks for the password once: it runs with `sudo` (the owner's choice on spec #565, Q5: "Use sudo", over needing to be in Docker's group). So it runs Docker as root, needs no Docker group and still never changes Docker, and it works for the user behind `sudo`: the folder and the icon are that user's. Without `sudo`, it stops and says how to run it.
- The helper's service is not the only piece outside `~/kaijuflow` (the line above, and ADR 0017's first line, said it was): the helper's program lives where only root can change it, so nothing running as the owner, KaijuFlow included, can change what runs as root, and the icon lives among the owner's apps. The removal line removes both (spec #565).

**Amended 2026-12-22** (spec #1313, #1314). From 0.9.0 the compose file holds one container, Codename: Kaiju's own, pinned to the Version, and the folder its settings alone (`config`): the Yamata Reactor inside that container took AltMount's place (ADR 0011, ADR 0019). A folder that 0.8.0 or older made also has `altmount`; the Installer copies it with the settings and puts it back on the way back to such a Version, and never makes one. All else here stands.

**Note 2026-12-28** (spec #1409, #1413). From 0.9.5 the sentence above on the `altmount` folder no longer holds: the Installer copies and puts back the settings folder (`config`) alone, and an `altmount` folder left by 0.8.0 or older is never copied, put back or changed (ADR 0017).
