# Article evidence collection

Opt in to automatic collection in the story inbox. Selected candidates are
fetched one at a time, using public HTTPS with DNS pinning, no redirects,
no credentials, no compression and a 2 MB response cap. HTML or plain UTF-8
text is accepted; the extractor prefers article/main paragraphs and excludes
common navigation and script elements. Excerpts are capped at 12,000
characters. Short or unsupported documents fail rather than inventing
evidence. This is a basic extractor, not a paywall bypass or a full article
reader. The persisted cache records source text, retrieval date and failure
status. Failed/interrupted work can be retried manually. Existing successful
evidence is not automatically refreshed. One lab process per data directory.

The UI displays collected evidence; it does not yet automatically create
episodes or generate dossiers from it. No cross-source corroboration or
factual verification is implied. No production services are changed.
