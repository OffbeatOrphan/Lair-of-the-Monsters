<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/banner-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/readme/banner-light.png">
    <img alt="KaijuFlow" src="docs/assets/readme/banner-light.png" width="600">
  </picture>
</p>

# KaijuFlow

[![KaijuFlow CI](https://github.com/ReyesPascal/KaijuFlow/actions/workflows/ci.yml/badge.svg)](https://github.com/ReyesPascal/KaijuFlow/actions/workflows/ci.yml)

Find a film or an episode on Usenet and play it in Stremio, or another player, at its original quality. KaijuFlow runs on your own computer, with your own Usenet provider and indexers.

When you press play, KaijuFlow checks a release before it plays it, and moves on to the next one when it is broken. It streams through [AltMount](https://github.com/kipsilabs/altmount), which is installed with it and set up for you.

The first Version, 0.1.0, is the Beta.

## What you need

- A Linux computer (64-bit Intel or AMD) with Docker and Docker Compose already installed
- A Usenet provider
- At least one indexer
- A free TMDB key (setup asks for it, and it takes about two minutes)

## Install

1. Open the [latest release](https://github.com/ReyesPascal/KaijuFlow/releases/latest).
2. Copy its install line into a terminal, and type your password when asked.
3. Open KaijuFlow from its new icon. First-time setup starts by itself.

More: [installing, updating and removing](INSTALLATION.md), and [first-time setup](SETUP.md).

## Developing

[DEVELOPING.md](DEVELOPING.md) says how KaijuFlow is built and tested. The decisions behind it are in [docs/adr](docs/adr/).

Keep passwords, API keys, logs and your own settings out of Git.

## Where it came from

KaijuFlow started in November 2026 from v1.4.1 of an MIT-licensed project, and much of it has been rewritten since. [UPSTREAM.md](docs/upstream/UPSTREAM.md) names that project and gives its credit.

## License

[MIT](LICENSE).
