# Editorial workflow storage

The additive SQLite store in app/editorial_store.py uses a caller-selected
database path. Schema version 1 creates an episode table and append-only event
table. Revisions retain exact JSON payloads; approval events retain the reviewed
revision digest and sequence. Current state is replayed from events. Transactions
serialize writes and reject stale expected versions. Existing episode files,
research packets, job manifests and host data are untouched.

The store is not yet mounted in the web application. Reviewer names are supplied
by a trusted caller; the HTTP layer must establish human identity and protect
mutations before exposing approval endpoints. A release-approved flag is not
a publishing permission until exact assets and approved configuration are bound.

Backup using SQLite's backup API or the sqlite3 .backup command while the
application is running. Restore only while the workflow service is stopped.
No legacy files are migrated. Rollback of this isolated feature leaves existing
production files unchanged; retain the database for future recovery.

Test: PYTHONPATH=. pytest -q tests/test_editorial_workflow.py tests/test_editorial_store.py
