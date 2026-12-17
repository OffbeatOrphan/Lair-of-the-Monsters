# Kaiju Search asks by a championed recipe, in dashes

**Dropped** (2026-12-17): the recipes are not built, and spec #425 with its tickets is closed, not planned. Kaiju Search keeps asking every ingredient at once. What changed since the decision:

- **Searches are not short.** An indexer asked every ingredient gets about 8 searches a title (199 for 26 titles in the full check of 2026-12-10), far under the daily limits in use.
- **The list no longer waits for every search.** It goes out on the first sure match of any one search (#980), so asking in pinches would save the list little time.
- **The cost of building it stayed the same:** Hollywood, the Bake-offs and their cooks, and the release's own watch.

Worth a new look if viewers with small daily limits run short of searches; the simple form first: by name only when the IDs found no sure Source. What checks already keep (#426) stays. The rest of this page is the decision as it was made.

Kaiju Search will no longer ask every way at once. Each soup (a kind of title: anime series, anime film, foreign series, foreign film, series, film, daily soup) gets a recipe: its ways in dashes. Dash 1 is always asked. Each later dash is asked only when the dashes before it found no sure Source. The recipes the release uses are the Cookbook's. A recipe gets into the Cookbook only by winning a Bake-off, judged by Hollywood on stored indexer answers from titles played asking every way. This replaces the "all at once" of #285. Decided by the owner on 2026-12-01, in the grilling `~/kaijuflow-notes/grill-search-recipes.md`, after the after run of spec #369 (#389).

The owner's words: "how am I supposed to know? Because the results didn't really seem like it gave me enough information to make that choice … my intuition tells me that keeping everything is probably not the right way to do it, but cutting things that I don't know if they're going to be helpful or not … is also another thing altogether"; "it's kind of like cooking, you know, like seasoning … this is more like, you know, how do we season the soup".

## Why

- **Asking every way costs too much.** Spec #369's ways nearly doubled the searches, 200 → 373 for 15 titles, and about 16 → 32 for an anime episode. Each indexer allows a fixed number of searches a day, and a viewer's indexers are the same accounts they watch with.
- **Cutting a way blind costs too much too.** In 15 titles no new way found a played Source alone, but zero in 15 still allows a way to earn on up to 1 title in 5. Proving that a way earns on fewer than 1 title in 50 takes about 150 titles of its soup (research, notes repo: `research_notes/2026-12-01-recipes-sampling.md`). A dash keeps a quiet way, and spends its searches only on the titles that need it.
- **Dashes are proven elsewhere.** Sonarr and Radarr ask by ID first and by name only when the ID search came back empty, and for anime Sonarr asks everything at once (`research_notes/2026-12-01-recipes-priorart.md`). KaijuFlow opens the next dash on "no sure Source", so one wrong release cannot block the names.
- **The choice can be judged without spending searches.** A check that asks every way stores every answer, so Hollywood can rebuild exactly what any recipe would have found and spent: the full-information case (`research_notes/2026-12-01-recipes-offline.md`). What would have *played* stays unknown, so a title is scored as a loss only when the recipe left no healthy sure Source.

## Consequences

- **A slower list for some titles.** A title whose dash 1 finds no sure Source waits for dash 2. Hollywood reports how much later those lists come.
- **Learning happens in dev; the release follows the Cookbook.** Until a soup has a champion, it uses the starting recipe:
  - dash 1: IDs and the main name;
  - dash 2: the other names;
  - dash 3: the episode number counted straight through, AniList's season names and a cour's own numbering.

  Anime soups keep the other names in dash 1. A show's Search memory way always joins dash 1.
- **The release keeps watching.** One title in 20 of each soup asks every way. When the recipe misses a sure Source the full ask found, 3 times close together, that soup goes back to asking every way on that machine, with a note in settings and nothing sent anywhere. In a check, the same 3 close misses file a `ready-for-human` Bake-off ticket.
- **A way is cut only on evidence:** about 150 titles of its soup with no earn. Until then a quiet way moves to a later dash.
- **Checks always ask every way and keep every search answer.** They pick titles to fill the soups that are least settled.
- **Six named cooks compete in Bake-offs:** Jasmine, Rahul, Janusz, Reno, Reyes and Casper are agents, each with a memory. A recipe is championed as a Star Baker (better) or a Money Maker (cheaper). A Soggy Bottom loses to the champion.

## Note, 2026-12-02: the words were renamed

This ADR keeps the words it was decided in. The owner renamed them in the grilling `~/kaijuflow-notes/grill-arch-c23.md` (answers 22–46); GLOSSARY.md holds the new ones:

- way → **Ingredient**; dash → **Pinch**; soup → **Cake**;
- champion, championed → **Trophied** (said of a cake's recipe in the Cookbook); Star Baker → **Showstopper**;
- close miss → **Lucky break** (its rule: answers 30 and 33); glazed → **Wrong flavor**, marked by the check's judge, **Nigella**;
- "one title in 20 of each soup asks every way" → **Blind bake**: one title at a random place in each block of 20 of a cake (answer 34), not a fixed 1 in 20.

Kept: Recipe, Cookbook, Bake-off, Challenge, Cook, Hollywood, Money Maker, Soggy Bottom.

## Note, 2026-12-10: foreign cakes keep their other names in pinch 1

The starting recipe above puts the other names in dash 2 (pinch 2) for every cake but anime. The foreign cakes, foreign series and foreign film (TMDB's original language not English), keep them in pinch 1 too, as the anime cakes do: they are asked beside the main name, at most 3. The owner decided this for foreign series on #852, and #386 already asked a foreign film's this way. A recipe for a foreign cake, the starting one included (#428), keeps them there.
