# Power Test's page

One page per build on claude.ai (#884), private to the owner. Everything on it comes from the build's folder (`~/kaijuflow-notes/builds/<ticket>/<branch>/`): never type on the page, and never write its documents by hand. Any session can carry on with it from here. `PP` below is `python3 -I tools/brain/powerpage.py`, `B` is `<ticket> <branch>`.

You need the claude.ai artifact tools. A helper gets them with `kf-agent --full`.

## Make the page (once, before the building starts)

1. `publish_files` with `tools/brain/powerpage/index.html` as `index.html`, icon `checklist`, and as title the change in a few plain words, without the ticket's number (the page adds it).
2. `declare_capabilities`: `{"db": {"rules": [{"path": "", "read": "view", "write": "owner"}]}}`.
3. `get_artifact`: its read mode must be `owner`. Anything else: tell the lead, send nothing. Never share it.
4. `PP link B <link>`, put the link on the ticket, then send. From a new link on, everything is sent anew.

## Send (after every step of the build, and during a test)

1. `PP unsent B` prints the page's link, the exact `db_write`, and the `db_query` that reads it back.
2. Do both, as printed.
3. `PP sent B`, with the lines the query gave on its input (a heredoc with quoted `'EOF'`). Copy them from the query's answer, never from step 1: only what was read back counts as sent.
4. Again until it says "Nothing to send".

`db_write` refuses the batch, as something is already there? Nothing was written: another session was first. Do the second `db_query` that `unsent` printed (it finds `page/now`), give its lines to `PP sent B`, and start again at 1.

`unsent` says first when a run has ended and steps of its checks never came into the record, with the `PP take` that puts them in.

## A test that runs now

`PP follow B <run>`, started in the background before the check, puts each step into the record and prints a line whenever there are steps to send; send then. It ends by itself. It died, or the check is over: `PP take B <run> <check folder>` puts in what is missing, each step once. Nothing is taken into a run the record doesn't know, nor a check that is already in another run.

The run's beginning and end, the answers, the yes and the agents' messages come into the record through Power Test's own tools. A line for "Building" is yours: `PP work B now|done|review|github "<plain words>"`.

## Good to know

- Keys, logins and addresses are taken out before anything is printed. "Nothing is given out" means that search could not run: repair that, don't go round it.
- `n steps are not on the page yet` at "ready to merge": send, as above.
- After a change of `index.html`: `docs/agents/ui-design-check.md`, then publish it over the pages of the builds still going on (`slug` and `base_version`). What was sent stays.
