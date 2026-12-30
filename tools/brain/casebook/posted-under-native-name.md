---
id: posted-under-native-name
title: A title is posted under its native-script name, which KaijuFlow never asks by
kind: nothing to play
step: search
whose: KaijuFlow
status: open
match:
  - rules: 2
    sign: "nothing to play | * | *"
confirm:
  - clue: posted-under-native-name
    answer: yes
fix: "none yet: the owner decides (#477); a proved occurrence files a ready-for-human ticket, Reconsider Latin-only"
seen:
---

## What the viewer saw

A foreign show or an anime with nothing to play: the list held no Source, though the title is on the indexers. (A play that had only failing Sources is the same cause's other face; the live search Clues run only after a play with nothing to play, so it is not looked up yet.)

## Signs

A play with nothing to play whose title the title lookup knows a native-script name for: KaijuFlow's `search` step line names it among the title's other names, from `native`, only proof (`"other_names": [{"name": "주간 합창", "from": "native", "ask": "proof"}]`), and no query of the play's stand-in log asks by it. Matched by `nothing to play | * | *`, so Diagnosis tests it with its normal matching, beside the other nothing-to-play leads.

## Cause

Kaiju Search asks indexers by names in Latin letters only, never by a native-script name from any place (tools/brain/docs/rules.md, "Names are searched in Latin letters only"; the owner's decision of 2026-12-01, kept in the grilling of 2026-12-02). A title whose releases are posted under its native name is then never found by name.

## How it was proved

Not seen yet. The confirming test is the live search Clue `posted-under-native-name`: right after the check it searches the indexers the play asked by each native name the lookup knew (composed, NFC), through the stand-in, and answers yes when a hit is the play's episode by Nigella's rules (the native name followed by its season and episode marker) that the play's own answers did not hold.

## Ruled out

- 2026-12-03, 2026-12-03T004318Z-quick-check, GG Bond S10E02 (evidence/04-gg-bond-s10e02): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-03, 2026-12-03T061151Z-full-check, Amazing Saturday S01E195 (evidence/08-amazing-saturday-s01e195): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-03, 2026-12-03T061151Z-full-check, The Manager S01E50 (evidence/11-the-manager-s01e50): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-03, 2026-12-03T061151Z-full-check, 60 Minutes S30E01 (evidence/14-60-minutes-s30e01): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-03, 2026-12-03T061151Z-full-check, Kiteretsu Daihyakka S01E116 (evidence/17-kiteretsu-daihyakka-s01e116): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-03, 2026-12-03T061151Z-full-check, Ah! My Goddess S01E18 (evidence/18-ah-my-goddess-s01e18): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-03, 2026-12-03T061151Z-full-check, C.I.D. S01E707 (evidence/20-c-i-d-s01e707): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-03, 2026-12-03T061151Z-full-check, The Jeremy Kyle Show S04E201 (evidence/22-the-jeremy-kyle-show-s04e201): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-03, 2026-12-03T061151Z-full-check, The Dr. Oz Show S05E32 (evidence/23-the-dr-oz-show-s05e32): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-03, 2026-12-03T061151Z-full-check, Good Morning America S51E21 (evidence/24-good-morning-america-s51e21): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-08, 2026-12-08T204249Z-full-check, Future Card Buddyfight S04E11 (evidence/05-future-card-buddyfight-s04e11): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-08, 2026-12-08T204249Z-full-check, Alles was zählt S12E227 (evidence/08-alles-was-z-hlt-s12e227): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-08, 2026-12-08T204249Z-full-check, Coronation Street S54E194 (evidence/13-coronation-street-s54e194): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-08, 2026-12-08T204249Z-full-check, LIVE with Kelly and Mark S39E55 (evidence/23-live-with-kelly-and-mark-s39e55): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-08, 2026-12-08T204249Z-full-check, Stick to Football S01E158 (evidence/24-stick-to-football-s01e158): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-08, 2026-12-08T204249Z-full-check, The Drew Barrymore Show S07E107 (evidence/25-the-drew-barrymore-show-s07e107): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-10, 2026-12-10T132524Z-full-check, Crown Court S06E26 (evidence/05-crown-court-s06e26): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-10, 2026-12-10T132524Z-full-check, Chronicles of the Sun S08E85 (evidence/06-chronicles-of-the-sun-s08e85): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-10, 2026-12-10T132524Z-full-check, Champs-Elysées S01E33 (evidence/09-champs-elys-es-s01e33): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-10, 2026-12-10T132524Z-full-check, Late Night with Seth Meyers: Corrections S01E189 (evidence/11-late-night-with-seth-meyers-corrections-s01e189): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-10, 2026-12-10T132524Z-full-check, Holby City S11E17 (evidence/17-holby-city-s11e17): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-10, 2026-12-10T142739Z-quick-check, Law of the Jungle S01E363 (evidence/04-law-of-the-jungle-s01e363): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-10, 2026-12-10T143725Z-drill-down, Casualty S01E02 (evidence/01-casualty-s01e02): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-12, 2026-12-12T104346Z-quick-check, Taff S17E79 (evidence/04-taff-s17e79): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-18, 2026-12-18T070739Z-quick-check, How Do You Play? S01E201 (evidence/04-how-do-you-play-s01e201): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-18, 2026-12-18T072308Z-quick-check, Family Affairs S09E67 (evidence/04-family-affairs-s09e67): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-18, 2026-12-18T072308Z-quick-check, Duel Masters S12E38 (evidence/05-duel-masters-s12e38): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-18, 2026-12-18T064950Z-quick-check, Tom & Jerry Kids Show S04E29 (evidence/05-tom-jerry-kids-show-s04e29): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-18, 2026-12-18T075239Z-drill-down, Tom & Jerry Kids Show S04E29 (evidence/01-tom-jerry-kids-show-s04e29): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-18, 2026-12-18T113558Z-quick-check, Diepe Waters S03E138 (evidence/04-diepe-waters-s03e138): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-18, 2026-12-18T120756Z-quick-check, The Shine S14E01 (evidence/04-the-shine-s14e01): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-20, 2026-12-20T173255Z-quick-check, HANAKAPPA S01E62 (evidence/04-hanakappa-s01e62): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)
- 2026-12-30, 2026-12-30T183032Z-quick-check, Egoli: Place of Gold S07E320 (evidence/04-egoli-place-of-gold-s07e320): matched `nothing to play | * | *` (rules 2), but its confirming test said no: posted-under-native-name answered no (wanted yes). (Diagnosis, #283)

## Fix

None in KaijuFlow until the owner says yes: a proved occurrence files a `ready-for-human` ticket, "Reconsider Latin-only: <title> is posted under its native name", with the Clue's proof (the names searched and the indexers' answers). A native name is asked only after the owner says yes on it (rules.md).

## History

- 2026-12-02: written for #477, from the Latin-only grilling (`~/kaijuflow-notes/grill-latin-only.md`, Q3-Q4), in #369's fix-up 3.
