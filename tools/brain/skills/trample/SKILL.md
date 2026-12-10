---
name: trample
description: Finished pull requests wait in a line instead of merging at once; `/trample go` tests the whole line on the test machine and merges each change that passed; `/trample off` merges what waits the usual way; `/trample silent` and `/trample stomp` turn the pop-ups off and on.
disable-model-invocation: true
---

# /trample

The owner typed this (GLOSSARY.md, "Trample"; #840). They are not a developer and often talk by voice: answer in plain words, never the tool's names. Run everything from `~/code/KaijuFlow`; `kf-merge` below is `tools/brain/kf-merge`, and `tools/brain/kf_trample.py`'s docstring says what each word does.

Which word came after it:

- **Nothing.** Run `kf-merge trample`. Off, it turns trample on: say that from now on finished work waits in a line, and that `/trample go` tests and merges it. On, it prints the line and every test slot on both machines (the test machine's five, this computer's three): pass all of it on, the slots as a short list ("test machine slot 1: checking #812's merge, 4 minutes so far"), nothing left out.
- **`go`.** Run `kf-merge trample go` in the background (Bash's `run_in_background`: it takes as long as the slowest test), and say that the line is being tested on the test machine. When it ends, tell the owner which changes were merged, which were left out and why in a sentence each (the log it names says more), and what still waits. `Trample stopped` means the test machine or GitHub did not answer: nothing behind it was merged, and the line still waits; say so.
- **`off`.** Run `kf-merge trample off` in the background: it turns trample off at once and then merges what waited the usual way, one at a time (after a `go` that is running ends). Tell the owner each result as above.
- **`silent`** or **`stomp`.** Run `kf-merge trample silent` (no more pop-ups; the sidebar line stays) or `kf-merge trample stomp` (pop-ups again), and say which is now so.

While trample is on, `kf-merge <pr>` puts the pull request in the line instead of merging it: `PR #n WAITING TO MERGE`, exit 3. It is not merged yet; the line in herdr's sidebar ("⏸ 2 waiting to merge") and a quiet pop-up tell the owner each time a change joins or leaves the line.
