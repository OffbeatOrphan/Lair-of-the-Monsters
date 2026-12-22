# Where GLOSSARY.md's words came from

GLOSSARY.md defines the words as they are today. This page keeps what it used to say about their past: old names, deleted features and what changed when (#1236). Two groups of words are kept elsewhere: the timed runs' words in [ADR 0010](../adr/0010-testing-plays-as-a-real-viewer-watches.md#the-retired-words), and the search recipes' words, never built, in [ADR 0012](../adr/0012-kaiju-search-asks-by-recipe-in-dashes.md#the-recipes-words).

## Old names

Most of the playing and search words were renamed on 2026-12-02, in the owner's grilling of the words (the search words' part is in ADR 0012's note of that day). The code mostly keeps the old names.

| Word today | Called before | Notes |
|---|---|---|
| Showing | a play (the noun) | Only the noun changed: Codename: Kaiju still plays a Source, and a viewer plays a title. |
| Hunt | the Walk | `walk.ts` keeps the old name. |
| Health check | the Play-time check | `playTimeCheck.ts` keeps the old name. |
| Cinema Street | the Play route (from #200), before that NzbDAV's name | The address in the code stays `/play/`. |
| Pulse Hunt | "KaijuFlow ▶ Best", then "KaijuFlow ▶ Play" (the Play entry) | Best until the settings app was redone, Play until 2026-12-02; the button a viewer sees changed with the new app name (#758). The code keeps the Play entry (`playEntry.ts`). |
| Showing context | the Play context | `playContext` in the code. |
| Nothing to show | Nothing to play | |
| Slow showing | a Slow play | |
| Next-episode showing | a Next-episode play | |
| Ingredient | a Way | "way" stays plain English, and the code's word. |
| Player | Platter | Briefly its name on 2026-12-02. |
| Regeneration | the fallback, after upstream's name for it | Renamed 2026-12-01: a rename only. |
| Codename: Kaiju | KaijuFlow | Renamed in the split into two repos (#718). |

In 0.5.0 the app and its release notes took names of their own for nine features (Biome, Ambush, Unravel, Taste Test, Dredge, Poke the Beast, Field Notes, Yamata Reactor, Egress); GLOSSARY.md's "The app's names" maps each to its word. Stalk, for the Hunt, went on `tools/brain/plain-words.txt` at the same time, but nothing users read uses it yet. The release notes of 0.4.0 called the Yamata Reactor the Distributor.

## Deleted features and settings

- **Auto-queue** (deleted in #226): Codename: Kaiju prepared the Healthy Sources of a list on the Backend in the background, right after the list was built and before any showing (setting `autoQueueMode`: the top one, all of them, or off). Deleted with its setting and its control in the settings; an old config's `autoQueueMode` is dropped at startup. The owner chose the Head start to replace it on 2026-11-20. Words it was not to be called: pre-warm, preload, prefetch.
- **The list-time checks** (deleted in #191): the Smart and Fixed checks checked the list before it was shown. The Health check, at the showing, replaced them.
- **Delivery's choices** (deleted in #332 and #334): the inline path, used only with Regeneration off, went with #332; #334 deleted `pipe` and `direct`, the `playDeliveryMethod` setting and both buffer sizes. One way is left.
- **The Head start's old names** (#206): it is upstream's "On Search" (`play.whenToResolve` `on-results`), on by default since #206; "On Click" (`on-tile-selection`) turns it off.

## What changed in a word's meaning

- **Parity** began as "plays like NzbDAV", when NzbDAV was the reference Backend.
- **Gemini** is the owner's name for it, given on 2026-12-06 (#658).
- **Try it** searched The Matrix (1999) and checked only the top Source until #391.
