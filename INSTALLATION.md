# Installing KaijuFlow

KaijuFlow installs on a Linux computer with Docker already installed (Docker and Docker Compose, running). The Installer never installs or changes Docker (ADR 0016).

1. Open the Release page of the Version you want, on [the repo's Releases](https://github.com/ReyesPascal/KaijuFlow/releases).
2. Copy its install line into a terminal, once, and type your password when `sudo` asks.

The line checks Docker and stops with plain words when Docker or Compose is missing or not running. It makes `~/kaijuflow` (that Version's compose file, KaijuFlow and its AltMount, and both apps' settings, all yours), picks a free port (1337 when free) and says which, starts KaijuFlow and waits until it answers, sets up the small helper service and adds a KaijuFlow icon. It ends by saying where KaijuFlow is on this computer and the address the TV will use. Open KaijuFlow from the icon; first-time setup starts by itself ([SETUP.md](SETUP.md)).

To remove KaijuFlow, copy the removal line from the same Release page. It removes KaijuFlow's containers, its two images, the icon and the helper, and keeps `~/kaijuflow` with your settings, so the install line run again puts KaijuFlow back as it was.

The full guide is #522. The old install guide and upstream's auto-installers are archived in [docs/upstream/install/](docs/upstream/install/README.md).
