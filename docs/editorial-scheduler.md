# Editorial writing scheduler

The local lab keeps scheduled script jobs in a new writing.sqlite3 file.
With a local model configured, approve research and use the script scheduling
form. Empty start time means now; explicit dates use America/New_York.
Ambiguous or nonexistent daylight-saving transition times are rejected.
Jobs run serially while the lab process remains running, even if the browser
is closed. Queued jobs persist across restarts; interrupted jobs are flagged
for inspection rather than automatically repeated. A queued job can be
rescheduled or cancelled. A stale episode version prevents generation from
overwriting newer editorial work. The resulting script still needs approval.

Run only one lab process per data directory. No shared GPU arbitration,
recurring programs, automatic approval triggers or production release actions
are implemented in this milestone. No production storage or render contracts
are modified. Test with PYTHONPATH=. pytest -q tests/test_editorial*.py.
