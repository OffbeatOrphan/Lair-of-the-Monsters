# The brain tools read what KaijuFlow wrote, never a copy of its rules; Hollywood is part of KaijuFlow

**Note** (2026-12-21, #1236): Hollywood was never built: the search recipes it would have judged were dropped on 2026-12-17 ([ADR 0012](0012-kaiju-search-asks-by-recipe-in-dashes.md)). The rest stands: the brain tools read what Codename: Kaiju wrote or run its code, and Nigella keeps her own copy.

When a brain tool needs to know what KaijuFlow did or would do (which ingredient and pinch found a Source, a title's cake, which Sources are one Release, what a recipe would have found), it reads what KaijuFlow wrote in its step lines, or runs KaijuFlow's own code. It never keeps a Python copy of a KaijuFlow rule. Hollywood is part of KaijuFlow: a development command, never in the release, that runs KaijuFlow's own search, pinches and list rule on a check's stored answers and scores lucky breaks by the release's own rule (#429). The brain tools stay Python; only the rules move. Decided by the owner on 2026-12-02, in the grilling `~/kaijuflow-notes/grill-arch-c23.md`, from candidate 3 of the architecture review of that day.

The owner's words: "Why do we have these things that can't really communicate with each other? … it seems really bad"; "Why can't Hollywood just be Kaiju Flow? And then it wouldn't have to ask, right?"

## Why

- **The copies drift.** Six KaijuFlow rules had hand-made Python twins. #417 had to fix the strict rule in both languages after both passed *Call Me by Your Name* for *Your Name*, and #436 is an ingredient named differently by KaijuFlow and the search record.
- **Hollywood would have been a third Search Flow.** #427 as first written re-ran Search Flow and the early list in Python and planned "rescore when the rules change" for the drift it expected. Inside KaijuFlow a score belongs to the KaijuFlow commit it ran on.
- **A rewrite of the tools buys little.** Most of the brain tools (test copies, the stand-in, reports, Clues, the Casebook) share no rule with KaijuFlow; the copies came from KaijuFlow not writing down what the tools needed.

## Consequences

- **KaijuFlow writes down what the tools used to guess:** each request's ingredient and pinch, the title's cake, each Source's Release. The search record's guesses from the query text (`way_of`, `soup_of`) and the tools' Release rule go.
- **Check folders from before** are caught up by Hollywood re-running KaijuFlow on the answers they stored; folders with no stored answers keep their reports and are not used by Hollywood or the record.
- **The exception is the check's judge, Nigella.** The right-title, right-episode and maybe-film rules a check judges a showing by keep their own copy and the shared table on purpose (`tools/brain/docs/rules.md`, "What is a fail"): a judge that ran KaijuFlow's rule would pass whatever KaijuFlow passes. In Hollywood, Nigella marks each recipe's wrong flavors.
- **A name's plain spellings are shared by the app and the check's judge** (GLOSSARY: Plain spellings), an exception to the judge keeping its own copy, decided by the owner on 2026-12-09 (#777): one copy on each side (`tools/brain/namefold.py`, `src/parsers/nameFold.ts`), both held to the shared list of names and the shared table, so the app and the check always agree on names. The cost, accepted: a check cannot catch a wrong fit by that rule, since its judge fits names the same way.
