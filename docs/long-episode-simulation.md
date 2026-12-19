# Offline 25-minute audio simulation

Use a standalone Linux or WSL process in the Studio checkout with the application
requirements, FFmpeg (libmp3lame) and FFprobe installed. Allow 500 MiB of free
temporary disk space. No running server, models or credentials are needed.

```bash
PYTHONPATH=. python scripts/simulate_long_episode.py --words 4750
```

Omit the override to use the midpoint of the current host's 25-minute Hotfix
word range. The explicit 4,750-word workload is equivalent to 190 words per
minute including transitions. This is a synthetic load, not an inference speed
or a prediction of natural speech duration.

The command uses an isolated temporary output directory, the production job
queue and worker, synthetic text and mocked Chatterbox health and WAV responses.
It allocates 1,500 seconds across speech chunks after subtracting Studio's
configured transitions. A distinct frequency sweep identifies each chunk.
Studio performs normal validation, normalization, assembly and MP3 mastering.
Progress goes to stderr. Redirect stdout to a JSON file to retain measurements.
Temporary media is removed on normal exit. Do not listen to the test tones.

Success requires the expected text sequence, one cold open, complete chunk
metadata, frame-aligned timeline and pauses, an MP3 within 150 ms of target,
no reported long silence, the expected marker at each decoded midpoint and
an unchanged master digest during inspection. A failed check exits nonzero.
The Linux peak RSS figure covers the Python process only. Elapsed time includes
QA and signal generation. The check cannot establish spoken accuracy, GPU
readiness, pause-cleanup quality or editorial approval.

For a short automated test covering frame budgeting, swapped and duplicated
markers and the real worker, run

```bash
PYTHONPATH=. python -m pytest -q tests/test_editorial_long_episode.py
```

## Optional interrupted run

```bash
PYTHONPATH=. python scripts/simulate_long_episode.py --words 4750 --restart
```

At each quarter of the chunk count, the mock holds the next speech request
while the isolated worker shuts down. Startup must resume the same durable job.
The simulation checks completed raw and normalized WAV digests, the final
manifest count and all decoded markers. This exercises worker shutdown during
inference. It does not reboot the host or interrupt a live service.

## Editorial recovery before rendering

Run the independent pre-render checks with

```bash
PYTHONPATH=. python -m pytest -q tests/test_editorial_recovery_handoff.py
```

These tests interrupt a 25-minute preview after each active stage transition
and reopen its temporary SQLite workspace. Interrupted previews must remain
held without creating production episodes. The writing retry uses a new ID
and preserved evidence. A separate scheduler check interrupts immediately
after a script revision is saved and verifies that restarting does not write
another draft or grant approval.
