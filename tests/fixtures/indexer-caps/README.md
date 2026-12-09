# Indexer caps replies

Real `t=caps` replies, as the indexers sent them (HTTP 200, `text/xml;charset=UTF-8`); none holds a key.

- `drunkenslug-caps.xml`: DrunkenSlug, taken on 2026-11-24 for the review of #279 (a `t=caps` request; DrunkenSlug answers it the same with or without a valid key).
- `ninjacentral-caps.xml`: NinjaCentral, the stand-in's recording of it (`store/baseline/ninjacentral/`, request `api t=caps`), its links rewritten to `@@STANDIN@@` by the stand-in, nothing else changed.
- `drunkenslug-error-wrong-key.xml`: DrunkenSlug's answer to a search with a wrong key, taken the same day: a Newznab `<error>` sent with HTTP 200, which holds no caps.

`tools/brain/test_search_ping.py` holds the preflight's search to the wrong-key answer, and shows a caps reply is no search answer. `tests/unit/kaiju-search.test.ts` reads caps from them (`fetchIndexerCaps`): what Kaiju Search asks an indexer by; `tests/unit/indexer-caps-fetch.test.ts` serves them to the search, which fetches and keeps an indexer's caps itself (#297). When an indexer changes its replies, capture new ones here.

People's and the indexers' email addresses in these answers were replaced by `example.invalid` ones.
