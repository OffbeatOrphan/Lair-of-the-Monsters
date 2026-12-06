<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/banner-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/readme/banner-light.png">
    <img alt="KaijuFlow" src="docs/assets/readme/banner-light.png" width="600">
  </picture>
</p>

# KaijuFlow

[![KaijuFlow CI](https://github.com/ReyesPascal/KaijuFlow/actions/workflows/ci.yml/badge.svg)](https://github.com/ReyesPascal/KaijuFlow/actions/workflows/ci.yml)

Private, self-hosted Usenet discovery, verification, Regeneration, and original-quality streaming for Stremio and other players.

KaijuFlow checks a Source's health, so the title you press is the one that plays, and hands it to AltMount, its one Backend, to stream. Every change is measured on Brain against KaijuFlow's own previous run: first no fails, then the fastest time from title to video.

It started from an upstream MIT-licensed release (v1.4.1): the backend, React UI and media assets, search and indexer integrations, NNTP providers, Smart and Fixed health checks (deleted in #191: KaijuFlow checks a Source when it is played), archive inspection, automatic fallback (KaijuFlow's Regeneration), caches, installation scripts, and Docker tooling. It streams through AltMount alone; NzbDAV streaming was removed (#188). See [docs/upstream/UPSTREAM.md](docs/upstream/UPSTREAM.md) for provenance and licensing.

## Getting started

<details>
<summary><strong>Installation and setup</strong></summary>

A Version installs from its Release page on Linux with Docker already installed: [INSTALLATION.md](INSTALLATION.md) and [SETUP.md](SETUP.md) say how. Upstream's old install guides and auto-installers are archived in [docs/upstream/install/](docs/upstream/install/README.md); the original release README is preserved [verbatim](docs/upstream/README.v1.4.1.md).

Keep provider credentials, indexer keys, private configuration, logs, and runtime data out of Git.

</details>

## Developing KaijuFlow

Building it, testing it, the speed and real-use checks, the dev switch and the owner's tuning numbers: [DEVELOPING.md](DEVELOPING.md).

## Project records

- [Roadmap and acceptance gates](docs/kaijuflow/ROADMAP.md)
- [Audit findings and development decisions](docs/kaijuflow/AUDIT.md)
- Next session: the handoff note, in the private notes repo (in this repo before 2026-11-24): the index `~/kaijuflow-notes/NEXT_SESSION.md` and one file per open lead in `~/kaijuflow-notes/leads/` (since 2026-12-03)
- [Source manifest](docs/upstream/upstream-v1.4.1-manifest.json) and [validation evidence](docs/kaijuflow/import-verification.json)

Brain and its working containers and streaming configuration are outside this development task. No production deployment is authorized.

## License

The original upstream [MIT license](LICENSE), with its copyright notice, is preserved exactly at the root. The previous ReyesPascal MIT notice is preserved [separately](docs/kaijuflow/LICENSE.ReyesPascal), on `archive/pre-upstream-import`, and in Git history.
