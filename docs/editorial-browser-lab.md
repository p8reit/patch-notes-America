# Editorial browser lab

Start an isolated local-only workspace from the repository root:

    python -m app.editorial_workspace --data "$HOME/.patchnotes/editorial-lab" --port 8095

Open http://127.0.0.1:8095 in a browser on the same machine. The separate data
directory contains editorial.sqlite3 and candidates.sqlite3; no legacy files
are used. The server binds IPv4 loopback only. Use only on a trusted single-user
machine: OS username attribution is not individual web authentication, and
other local users could access the service. Host and Origin checks, request
tokens, HTML escaping and a restrictive CSP protect normal browser requests;
do not expose the lab through a reverse proxy or public interface.

Import the JSON result of editorial_discovery_cli into Story inbox. Select or
dismiss candidates. A selected candidate can prefill a new episode title;
this is not a durable candidate-to-episode association and repeated creation
can create duplicates. Research and script revisions accept JSON and display
exact reviewed documents, approval digest, status and historical records.
Human confirmation and optimistic version checks are required for approvals.
Release and production actions are deliberately unavailable. Automated model
research and source retrieval are not wired yet.

The existing production studio, rendering routes, deployment and credentials
remain unchanged. Stop the lab with Ctrl-C. Retain the data directory for
future work. Test: PYTHONPATH=. pytest -q tests/test_editorial_workspace.py
