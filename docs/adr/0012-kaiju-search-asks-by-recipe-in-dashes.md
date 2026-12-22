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

## The recipes' words

The words of the recipes, as GLOSSARY.md defined them before they were dropped; GLOSSARY.md keeps a line for each that points here (#1236). They describe what was planned, never built.

**Cake**:
A kind of title that one recipe is for: anime series, anime film, foreign series, foreign film, series, film, daily. The Title lookup decides a title's cake, once, and everything after it reads that one. Called a Soup, briefly a Dish, until 2026-12-02.
_Avoid_: Soup, Dish, title kind, category

**Recipe**:
A cake's ingredients in pinches, the order Kaiju Search asks them in: pinch 1 always, each later pinch only when the pinches before it found no sure Source the list keeps. A recipe names its ingredients without any title's own words: `name:anilist` stands for every AniList name a title is asked by, and an ID ingredient is skipped on an indexer that cannot search by that ID. A title's ingredients are its cake's recipe filled in from that title.
_Avoid_: search plan, playbook

**Pinch**:
One step of a recipe: the ingredients asked together. Called a Dash until 2026-12-02.
_Avoid_: Dash, round, stage, course, layer, salted

**Wrong flavor**:
A sure Source of the wrong title that an ingredient brought into a list, as the name search brought *Call Me by Your Name* in for *Your Name.*: it may play perfectly, it is just not what was asked for. Nigella marks them, and each counts against the recipe that asked that ingredient. Called Glazed until 2026-12-02.
_Avoid_: Glazed, salted, spoiled, harm

**Hollywood**:
The judge of recipes: a development command in Codename: Kaiju's own code, never in the release, that runs Codename: Kaiju's real search, pinches and list rule on a check's stored indexer answers and shows what each recipe would have found and cost, without one search (ADR 0015). Nigella marks the wrong flavors among each recipe's sure Sources, and lucky breaks are counted by the release's own rule. Its scores are kept in the private notes repo beside the check folders, one scoreboard per cake, never overwritten (a rescore adds), each naming the Codename: Kaiju version and Nigella's table version (#427).
_Avoid_: taste test, replay (the retired Recording replay)

**Lucky break**:
A blind-bake title that only asking every ingredient saved: the recipe alone would have found no sure Source, and either asking every ingredient found one, or the shown Source came only from ingredients outside the recipe, even if the recipe had other maybes. A single title cannot tell a false alarm from a real miss, so the rule takes the cheaper mistake: a false alarm costs searches, a missed one costs showings. In a check, a title of the second kind is a lucky break only when health-checking down the recipe's own list as Pulse Hunt would (no import) finds nothing that passes. Three close together send the cake back to asking every ingredient. The release (#429) and Hollywood count them by the same rule. Called a Close miss until 2026-12-02.
_Avoid_: Close miss, Missing ingredient, miss (a check miss is something else), recipe fail

**Blind bake**:
The title drawn at random, unannounced, that asks every ingredient: each cake's titles are counted in blocks of 20, and exactly one title in each block, at a random place, is a blind bake (the chance rises from 1 in 20 to certain at the 20th if none came yet; each block starts again at 1 in 20). The longest gap is 38 titles; the cost stays 1 in 20. The draw uses the operating system's secure random source; tests fix it so they repeat.
_Avoid_: the full ask, 1 title in 20, every 20th title, spot check, Sampler, Tasting menu

**Trophied**:
Said of a cake's recipe in the Cookbook, the one the release asks by; before the cake's first Bake-off, its starting recipe. A Showstopper or a Money Maker becomes trophied.
_Avoid_: Championed, champion, Signature, solved (a Case log's word)

**Cookbook**:
The trophied recipes, one per cake.
_Avoid_: search book, recipe book

**Bake-off**:
A cake's test: six cooks each make a recipe for the cake, and Hollywood scores every recipe against the trophied one on titles of that cake played while asking every ingredient; a recipe that wins becomes trophied.
_Avoid_: re-test, tournament

**Challenge**:
One batch of a Bake-off: the cooks hand in their recipes for the cake, then new titles of it are played asking every ingredient, and Hollywood scores the recipes on those titles only.
_Avoid_: round, course, heat

**Showstopper**:
A recipe that beat the trophied one in a Bake-off by finding more: at least five wins, no loss, and no more searches or wrong flavors than the trophied one. It becomes trophied ahead of a cheaper one. Called a Star Baker until 2026-12-02.
_Avoid_: Star Baker, better recipe, winner

**Money Maker**:
A recipe that beat the trophied one in a Bake-off by costing less: no loss in at least thirty titles, at least a fifth fewer searches, and no more wrong flavors than the trophied one.
_Avoid_: cheaper recipe, Maker

**Soggy Bottom**:
A recipe that is neither a Showstopper nor a Money Maker in a Bake-off; the trophied recipe stays ahead of it.
_Avoid_: loser, failed recipe

**Cook**:
One of the six named agents (Jasmine, Rahul, Janusz, Reno, Reyes, Casper) that make a recipe for a cake in a Bake-off: it looks into the cake's record, tries recipes in Hollywood, and keeps a memory of its past trials and errors so it cooks better next time.
_Avoid_: chef, solver
