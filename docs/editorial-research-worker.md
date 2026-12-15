# Autonomous research drafts

An opt-in worker consumes persisted automatic story selections after their
evidence collection reaches terminal states. At least two distinct hostnames
must have successful excerpts; at most four hostnames enter the model prompt.
This is not proof of independent corroboration. Groups with insufficient
evidence remain pending. A stable origin-to-episode mapping in the editorial
database is created atomically and preserves existing episodes and revisions.
The existing research generator validates source bindings and stores excerpts
with an unapproved dossier. Research jobs persist in research.sqlite3; failed
and interrupted jobs may be manually retried without creating another episode.
Existing research is never overwritten automatically. No cloud fallback.

The worker runs only with a configured local model. The lab remains separate
from production GPU handoff; concurrent research and writing can encounter
the existing nonblocking model lock and need a retry. Do not enable live
inference while GPU contention remains unresolved. No production changes.
