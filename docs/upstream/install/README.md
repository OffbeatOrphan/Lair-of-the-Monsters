# Upstream's old install pieces (archived by #572)

These files were how upstream v1.4.1 installed and set up the app. KaijuFlow kept them at the repo's root, with the smallest edits (upstream's names taken out by #340, removed indexer kinds by #438 and #439), until the Installer replaced them (ADR 0016, spec #565). They are archived here, not deleted (the owner's answer 8 in the sort of 2026-12-03: "don't delete the old docs archive them somewhere and make note"). Each keeps its old path under this folder, so its own links still work; `git log --follow` on a file shows its history before the move.

## What each file was

| Archived file | Where it was | What it was |
| --- | --- | --- |
| `INSTALLATION.md` | `INSTALLATION.md` | The install guide: Docker Compose by hand on Windows, macOS or Linux, in three scenarios (this computer only; the home network over HTTPS with DuckDNS and Caddy; a public server, by links to other guides). |
| `SETUP.md` | `SETUP.md` | The first-time setup walkthrough after installing: the account, indexers, NzbDAV, adding the add-on in Stremio and the recommended settings of the old app. |
| `auto-installers/README.md` | `auto-installers/README.md` | The auto-installers' own guide: which script matches which scenario of `INSTALLATION.md`, and their arguments. |
| `auto-installers/auto-install-localhost-Mac-Linux.sh` | `auto-installers/` | Scenario 1 (this computer only) of `INSTALLATION.md` as one script, for macOS and Linux. |
| `auto-installers/auto-install-localhost-Windows.ps1` | `auto-installers/` | The same, in PowerShell for Windows. |
| `auto-installers/auto-install-LAN-Mac-Linux.sh` | `auto-installers/` | Scenario 2 (the home network over HTTPS with DuckDNS and Caddy) as one script, for macOS and Linux. |
| `auto-installers/auto-install-LAN-Windows.ps1` | `auto-installers/` | The same, in PowerShell for Windows. |

## Why they went

Someone who followed them would not get a KaijuFlow that plays (spec #565, Problem Statement 2):

- they set up NzbDAV, which KaijuFlow no longer uses: KaijuFlow ships with AltMount beside it (ADR 0011);
- they pull an image, `ghcr.io/reyespascal/kaijuflow:latest`, that was never published; a Version is an image named by fingerprint (ADR 0018);
- they add Watchtower, which updates every container nightly by itself; KaijuFlow updates only when the owner clicks (ADR 0017);
- they target Windows and Mac; KaijuFlow is for Linux only (map #484);
- they build their own folders wherever they are run; the Installer makes one folder, `~/kaijuflow`, from one line copied from a Version's Release page (ADR 0016).

`INSTALLATION.md` and `SETUP.md` at the repo's root are now short pointers to a Version's Release page. The full guide is #522.
