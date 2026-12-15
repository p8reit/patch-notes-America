# Editorial feedback and approval readiness

The loopback lab accepts natural-language revision requests for existing
research and script documents. Feedback persists in feedback.sqlite3 and
is processed by the local model. Requests bind to episode versions;
stale jobs fail without overwriting edits. Research revisions require
retained source excerpts. Script revisions preserve metadata and receive
a new revision when changed. Existing approval invalidation rules apply.
A pending request blocks browser approval; queued requests can be cancelled.
Failed/interrupted requests are visible and may be resubmitted by the editor.

With verification enabled, the browser requires a reviewed report matching
the current script digest and revision before script approval. Failed or
interrupted reviews can be retried; blocking findings require a revision.
The CLI/store still support manual approval for compatibility; this is a
browser-level gate, not a universal database invariant. Verification remains
a model consistency review. Research and writing requests share a blocking
local model lock to avoid ordinary busy failures; no production GPU lease
integration is implied. A concurrent worker may change a revision while
feedback is pending, causing a stale job rather than data loss.
