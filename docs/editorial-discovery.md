# Feed discovery

Run from the repository root with a local JSON file containing a list of
configured feeds, each with name, category and HTTPS URL.

    python -m app.editorial_discovery_cli --feeds /path/to/feeds.json

The output contains candidate headlines, article references, source attribution,
publication timestamps and summaries. Duplicate article URLs (ignoring fragments)
are collapsed; the default discovery window is fourteen days. Undated candidates
are retained. A failed source is reported alongside successful results.

The transport pins a validated public DNS address, validates TLS against the
original hostname, refuses redirects and limits response bytes. It does not
fetch article URLs. Feed XML is UTF-8 and entity declarations are refused.
Socket timeouts are not a total wall-clock deadline; a future scheduled worker
must impose a whole-run deadline. There is no default live feed list yet.
No source content is regarded as verified, and no AI receives it at this stage.
The CLI writes no production data. Scheduling, persistent candidate selection,
article retrieval, independent verification and the browser interface remain
future integration work.

Test: PYTHONPATH=. pytest -q tests/test_editorial_discovery.py
