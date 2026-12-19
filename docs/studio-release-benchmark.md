# Studio V2 release review and Hotfix benchmark

Run from the checkout being evaluated. Record its commit and compare it to the
running image before interpreting any result. Use a separate test environment
with the application requirements, pytest, Playwright, FFmpeg and FFprobe.
The browser test uses Chromium on PATH or Playwright's installed Chromium.

On Ubuntu or WSL, install the browser and its Linux system libraries from
the active test virtual environment. The package installation can prompt for
sudo. Downloading Chromium alone can leave libraries such as libnspr4.so missing.

```bash
python -m playwright install --with-deps chromium
```

## Offline checks

```bash
export PYTHONPATH=.
python -m pytest -q scripts/accept_editorial_browser.py tests/test_editorial_benchmark.py
python scripts/editorial_benchmark.py
```

Chromium opens a temporary loopback Studio with isolated SQLite records,
a simulated model review and a completed render fixture. It approves the
script, tries to prepare before QA, runs real FFmpeg QA, checks the package
digest, acknowledges a silence warning and approves an unpublished package.
Replacing the test MP3 removes readiness. An edit invalidates approval from
a second tab. These synthetic actions do not constitute human approval.

The second command prints the checkout policy fingerprint, effective speech rate and
inclusive target ranges. Compare these with the running Studio policy.
Stop if they differ. The synthetic count and estimated pace use the midpoint of each host-specific Hotfix range, including overrides to the global rate. Estimated minutes use the measured words including the
cold open once. Only a later authorized render can establish audio duration.

## Live preview protocol

1. Wait for an idle GPU and empty queues. Keep recurring discovery and automatic
   rendering disabled. Record the deployed revision, model, policy, GPU and
   original production object counts. Preserve job IDs and source records.
2. Inspect the completed five-minute test first. Use the saved test database
   or a consistent SQLite backup, including committed WAL contents. Never
   copy only the main database file while a WAL is active.

   ```bash
   PYTHONPATH=. python scripts/editorial_benchmark.py --database "$DB" --short "$SHORT_ID"
   ```

3. Confirm the final text against the source excerpts. Check relevance,
   independent corroboration, attribution, dates, forecasts, a single opening,
   an early humorous invitation, a constructive close and no invented links.
   Resolve every blocker and review advisories. Preserve failed drafts.
4. Only after a clean short preview, use Generate Test Episode once with a
   25-minute target. Record its ID, start and finish, retries, model timeouts
   and GPU observations. Reconnect to that job if the browser times out.
   Do not adopt, approve, render or publish a benchmark preview.

   ```bash
   PYTHONPATH=. python scripts/editorial_benchmark.py --database "$DB" --short "$SHORT_ID" --long "$LONG_ID"
   ```

5. Save the JSON and repeat manual review on the long preview. Different
   research digests mean independent trials. Compare model performance only
   with identical evidence and comparable settings. Confirm no new production
   episodes, approvals or render jobs were created. Record the outcome and
   hold any incomplete or disputed result for review.

Both commands read existing test records only. A nonzero exit holds the
benchmark. Passing confirms structural checks only. Two source hostnames
alone cannot establish factual independence. The offline tests use synthetic
word sequences to exercise duration and review logic without running a model.
