# The facts page before a grilling

Before a grilling with the owner, one helper gathers the facts on one page, so the session that asks the questions stays small (the owner, 2026-12-06, #664).

## For the lead

1. Save the owner's words in the grilling's file, `~/kaijuflow-notes/grill-<slug>.md`, then start one helper, before you read code, logs or tickets yourself:
   ``kf-agent facts-<slug> --job read --report ~/kaijuflow-notes/facts-<slug>.md 'Follow docs/agents/facts-brief.md. The grilling: ~/kaijuflow-notes/grill-<slug>.md. Report: ~/kaijuflow-notes/facts-<slug>.md. Its last line is `DONE facts`.'``
2. Wait with `kf-wait-agent facts-<slug>` in the background, and tell the owner the questions come after it.
3. Read the page whole, once: it is the one report made for that (`kf-wait-agent facts-<slug> --now --full`). A fact that turns up missing during the grilling goes to the same helper (`herdr agent prompt facts-<slug> "..."`).

`/milestone` has its own helper for this, the sort.

## For the helper

You only read: change no code, ticket or note but your page and `<report>-progress.md` beside it. No live step. Start no other agents.

- Read the grilling's file first, then whatever answers it: the code, the tickets with their comments, `tools/brain/docs/rules.md` and `docs/adr/` for what the owner has decided already, the notes, the last checks' reports.
- **The page is at most 60 lines.** It opens with a summary of at most 15 lines, above any `##` heading: what is true today, and what the owner has to decide. Then:
  - `## Facts`: one line each, with where it is (file:line, ticket, report), measured rather than remembered.
  - `## Decided already`: the owner's words that bear on it, with the date.
  - `## To decide`: each choice only the owner can make, with what each answer changes for them.
  - `## Not known`: what you could not find out.
- Its last line, with nothing after it: `DONE facts`.
