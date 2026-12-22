# Review standards

Two rules for reviewing a change, each with the mistake it comes from. Their one home is `tools/brain/docs/rules.md` ("A test reaches the caller", "KaijuFlow is tested in a check's order"); this page keeps their examples for a reviewer.

## A test reaches the code that uses the change

Why: a test that pins only a new helper still passes when the caller never uses it.

Example: #131's test checked `healthCheckWorkerCount` but not that the coordinator passes its value to the health-check workers (both deleted since, #191). The test should have gone through the coordinator, or through the batch call it makes.

## KaijuFlow is tested in a check's order

Why: inside a check Codename: Kaiju is restarted by the reset with its `config.json` kept (`testbed._restore` restores only the stores it names), and only then does the check start the stand-in, the one way Codename: Kaiju reaches an indexer. Anything it does at startup meets no indexer.

Example: #297 fetched each indexer's caps at startup and, on a failure, waited an hour before trying again. In a check the startup fetch always failed, so every check searched by IMDb only. The build agent, both first reviewers and the first fix agent all reasoned from "the reset wipes the config". The test should have started Codename: Kaiju with nothing listening on the indexer's address and brought the indexer up after (`caps-at-startup.mjs`, its second scenario).
