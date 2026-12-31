# Kaiju Search asks backup indexers only on a miss

An indexer can be a backup: a switch per indexer on the Indexers page, saved in its config, off by default. Kaiju Search asks the other indexers first, every way, as before. Only when all of them have answered, failed or timed out with no sure Source the list keeps (the test the list already uses to go out early, #301: after its dedup and the user's filters) does it ask the backups, the same ways, and the list waits for them as for any indexer, each bounded by its own timeout. An indexer that answers an error or "limit reached" counts as finding nothing, so the backups are asked; nothing switches over because an indexer runs low. With every indexer a backup, or none, all are asked at once, as before. Decided by the owner on 2026-12-02 in spec #437, built in #448.

The owner's words: "NinjaCentral is so fast, and it gets like 90-95% of all my stuff usually. And then DrunkenSlug gets some of the rarer stuff, older stuff, or older seasons of shows. So it makes sense, especially with the usage allowance, to make it tiered."

## Why

- **Allowances run out unevenly.** Asking every indexer for every title spends each one's daily searches at the same rate, so the smallest allowance (DrunkenSlug's 1000 searches and 100 downloads a day) runs out first and blocks the full check. In #381/#389's 30 titles NinjaCentral answered in about 0.4 s and DrunkenSlug in about 1.6 s; the played Release was NinjaCentral's alone 13 times and DrunkenSlug's alone 4 times. A backup spends its allowance only on the titles that need it.
- **One test, already proven.** "No sure Source the list keeps" is the list deadline's test (#301), so a maybe, a filtered-out sure Source or a failed indexer all mean the same here as there. A backup opens on the same kind of miss as a recipe's next dash (ADR 0012).
- **Never switching on a low allowance.** Switching to a backup when an indexer runs low was the other choice, and the owner turned it down ("never switch"). An indexer that answers "limit reached" simply finds nothing, so the backups are asked for that title.

## Consequences

