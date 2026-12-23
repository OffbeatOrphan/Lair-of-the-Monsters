---
id: nzb-cut-volume-start
title: "The NZB was cut short: it lists a RAR volume without the first article that holds its signature, so AltMount's RAR walk stopped at 'RAR signature not found' after the Health check had passed it."
kind: check miss
step: nzb_fetch
whose: KaijuFlow
status: proved fixed
match:
  - rules: 3
    sign: "check miss | import_wait not ok | AltMount could not process the Source: {\"error\":{\"code\":\"INTERNAL_SERVER_ERROR\",\"details\":\"\",\"message\":\"failed to iterate RAR archive \\\"<id>.part0<n>.rar\\\": rardecode: RAR si"
confirm:
  - clue: rar-volume-start-unlisted
    answer: yes
fix: "#872 (PR #881): the Health check fails a Source whose NZB leaves out an article of a file the video needs, before it asks Usenet anything, and marks that indexer's Source dead"
superseded: 0.9.0
seen:
  - check: 2026-12-11T234027Z-drill-down
    title: The Walking Dead S05E13
    play: evidence/01-the-walking-dead-s05e13
    date: 2026-12-11
    rules: 3
---

## What the viewer saw

A check miss: The Walking Dead S05E13 played, from the next Source (FraMeSToR), after AltMount refused NOGRP's post with 'failed to iterate RAR archive "….part01.rar": rardecode: RAR signature not found'.

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount could not process the Source: {"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"failed to iterate RAR archive \"<id>.part0<n>.rar\": rardecode: RAR si`

- Clue rar-volume-start-unlisted, 2026-12-10T132524Z-full-check: "2198a6ba41f3ef3f27ecdd873ca27899.part24.rar: listed from article 2, 20 of its 293 articles"
- Clue rar-volume-start-unlisted, 2026-12-10T132524Z-full-check: "the NZB lists 25 files of the 51 its subjects number"
- `nzbs/The.Walking.Dead.S05E13.Forget.1080p.BluRay.REMUX.AVC.TrueHD.7.1-NOGRP.nzb`, 2026-12-10T132524Z-full-check: "subject="[25/51] - &quot;2198a6ba41f3ef3f27ecdd873ca27899.part24.rar&quot; yEnc (1/293)""
- `nzbs/The.Walking.Dead.S05E13.Forget.1080p.BluRay.REMUX.AVC.TrueHD.7.1-NOGRP.nzb`, 2026-12-10T132524Z-full-check: "<segment bytes="739648" number="2">" (its message-id left out here; the capture's scrubbed NZB has it as `f25-2@fixture`)
- `logs/altmount-kf-test.log`, 2026-12-10T132524Z-full-check: "rardecode: RAR signature not found"
- Clue rar-volume-start-unlisted, 2026-12-10T132524Z-full-check: "1 of the 24 RAR volumes the NZB lists lacks its article 1:"
- Clue articles-missing, 2026-12-10T132524Z-full-check: "STAT of all 6751 articles of 24 files (par2 left out): 0 missing"

## Cause

NinjaCentral's NZB of the NOGRP post lists 25 files of the post's 51. The last, part24.rar, a full 293-article volume, is listed with 20 articles from article 2, so its first article, where a RAR volume's signature is, is missing. Who cut it is unknown (the owner's decision, 2026-12-11): NinjaCentral may have cut the NZB, or the post itself may have stopped at part24 (Usenet's). The NZB was built about 10 minutes after part24's first article was posted, and no Clue yet asks the provider for the post's files 26 to 51. AltMount's RAR reader (rardecode) checks the signature on each volume it opens; it opened part24 at article 2's bytes and stopped, and AltMount reports the error under the set's first file. The Health check asks only about articles the NZB lists, and every one of those is on the provider, so it passed the Source.

## How it was proved

The confirming test is a recipe of Clues: rar-volume-start-unlisted answers yes. It passes on one occurrence, the Drill-down `2026-12-11T234027Z-drill-down`, which repeated the failure at will (NOGRP refused the same way, FraMeSToR played): its live Clue rar-volume-start-unsigned answered yes. part01 to part23 start with a RAR signature, and part24, read from article 2 (byte 716801), does not.

On the full check where it was first seen (`2026-12-10T132524Z-full-check`, `evidence/24-the-walking-dead-s05e13`) the recipe can't tell: the live Clue did not exist yet. The volume starts of that check's NZB, the same file byte for byte, were read by hand that day with the same result, but no Clue kept them. A Case log calls a cause proved when its recipe passes on a check and on a repeat, so by that rule this cause is probable until a check meets it again with the live Clue's yes. The Case log's own "proved" came from the Clue before its correction (History, 2026-12-11).
Written up from Case log `check-miss-import-wait-d5ef5f96` (the notes repo, `diagnosis/cases/check-miss-import-wait-d5ef5f96/`).

## Ruled out

- The file the post names part01.rar is not the start of a RAR set (an obfuscated or misnamed post, or not RAR data), so the walk fails at its very first volume, as AltMount's message reads.: refuted (The walk did not stop at part01. part01's first article starts with RAR5's signature 526172211a070100 (research 1, read live at 14:24Z). AltMount names the set by its first file whichever volume failed, so the part01 in its message is the set's name, not the volume that failed.; Case log `check-miss-import-wait-d5ef5f96`, hypothesis 2).
- The NZB was cut short on its way to AltMount (the stand-in's recording, or Codename: Kaiju's fetch or upload), not by the indexer.: refuted (The kept NZB (618435 bytes) is well-formed and ends with newznab's stamp and </nzb>. It is the same 618435 bytes the stand-in recorded from NinjaCentral, and byte-for-byte the kept answer body (cmp, 2026-12-10T14:24Z). AltMount's copy from its failed folder is the same size. The NZB left the indexer as it is.; Case log `check-miss-import-wait-d5ef5f96`, hypothesis 3).
- A known path changed: AltMount's gap placeholders for part23's 8 omitted articles (its degraded import) put wrong bytes where rardecode reads a block header, and the walk fails inside part23.: refuted (The error is rardecode's ErrNoSig, which it raises only when it opens a volume and finds no signature at its start (bufio.go findSig, via readerVolume.init; research 1). Wrong bytes where a block header is read inside part23 would fail that header's check, not the signature check. part23 is listed from its article 1, and that article starts with RAR5's signature (research 1); its 8 placeholders are articles 267 to 292, at its end. The first volume after it, part24, is listed from article 2, and its first listed bytes are not a signature (research 1).; Case log `check-miss-import-wait-d5ef5f96`, hypothesis 4).

## Fix

#872 (PR #881). The cut NZB is not Codename: Kaiju's fault (the indexer's or Usenet's, which is unknown), but passing it was: the Health check asked only about the articles the NZB lists. It now looks first for a number missing between 1 and the highest one listed in a file the video needs. This NZB fails there for "The NZB leaves out article 1 of 2198a6ba41f3ef3f27ecdd873ca27899.part24.rar", and AltMount never gets it. Seen at work in the Drill-down `2026-12-12T024241Z-drill-down`, played before the merge in the waiting batch's copy: NOGRP came up first, its `play_check` said `blocked` for that reason after 59 ms, there was no `import_wait` for it, AltMount's log never names it, and the next Source (FraMeSToR) played.

## History

- 2026-12-10: written up from Case log `check-miss-import-wait-d5ef5f96` (probable) by the diagnosing agent (#287).
- 2026-12-11: the Clue `rar-volume-start-unlisted` corrected. It took AltMount's count of segments read as how far the walk got, but rardecode reads the volumes several at a time, so the count cannot say which volume failed. It now says yes only with `rar-volume-start-unsigned`'s kept answer. So the recipe no longer passes on the full check of 2026-12-10 (can't tell), which left `seen`; "How it was proved" says what each run showed, and the arguments from that count left "Ruled out".
- 2026-12-11: the Health check learns to see the hole (#872, PR #881), so "Fix" names that in place of a workaround; the entry stays open until a Drill-down proves it.
- 2026-12-12: `whose` is now KaijuFlow, as the field says who can fix it and the Health check was what passed the cut NZB; who cut it stays unknown ("Cause").
- 2026-12-12: proved fixed by the Drill-down 2026-12-12T024241Z-drill-down: The Walking Dead S05E13 played with no failure (evidence/01-the-walking-dead-s05e13). (Drill-down, #272)
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in AltMount v0.4.0, which 0.9.0 took out. A lead only for plays AltMount made.
