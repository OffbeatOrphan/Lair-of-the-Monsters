# Upstream provenance

- Source: https://github.com/DSmart33/Usenet-Ultimate
- Release: https://github.com/DSmart33/Usenet-Ultimate/releases/tag/v1.4.1
- Tag: `v1.4.1`
- Annotated tag object: `65de83c7bfdb6762e71023b0bb42a0d325209f22`
- Commit: `499efbdeb631b1b059f8aa70d07c12beaf504876`
- Inventory: 192 original file blobs, 12,132,917 bytes, including 14 binary assets.
- Transfer: supplied Git archive `Usenet-Ultimate-v1.4.1.tar.gz`; its embedded commit comment matches the pinned commit.
- Archive SHA-256: `391c57b6dc6219a20c23df453ab7921bd3a1a6d6c8b2ef6abd7a5d4ec8f95c72`.

## Import mapping and fidelity

| Original path | Path here |
| --- | --- |
| `README.md` | `docs/upstream/README.v1.4.1.md` |
| `LICENSE` | `LICENSE` (unchanged root path) |
| All other original paths | Identical paths |

All 192 original file contents, sizes, and executable permissions must match the [saved manifest](upstream-v1.4.1-manifest.json). The verification report, with the README mapping, is in git history (`docs/kaijuflow/import-verification.json`). Original internal directories and source notices are preserved. The new root README and `docs/kaijuflow/` records are project additions.

## Attribution and rollback

Upstream is MIT licensed: Copyright (c) 2026 Usenet Ultimate Contributors. Root `LICENSE` keeps that notice and adds Codename: Kaiju's own copyright line (#444); the original is Git blob `5bc411160a82a757d004b351a290be3913320707`.

The previous root MIT license, Copyright (c) 2026 ReyesPascal, remains byte-for-byte at `docs/kaijuflow/LICENSE.ReyesPascal`, Git blob `e105fc9452829c8f8308ca1407626209ac892da9`.

The complete pre-import repository, including preliminary plans and helper, is preserved on `archive/pre-upstream-import` at `1d35e9088f7abb5a8b907605b4b06a8960557540`. This ref was verified on GitHub before assembling the cleaned tree. `main` remains unchanged until PR review. After any eventual merge, revert the import commit through a reviewed PR to restore the previous tree; do not force-push or rewrite history.

## Records from before #340's rename

#340 (spec #323) rewrote upstream's names in this project's own records too: the ADRs, the audit and research docs, `evidence/`, the Casebook, the brain tools' fixtures, page archive and retired archive. Each one it rewrote is kept here as it was at `70038a1` (the commit before #340), at its own path under `docs/upstream/` (for example `docs/upstream/tools/brain/casebook/index.json`), so a record still quotes its source word for word and the rewrite can be reverted (owner, 2026-12-01, #340): copy the file back over its path. Live docs and code are not archived; git history has them.

## The old install pieces

Upstream's install guide, first-time setup walkthrough and four auto-installers, kept at the repo's root until the Installer replaced them (ADR 0016, spec #565), are archived in [install/](install/README.md) by #572, each at its old path under that folder; its note says what each was and why it went. `INSTALLATION.md` and `SETUP.md` at the root are now pointers to a Version's Release page.