- **A slower list on a miss.** A title the others miss waits for them, then for the backups. The `list` step line says whether the backups were asked and why (`backup` `asked` with `backup_why` `no sure Source`, `nothing found` or `no answer`, or `not needed`), and the check report says how many titles asked them.
- **Found-by is unchanged.** Each find still names its indexer, so a check sees what a backup alone found.
- **The brain tools budget a backup for the misses**, a part of the check's searches and downloads, the other indexers keeping the whole budget: the numbers are the rule [The allowance](../../tools/brain/docs/rules.md#the-allowance)'s. The test copies hold DrunkenSlug as the backup (the expected settings).
- **Each indexer has its own switch** (ADR 0013: only the owner's own indexers). Several backups had no order among them and were asked at once, until the note on their order below.
- **Dashes (spec #425, #428).** When #428 builds Kaiju Search's recipes in dashes (ADR 0012), a backup becomes one dash rule. Until then the two tiers here (the others, then the backups) are the only ones.

## Note, 2026-12-02: backups and pinches

The "one dash rule" above is now decided (grilling `~/kaijuflow-notes/grill-arch-c14.md`, answers 5, 13 and 14; dash is now **Pinch**, way **Ingredient**, GLOSSARY.md). Once Kaiju Search asks by recipe (#428), the other indexers go through every pinch of the recipe first; only when the list would still keep no sure Source do the backups go through the same recipe, from pinch 1. Asking each pinch of the others and then of the backups before the next pinch was the other choice, turned down: it spends the backup's allowance on titles a later pinch of the others would have found, to save about a second on the titles only a backup has. A blind bake asks every ingredient of the other indexers only; the backups keep this ADR's rule there too, as checks already do.

## Note, 2026-12-03: the backups asked when every sure Source fails

A title never gives up while a backup has not been asked (spec #530, built in #537; grilling `~/kaijuflow-notes/grill-rar4-0009.md`, "The design as decided" 4). The owner: "if the choice is between no video and using another index you have, it's a no-brainer." So the backups are asked a second time: when the list did not need them (`not needed`) and a hunt of the title has no sure Source left, every sure Source it held having failed (its Health check, or its grab as a bad Source) with no indexer still to answer (#301), the hunt asks them once, the same ingredients the others were asked, through Kaiju Search's own backup half. Their Sources join the hunt as a slower indexer's do: merged into Releases with what the list holds (a Release already tried is not hunted twice; one that no indexer handed over was not tried, whichever hunt of the title found it so, #1400), the sure ones before the maybes the hunt has not reached, their maybes after the list's, and the unsure odd names of both last; a healthy maybe is held while the ask is out, and when the backups find nothing sure, fail or time out, the hunt goes on to the maybes as before. One showing asks once, whichever of its hunts (the Head start's, a press of Pulse Hunt joining it, a clicked entry's, #255) gets there first. The `search` step line says it (`backup` `asked`, `backup_why` `every sure Source failed`), and the check report counts it with the other titles that asked the backups. Never on every title: only after every sure Source failed, so the allowance rule's numbers are unchanged; the first check after it shows what the new ask costs. Evidence: Ah! My Goddess S01E18 in the full check of 2026-12-03 (Case log `nothing-to-play-play-check-05259b79`): both sure Sources failed their Health check, and DrunkenSlug, which holds the right episode, was never asked.

## Note, 2026-12-31: the backups do not wait for Rate limits

With Rate limits an indexer's searches can wait for their turn, up to a search's own time limit (#1478). "All of them have answered, failed or timed out" would then hold the whole list for a wait in which nobody is asked anything. So in this one case the backups are asked earlier: when every search that was sent has been answered, none brought a sure Source the list keeps, and what is left only waits for its turn. The waiting searches keep their place, and what they find joins the list later, as a slower indexer's does. An answer still on its way is waited for as before, and with a sure Source from any indexer no backup is asked. The cost is the backup's allowance for a title the waiting indexer may have had; the gain is a list without the wait.

## Note, 2026-12-31: an indexer that rests

An indexer in a Cooldown, or whose key was refused, is not asked (#1477). For the backups it counts as one that answered an error: they are asked when the others hold no sure Source the list keeps, and not because it rests. A list that misses an indexer which is no backup is shown, not saved.

A backup that rests or does not answer counts by whether it was needed. When the backups were asked, as there was no sure Source, a list that misses one of them is shown, not saved, whatever else it holds: saved, it would keep a Biome without a playable Source for as long as the list is, though the backup is back. When they were not needed, a resting backup changes nothing and the list is saved. If a Biome then finds no sure Source of its own in that saved list, or every sure Source of a hunt failed, and a backup asked for it does not answer, the saved list stays as it was and the ask is not used up: the next list that needs the backups asks them again. The cost is one more ask of a backup that failed, at each opening that needs it; one that rests gets no request.

## Note, 2026-12-31: the backups have an order

The switch is now a choice for each indexer: Main, Backup 1, Backup 2 and so on, up to Backup n-1 for n indexers (#1494). Some backups are worth more than others and should be spared, and asked at once they all spend their allowance on the same miss. The main indexers are asked first. While no sure Source the list keeps is there, Backup 1 is asked, then Backup 2, and so on; everything this ADR says of "the backups" holds for each step in its turn, "the others" being those before it.

- Several indexers can share a step and are then asked together. A number nobody has is passed over. With no main indexer the lowest step in use is asked first, so when all share one step they are asked at once, as before.
- A step that rests, fails or refuses counts as bringing nothing: the next is asked, and the list is shown, not saved. One that only waits for its turn under its Rate limits is not waited for.
- When every sure Source of a hunt failed, the hunt asks the next step not asked yet, and again after that while some are left. A Biome that keeps no sure Source of a saved list does the same; each step is asked once for every Biome.
- Ranking is optional: `backup: true` in the settings is Backup 1, so what was a backup before stays one and is asked as before. Backup 2 and up add `backupLevel`; an older Version passes over it and still sees a backup.

The cost is time: a title that only the last step has waits for each step before it, each bounded by its own timeout.
