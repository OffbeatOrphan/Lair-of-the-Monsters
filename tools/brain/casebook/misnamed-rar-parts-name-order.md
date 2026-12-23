---
id: misnamed-rar-parts-name-order
title: A RAR5 set named .partNN.rar with some parts' names rotated against their volume numbers was refused by AltMount, which orders volumes by name.
kind: check miss
step: import_wait
whose: AltMount
status: open
match:
  - rules: 2
    sign: "check miss | import_wait not ok | AltMount could not process the Source: {\"error\":{\"code\":\"INTERNAL_SERVER_ERROR\",\"details\":\"\",\"message\":\"failed to iterate RAR archive \\\"<release>."
confirm:
  - clue: rar-part-names-out-of-posting-order
    answer: yes
  - clue: articles-missing
    answer: no
  - clue: segment-crc-bad
    answer: no
fix: "Workaround to weigh: KaijuFlow could read a .partNN.rar set's RAR5 volume numbers when its NZB posts parts out of name order, and rename them in volume order before upload, as Unscramble does for number-named sets (an ADR 0005 amendment, the owner's)"
superseded: 0.9.0
seen:
  - check: 2026-12-03T061151Z-full-check
    title: The Iron Giant
    play: evidence/07-the-iron-giant
    date: 2026-12-03
    rules: 2
  - check: 2026-12-03T073658Z-drill-down
    title: The Iron Giant
    play: evidence/01-the-iron-giant
    date: 2026-12-03
    rules: 2
---

## What the viewer saw

Nothing wrong: the showing regenerated to the next Source (SALMON) and played, 10 to 15 s later than it would have; the check counted a check miss.

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount could not process the Source: {"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"failed to iterate RAR archive \"<release>.`

- Clue rar-part-names-out-of-posting-order, 2026-12-03T061151Z-full-check: "part054.rar posted 52nd of 148"
- `logs/altmount-kf-test.log`, 2026-12-03T061151Z-full-check: "rardecode: bad volume number"
- `nzbs/The.Iron.Giant.1999.2160p.BluRay.Upscale.REMUX.DTS.5.1.x264-PoF.nzb`, 2026-12-03T061151Z-full-check: "[052/148] - &quot;The.Iron.Giant.1999.2160p.BluRay.Upscale.REMUX.DTS.5.1.x264-PoF.part054.rar&quot;"
- `nzbs/The.Iron.Giant.1999.2160p.BluRay.Upscale.REMUX.DTS.5.1.x264-PoF.nzb`, 2026-12-03T061151Z-full-check: "[055/148] - &quot;The.Iron.Giant.1999.2160p.BluRay.Upscale.REMUX.DTS.5.1.x264-PoF.part053.rar&quot;"

## Cause

The PoF REMUX set's parts part051 to part054 carry names rotated by one against their RAR5 volume numbers (part054, posted 52nd, holds the 51st volume), while the NZB's posting order is the volume order. AltMount v0.4.0 puts volumes in order by name, so rardecode opened part051 as the 51st volume, read a header naming the 52nd and stopped: 'bad volume number'. KaijuFlow's Health check samples 3 parts and Unscramble (ADR 0005) reorders only number-named sets, so neither caught it. The workaround, as for Scrambled RAR sets: read a named set's RAR5 volume numbers when its NZB posts parts out of name order, and rename them in volume order before upload.

## How it was proved

The confirming test is a recipe of Clues: rar-part-names-out-of-posting-order answers yes, articles-missing answers no, segment-crc-bad answers no. It passed on 2026-12-03T061151Z-full-check (check), 2026-12-03T073658Z-drill-down (repeat). Proved: it was repeated at will (2026-12-03T073658Z-drill-down).
Written up from Case log `check-miss-import-wait-b153a7c9` (the notes repo, `diagnosis/cases/check-miss-import-wait-b153a7c9/`).

## Ruled out

- The names are right and AltMount loses a set whose padding changes (part09 then part010, part099 then part0100): rardecode asks for part10 and part100, and AltMount's lookup of a name it does not hold gives a wrong part or none. Whose: AltMount; step import_wait.: refuted (AltMount resolves a volume name by its number whatever the padding (research 1), and rardecode got well past both padding changes' first one: AltMount read 50 segments, one per volume header, so it followed part01 to part09, then part10 resolved to part010, up to part050, and failed at the next, part051, the first part whose header disagrees with its name (research 2). A failure at a padding change would have come at volume 10 or 100.; Case log `check-miss-import-wait-b153a7c9`, hypothesis 2).
- A known cause: an article of a part is missing or damaged, so rardecode read a broken header and took it for another volume. Whose: Usenet's; step import_wait.: refuted (Every article is there and the ones read are intact: a STAT of all 18,457 articles found none missing, three BODYs of part080 match their trailers, and the live read of research 2 got a 222 for every part's first article and a well-formed RAR5 header from each.; Case log `check-miss-import-wait-b153a7c9`, hypothesis 3).

## Fix

Not KaijuFlow's to fix (AltMount's ordering by name; NzbDAV reads the headers), so no ticket. The workaround to weigh: when a `.partNN.rar` set's NZB posts parts out of the order of their names (the Clue `rar-part-names-out-of-posting-order` reads it from the subjects alone), read each part's RAR5 volume number from its first article, as Unscramble does, and rename the parts in volume order before upload. That extends [ADR 0005](../../../docs/adr/0005-unscramble-rar-sets-before-upload.md), which reorders number-named sets only: the owner's call. Until then the showing regenerates to the next Source, as here. Proof would wait on a Drill-down of The Iron Giant (`python3 -I tools/brain/brainrun.py drill --title tt0129167`).

## History

- 2026-12-03: written up from Case log `check-miss-import-wait-b153a7c9` (proved) by the diagnosing agent (#287).
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in AltMount v0.4.0, which 0.9.0 took out; the Yamata Reactor orders volumes by their own headers. A lead only for plays AltMount made.
