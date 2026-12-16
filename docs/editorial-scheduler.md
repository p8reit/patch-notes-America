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
recurring story creation or production release actions are implemented in this milestone. No production storage or render contracts
are modified. Test with PYTHONPATH=. pytest -q tests/test_editorial*.py.

## Automatic writing policy

Enable automatic scheduling in the browser and choose weekdays, Eastern start
 time and target duration. Defaults are disabled, Mon/Wed/Fri at 04:00, 25
 minutes. Approved research without a script is admitted once per editorial
 version. If today's selected window has already opened, the job is due now;
 otherwise it is due at the next selected start. DST-invalid starts are skipped.
 Existing queued jobs are not rewritten by policy changes. Disable prevents new
 automatic admissions but does not cancel existing jobs. Failed, interrupted
 and cancelled versions are not automatically retried; manually reschedule
 after review. The lab must remain running and have a configured writer.
