# Scheduled discovery

The local lab has an opt-in daily Eastern discovery schedule (default 02:00,
disabled). Configure 1–30 public HTTPS feeds in the browser. The worker uses
the existing restricted feed fetcher and imports candidates directly into the
persistent inbox. No AI or GPU is needed. Each local date is attempted once
after the scheduled time, including when the lab starts late. Missed previous
days are not replayed. A DST-invalid start is skipped. Feed failures are
reported in run history; successful sources are retained. The last 30 runs
are displayed. Interrupted runs are marked on restart. Only run one lab per
data directory. Run discovery now queues a separate persistent manual run using the saved feeds, even with the daily schedule disabled. The existing worker processes it on its next tick; duplicate requests while discovery is queued or running are rejected. Manual runs do not consume the daily schedule. Queued runs survive restart; interrupted running work remains recorded. A whole-run deadline remains outstanding.

Feed headlines and summaries are unverified discovery material; full article
collection and automated research synthesis remain separate future work.
No production routes or deployment settings are changed.
