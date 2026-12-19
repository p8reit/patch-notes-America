# Read-only editorial audio QA

Integrated mode automatically inspects completed linked renders, requiring a
current approved script revision, matching renderer-normalized text and intro,
matching metadata, ordered completed chunks with readable PCM data, and one
decodable MP3. FFprobe measures duration; FFmpeg decodes the entire MP3 and
reports mean/peak volume and long silence regions. Duration must match metadata
within 0.5 seconds or 0.5%, whichever is larger. Near-silent audio fails;
near-full-scale peaks, low levels, silence and optional clip failures warn.
Peak level is not a clipping measurement. Reports fingerprint checked artifacts
before and after MP3 inspection. QA reports persist in qa.sqlite3; failed or
interrupted checks can be retried. No audio is rewritten or deleted.

These are technical checks, not speech recognition or listening tests.
The initial thresholds are conservative development defaults. Artifact hashes
are revalidated by the [release manager](editorial-release.md) during preparation,
approval and readiness checks.
No production renderer, deployment or legacy storage changes.
