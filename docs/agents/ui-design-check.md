# The design check

Every page the owner will look at goes through this before they see it: the settings app, the status board, the Installer's pages, a report page. It is not a pass/fail test; it is looking.

## Every page

1. **Port the chosen prototype.** When the owner picked a prototype, its page code (markup, styles, icons) is moved into the real page and fed real data; it is not rebuilt from words. Only its data stays out: this repo is public, and a snapshot holds this machine's facts. The brief names the prototype's files, and one agent owns the whole look.
2. **Compare side by side, with a fresh agent.** Take shots of the new page on real facts and of the prototype, at the same width. An agent that did not build the page looks at both and lists what differs, the owner's own remarks first, what the page says as well as how it looks. The builder fixes; the same agent looks again.
3. **Nothing left to ask.** Taste is settled by the prototype, then by the owner's earlier words. A page with a known fault or a list of open taste questions is not ready. Dropping something the spec asks for goes to the lead, not to the builder.
4. **Then show the owner**, the prototype and the new page side by side, in one window; after a change, say "reload that tab".

Why: the status board's builders were told not to copy the prototype the owner had picked, and the lead put the page live after reading only its text. The owner, 2026-12-03 (#512): "you made the prototype. Why couldn't you just, you know, use it, basically?"; then, shown a page with known faults: "look you understand the problems and are still showing me so fix the work then show me". It cost 99 minutes.

Shots of any page: `npx playwright screenshot --full-page --viewport-size 1440,900 <address> <file>.png`. Keep them out of git.

**The status board:** `python3 -I tools/brain/statusboard.py serve --port 8490` is a preview on the real facts beside the live one (8479); stop it after. A preview can start the board's fixing agent as the live one does, so don't leave it running. Its prototype is kept on the owner's laptop only, never pushed: `git archive refs/kept/prototype-status-board tools/brain | tar -x -C <empty folder>`, then `python3 -I <folder>/tools/brain/prototype_board/prototype_board.py` (http://127.0.0.1:8480/, layout D, the quest log).

## The settings app

Each page of the settings app (spec #323) also goes through the shots and the checklist below: the builder reads every shot against the checklist, then a fresh reviewer agent reads them too, with or without a prototype. The browser suite `tests/integration/ui-shell.mjs` is its pass/fail test (axe, keyboard, overflow and content x on every page, run by `npm run test:integration -- ui-shell`).

### Taking the shots

```
npm run build && npm run build:ui
systemd-run --user --scope -q -p MemoryMax=6G -p MemorySwapMax=0 bash -c "npm run ui:shots"
```

- Shots of every page at 1440 and 390 in light and dark, plus 1280 light and 1920 dark, land in `ui/.shots/` (gitignored), named `<page>-<theme>-<width>.png`, with `summary.json` (content x, overflow, axe per shot). `npm run ui:shots -- /indexers /usenet` shoots only those pages; `-- --out <folder>` writes elsewhere.
- A page that needs a signed-in viewer is signed in by the script's `before` (a user made through the API, its token where the app reads it). A page's extra states are in its `states` and shot after the page as `<page>-<state>-<theme>-<width>.png` (Biomes: `biomes-added-…`, with two more Biomes).
- The script starts the real server from a throwaway copy of `dist/` and `ui/dist/` with the browser suite's fakes on loopback (`tests/integration/ui/world.mjs`), so it never touches `config/`, the test folder or a test copy. A page that needs a state (a failing indexer, setup half done) sets it up through the world's fakes or the API in the page's own shot step.
- It needs Playwright's Chromium: `npx playwright install chromium-headless-shell` once.

### The checklist (from prototype K's REPORT.md)

Read every shot against each line; write what fails in the ticket's report.

| Item | Pass when |
|---|---|
| Colour | Only role tokens (`ui/src/app/tokens.css`); the build's colour check passes. One accent (cyan); every state also said in words, never by colour alone. |
| Contrast | Text 4.5:1, large text and control borders 3:1, in light and dark (axe in the shots' summary is clean). |
| Focus | A 2px ring, at least 3:1, on every control the keyboard reaches; Escape closes what's open and focus goes back to what opened it. |
| Targets | Buttons 32px tall, rows at least 40px, text links 24px. |
| Type | Body 14px, secondary 13px, section heads 17px on one line with a short summary, page titles 22px; Public Sans for text, Bricolage Grotesque for headings. |
| Spacing | Steps of 4/8/10/12/16/24/32/40; grid gaps 40px across, 32px down; table rows about 56px with 16px side padding. |
| Layout | Sidebar 232px from 1024px, folded into one bar with a Pages menu below; content column at most 1120px with one left edge on every page (content x per width in the summary: one value each); the rail beside the main column from 1280px, under it below; rail heads level with main heads. |
| No sideways movement | No shot scrolls sideways at any width; long names wrap; tables have fixed columns and a flexible name column; overlays open over the page. |
| Actions | One primary button per area; quiet text links for the rest. |
| Saving | A switch says "Saved"; a connection form says its test result in words beside it and keeps what was typed on failure; How the list looks (Playback) is a draft with an "Unsaved changes" bar; removing offers Undo. No `alert()` or `confirm()`. |
| Words | Every state, error and empty page says what is going on and what to do, in the GLOSSARY's words; no upstream name, crown, support links or upstream GitHub. |
| Motion | 100–300ms on one decelerate curve, none with reduced motion. |
| AI tells | No gradients, glows, emoji headings, identical glowing cards or filler copy. |
