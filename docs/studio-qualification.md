# Studio V2 qualification harness

Production remains on hold. These commands never approve, render, publish,
retry Studio jobs, restart services or replace their containers. A harness
pass leaves every human checkpoint in place. Use the checkout for all tuning,
then stage a candidate only when it is ready for full live qualification.

## Install and run from Git on TowerDoom

Use the existing Ubuntu WSL checkout. Python 3.10+ with SQLite and Git suffice
for deterministic checks. No pip install, Compose rebuild or venv is needed.

```bash
cd ~/repos/patch-notes-v2-clean &&
test "$(git branch --show-current)" = integration/studio-v2 &&
git pull --ff-only origin integration/studio-v2 &&
sudo -v && ./studio-qualify run --sudo-docker
```

Run as your normal account. The optional Docker flag allows cached sudo
credentials for Docker only. The reader first opens local SQLite files with
mode=ro and query_only. For the default directory only, if access fails,
it can use the running candidate's image in a separate networkless container
with a read-only directory mount. It does not execute inside Studio.
The default source is `~/repos/patch-notes-v2-acceptance/data/editorial`.
For a standalone Git checkout, run `./studio-qualify test`. Running
`./studio-qualify run` with no default source and no Docker flag explicitly
reports fixture-only coverage. Use `diagnose` to require a source.

## Daily commands

| Command | What runs |
| --- | --- |
| `./studio-qualify run` | Nine deterministic regression scenarios plus available Studio diagnostics |
| `./studio-qualify test` | Synthetic scenarios only, no Docker, Studio data or model |
| `./studio-qualify diagnose --sudo-docker` | Capture current recyclable-plastic revision and approved research, identify failed batch |
| `./studio-qualify diagnose --episode 49af52e21e694f8abedf53a3ce3c9348 --sudo-docker` | Check the AI chip episode without changing its schedule |
| `./studio-qualify replay-failures --fixture outside-p146` | Run just the missing quotation target regression |
| `./studio-qualify report` | Print the last completed local report |
| `./studio-qualify --help` | List all scenarios and options |

The fixtures cover 8,192 generated tokens, the 16,384-token context limit,
p146 outside its group, repeated p279/p287 text assigned to p278, invalid
evidence, unsupported claims, repetition, spoken artifacts and a clean control.
They exercise the verifier with synthetic model outputs. A negative scenario
passes when Studio correctly detects or recovers from the problem.

## Replay a failed batch with the local model

When ready for CPU load, run the following from the checkout.

```bash
sudo -v && ./studio-qualify run --live --sudo-docker
```

This first runs the regression cases and captures a fresh private snapshot.
An eligible failure with a uniquely mapped passage selects just its batch.
For old length-limit failures without a passage ID, use the batch number
observed in Script Desk. If the passage also appears in the opening/ending
review, inspect the batch map in report.json. No batch is guessed.
To reproduce a batch with the same inputs after changing the code, set
RUN to the private run directory printed by the capture. Replace 2 with
the actual one-based batch number.

```bash
sudo -v && ./studio-qualify replay-failures --live --sudo-docker --case "$RUN/case.json" --batch 2
```

The selected batch uses the checkout's current policy, prompt builder, evidence,
validation and bounded recovery. It may make multiple local calls. Review
failures and counts are saved even when a call fails. This reconstructs a
batch from a revision, not a historical model response. Sampling and CPU
performance may differ from production. There is no full-episode verdict.
The report includes script, research, policy and selected request digests.
When comparing two runs, check the digests and Git commit first.

Live replay requires a local Linux Docker socket, a single running Studio
candidate, the existing patch-notes-america-ollama-1 image and named volume
at /root/.ollama, installed gemma3:12b, and Docker support for volume-subpath.
Allow room for a 16 GiB CPU container and the existing workloads. Replay can
be slow. It never borrows the production GPU or calls the production model
endpoint. It starts a temporary CPU-only Ollama with no external network,
two CPUs, private temporary files and only the models subdirectory mounted
read-only. The request client shares only this isolated network namespace.
No model downloads or image pulls occur. Cleanup targets only the server ID
created by this invocation. Calls are capped at 16 per replay. If a host or
terminal crashes, inspect Docker for leftover isolated containers.

Keep Studio idle for live tests. The snapshot records active verification,
pending feedback, writing due within 15 minutes and automatic render policy.
It does not lock the scheduler. The harness rejects live replay for a busy
snapshot, approved script, automatic rendering, or an ineligible status.
Use a fresh snapshot for current status. Saved cases retain historical flags.
The harness does not grant research, exact-script or release approval.

## Reports and privacy

The terminal and report.txt summarize each run. report.json includes the
batch map, diagnostics and model call counts, durations and available token
metrics. A source capture also saves case.json with the current script and
approved research. These private files stay outside Git under
`~/.local/state/patch-notes-qualification/run-*` with operator-only access.
Keep case.json private. It may contain unpublished text and source excerpts.
Use only your own cases. The runner does not archive audio, credentials,
full databases, raw error strings or model response bodies in reports.
Directories are retained until the operator removes them.

Exit 0 means requested checks completed. Studio findings may still block an
episode. Exit 1 signals fixture regression, 2 an incomplete check or invalid
input, 3 a completed model replay with blocking findings. Inspect the last
report before changing anything. No successful result clears a Studio gate.

## Phase 2 model benchmarking and tuning

Install from Git as above. Check the saved episode first, then use an idle
window on TowerDoom. Leave Studio running and avoid submitting other work.

```bash
sudo -v && ./studio-qualify diagnose --sudo-docker
sudo -v && ./studio-qualify benchmark --live --device gpu --sudo-docker
./studio-qualify report
```

Without both live and device flags the default command simulates answers.
Use CPU for compatibility checks only. Live runs require both existing Ollama
tags, the running candidate, an idle queue on port 8083 and automatic rendering
off. GPU runs also require Docker GPU access and nvidia-smi on the WSL path.
The benchmark reads the ten worker databases and render policy from the
default WSL directory in read-only mode before starting and before each trial.
If the operator cannot open a database, a networkless Docker reader repeats
the full check on a read-only mount. An inaccessible database, missing policy
or invalid schema prevents admission. A file hidden from a container can
still be readable by its WSL owner. Leave database permissions unchanged.
The disposable server reads installed models from a read-only volume without
external networking. GPU 0 is shared. Queue monitoring cannot reserve it.
If paused, leave Studio alone and repeat the same benchmark command with
`--resume /path/printed/at/start` when idle. Refresh sudo first. Completed
trials are reused and an interrupted trial starts over on the same commit.
After a Git update, an explicit resume of a paused run with matching profile,
device mode and workload starts a fresh directory only if no trial had begun.
The previous report stays intact. Start a new run if trials had begun.
A failed Docker command reports the step, exit code and a fixed troubleshooting
hint. Share that line without sending raw Docker errors or private prompts. The private directory
holds report.txt and report.json. Exit 2 indicates a pause or usage error.
Exit 1 indicates incomplete trials. Read quality scores even on exit 0.

| Profile | Trials | Comparison |
| --- | ---: | --- |
| `--profile calibrate` | 8 | Compare two review methods on both models and two seeds |
| `--profile screen` | 2 | One baseline per model |
| `--profile tune` (default) | 16 | Optimize one setting at a time, repeat each finalist |
| `--profile grid` | 56 | All combinations plus both repeats |

Each trial checks 12 supported statements, six contradictions and six
unsupported claims against fictional evidence. Baseline answers go through
Studio's verification parser. Compare Gemma 3 12B and Llama 3.1 8B at 8192, 12288 and 16384 tokens,
temperatures 0.1, 0.2 and 0.4 and batches of 4, 8 and 12 passages.
Ranking favors completion, coverage and total correct passages. Ties favor
fewer misses, then fewer evidence or issue errors, fewer false alarms and
finally faster inference. Rows show input/output token counts. Timing uses Ollama prompt
and generation durations, excluding model loads. Cache effects can influence
timings. Sampled peak memory includes other GPU users and may miss short peaks.
The JSON records model residency separately. Partial GPU offload is possible.

A short-batch suggestion requires measured GPU results, a completed trial for
each model and a perfect finalist on both seeds. It changes no settings.
Revision 4 reached 11,615 prompt plus 4,769 generated tokens before truncating.
The context table uses that historical lower bound, not a new long-input run.
Keep dense reviews split. Validate finalists against real long-form evidence
and a full 25-minute episode before considering any production change.

## Phase 2B verification calibration

The first RTX 3060 tuning run completed all 16 trials. Across eight trials
Gemma flagged 95 of 96 supported passages. Llama flagged 59 and missed 14
of 96 defects. These are repeated observations of 24 fictional passages.
They cannot establish the error rate on a real episode.

Run the comparison in the Git checkout during an idle window.

```bash
sudo -v && ./studio-qualify benchmark --profile calibrate --live --device gpu --sudo-docker
./studio-qualify report
```

This experiment fixes context at 12288, temperature at 0.4 and batch size
at eight. It compares the original findings prompt with a worked-example
prompt and a separate verdict schema. Both see identical passages and
evidence. Seed 41 runs baseline first and seed 73 reverses the order.
The isolated classifier requires exactly one verdict per passage. It checks
the evidence ID for supported and contradictory claims and requires an empty
reference for unsupported claims. Baseline supported claims need no citation.
Consequently, wrong citations can penalize the classifier even when the
baseline would receive credit for silence. The experiment measures the
combined prompt and schema change.

Compare the paired totals for each model over 48 decisions per method.
Check each seed for fewer false alarms without more misses, evidence errors
or invalid batches. An incomplete comparison has no paired total. Calibration
never recommends a configuration or changes Studio's review behavior.
Keep the original verification and human review gates for real episodes.

## Phase 2C specialized grounding checks

Install from Git in WSL. Check the saved plastic episode before starting.
The offline simulation needs neither weights nor a GPU.

```bash
cd ~/repos/patch-notes-v2-clean &&
test "$(git branch --show-current)" = integration/studio-v2 &&
git pull --ff-only origin integration/studio-v2 &&
sudo -v && ./studio-qualify diagnose --sudo-docker &&
./studio-qualify benchmark --profile checkers
```

Review the [MiniCheck Flan-T5 Large](https://huggingface.co/lytang/MiniCheck-Flan-T5-Large)
and [Granite Guardian 3.3 8B](https://huggingface.co/ibm-granite/granite-guardian-3.3-8b)
model cards and license terms for the intended use. Repository licenses
alone do not establish weight permissions. This is a local qualification
experiment. It excludes Bespoke MiniCheck 7B.

Build only the desired images with Docker BuildKit. Builds download public
dependencies and weights, potentially tens of GB including Docker cache.
Granite downloads full weights before quantization at load time. Check free
space first. Only the Dockerfile goes to the builder. The images record
the resolved Hugging Face revision and declared license in /identity.json.
The worker disables remote model code and uses the local snapshot offline.

```bash
sudo docker build --build-arg CHECKER=mini -t studio-checker-mini:phase2c - < scripts/checkers.Dockerfile &&
sudo docker build --build-arg CHECKER=guardian -t studio-checker-guardian:phase2c - < scripts/checkers.Dockerfile
```

Leave Studio running. During an idle window on the RTX 3060 run:

```bash
sudo -v && ./studio-qualify benchmark --profile checkers --live --device gpu --sudo-docker
```

Use profile `mini` or `guardian` for one image. CPU live mode is unsupported.
After a pause, refresh sudo and append `--resume PATH` with the printed
directory to the same command. Completed checker results persist. An
interrupted model restarts. Each result records its own device and model
revision. Compare only runs on the same hardware and software stack.
Use `./studio-qualify report` to display the latest report.

Both checkers receive the same short document and claim pairs, one pair
at a time. [MiniCheck's scoring code](https://github.com/Liyan06/MiniCheck/blob/main/minicheck/inference.py)
uses decoder logits 3 and 209 with support probability above 0.5.
[IBM's non-thinking template](https://github.com/ibm-granite/granite-guardian/blob/main/cookbooks/granite-guardian-3.3/detailed_guide_no_think.ipynb)
asks about grounding risk. A yes score indicates a problem. Granite uses
4-bit NF4 on GPU, which may affect accuracy. Malformed scores stop the run.

The baseline reuses 24 fictional claims. The challenge adds 48 claims across
12 new source documents. For every claim the model reads the matching source
and an unrelated or confusable source separately. Labels, evidence identity
and production content stay out of the worker. Each claim requires both
decisions correct for exact credit. False alarms reject a supported claim
against both sources. Misses accept a defect against either. Wrong-source
acceptance overlaps these counts. Categories break down the challenge and
should not be added to the overall total. This measures binary support given
candidate evidence. It does not test retrieval, distinguish contradictions
from missing support, or directly replicate the Phase 2B three-way task.

For a rough 25-minute review estimate multiply seconds per 100 claims by
the actual number of checkable claims divided by 100, then add load_seconds
from report.json. This assumes two sources per claim and similar lengths.
It excludes retrieval, claim extraction and editorial review. A word count
alone cannot establish claim count or episode runtime. Keep production on
hold pending human review of real evidence, script, audio and release.

## Phase 3 private shadow review

This isolated evaluation is limited to the recyclable plastic episode
`d949ad663357421a8dcff3688577f73d`, saved revision 4. Use the existing
Phase 2C images from TowerDoom. The worker checks their model revisions
against the recorded trial before scoring. Review the model terms before
using private material. This run does not authorize commercial use.

```bash
cd ~/repos/patch-notes-v2-clean &&
test "$(git branch --show-current)" = integration/studio-v2 &&
git pull --ff-only origin integration/studio-v2 &&
sudo -v &&
./studio-qualify shadow --sudo-docker
```

The plan checks the saved verification status, script and approved research
digests. It counts candidates without calling a model. Leave Studio running
and use an idle window for the GPU run.

```bash
sudo -v && ./studio-qualify shadow --live --sudo-docker
```

The live command repeats the plan. It checks that the episode version and
digests still match before each batch and after inference. It shares the
benchmark lock, idle checks and queue monitor. Only selected evidence and
clause text go to the offline worker over stdin. No production directory
is mounted in the model container. No edits, approvals, job retries,
rendering or publishing occur. After a pause, use the directory printed
by this run in place of PATH.

```bash
sudo -v && ./studio-qualify shadow --live --sudo-docker --resume PATH
```

A new commit, changed episode or completed run requires a new evaluation.
The next run reuses completed batches only from a matching checkpoint.
The private shadow directory contains shadow.json with plaintext clauses,
evidence, model results and batch metrics. Completed runs also have
review.html. Keep both private. The separate benchmark report command
does not display shadow results.

### How to interpret results

Studio's passage and clause splitters retain script IDs, parent text,
cold open and description. This includes questions, transitions and opinions.
The harness prioritizes Studio's phrase and number matches, then ranks
shared words by inverse document frequency. It takes at most two distinct
excerpts per clause, including supported research statements. These can
come from the same source. Missing matches require manual review.

MiniCheck scores each candidate separately. A single positive pair counts
as provisional support. Granite checks all clauses with candidates and no
MiniCheck support plus a repeatable 10% sample of positive clauses, rounded
up. Both use the same candidates. Shared retrieval errors can fool both
models. The counters measure disagreement, not accuracy.

Open review.html locally in a browser. Read the parent passage and evidence,
then label the clause before checking the model decisions. Use Needs context
for retrieval gaps and Nonfactual for commentary. Save labels before closing
and restore the exported JSON to continue. The label file is private. The
comparison counts only decisive labels. Check all disagreements, missed
defects, unsupported numbers, attribution and qualifiers against the full
approved dossier. Review unmatched passages and the complete script.
Granite's selected subset is biased toward MiniCheck flags. Avoid comparing
its error rate directly to MiniCheck's overall rate.

Share only the aggregate terminal summary and human comparison counts.
The saved Studio verification status remains authoritative. The shadow
review does not resolve mechanical blockers, validate runtime, clear release
gates or replace the required human approvals.

## Phase 3B script integrity and contextual shadow review

Install from the integration branch in Ubuntu WSL. Keep the Phase 3 baseline
directory, exported labels and saved script intact. Use the existing Phase 2C
images. No rebuild of the Studio service is needed for the shadow experiment.

```bash
cd ~/repos/patch-notes-v2-clean &&
test "$(git branch --show-current)" = integration/studio-v2 &&
git pull --ff-only origin integration/studio-v2 &&
sudo -v &&
./studio-qualify shadow --contextual --sudo-docker
```

This prints the current verification status, structural inventory and retrieval
plan without GPU calls. Sign-off cues count phrases, so a closing followed by
thanks can contribute two cues. The exact duplicate counts are descriptive.
Repeated words count later copies of exact transcript passages. They do not
estimate how much audio to remove.

During an idle window the following explicit diagnostic can evaluate the
unchanged blocked revision privately. It cannot clear any finding or issue a
Studio report.

```bash
sudo -v && ./studio-qualify shadow --contextual --live --sudo-docker
```

For an interruption, append `--resume PATH` with the new printed directory.
Keep the same commit and flags. Never resume a Phase 3 baseline as Phase 3B.

Each clause retains its original ID and wording. The checker query omits
bracketed 24-hex IDs. ID-only fragments and a narrow list of likely greetings,
transitions and sign-offs go to human review without a model verdict.
Questions with possible factual claims remain eligible. The matcher expands
CO2 spellings, discounts frequent terms and ignores very short evidence
fragments. Matching nonnumeric terms from the clause are required. Previous
and parent passages can break retrieval ties for context-dependent clauses,
but never serve as research or silently supply a pronoun's meaning.

The offline review lists model disagreements first, then unmatched and
flagged candidates, supported candidates, possible commentary and repeats.
Repeated occurrences remain individually reviewable. Save labels separately
for each review order. Compare matching clause IDs across runs and check the
actual sources before crediting an apparent improvement. Counts alone cannot
measure accuracy. No match, commentary and citation-only rows need manual
inspection. The real episode and human label files stay out of Git.

## Phase 3C evidence preservation and reconstruction

Keep production on hold. In Ubuntu WSL use the existing Phase 2C checker
installation and local gemma3:12b. Install the commands directly from Git.
Leave Studio running and wait for idle time. No Studio rebuild is needed.

```bash
cd ~/repos/patch-notes-v2-clean &&
test "$(git branch --show-current)" = integration/studio-v2 &&
git pull --ff-only origin integration/studio-v2 &&
sudo -v &&
./studio-qualify diagnose --sudo-docker &&
./studio-qualify shadow --combined --sudo-docker &&
./studio-qualify shadow --combined --live --sudo-docker
```

Check revision 4 first. Record the private directory printed by each run.
Inspect review.html locally and export labels. Each parent retains the
baseline and contextual leads with retrieval method and source ID. Identical
text after whitespace normalization shares a single inference. The first ID
represents that group. Previous model verdicts are discarded. Child rows
check selected independent statements or quoted fragments against the same
evidence. They do not replace the original assertion. Manual and unmatched
parents require reading. The plan, model totals and label metrics count
individual rows including children. Parent counts summarize each original
clause once. Granite checks MiniCheck flags, a deterministic sample of
provisional positives and additional risky positives. Literal matches can
miss paraphrases and cannot establish speaker identity, ranking, units or
context. Review the actual source even when both models agree.

Run the private reconstruction separately during idle time.

```bash
sudo -v &&
./studio-qualify shadow --reconstruct --sudo-docker &&
./studio-qualify shadow --reconstruct --live --sudo-docker
```

The plan prints evidence counts for 15 section objectives. Its integrity and
clause totals still describe revision 4. The writer receives approved research
excerpts and supported statements, the host, section objectives, earlier
points and a short transition from its own draft. Objectives are questions,
never evidence. It uses the host cadence for a 25-minute estimate. Check
shadow.json for sections, factual points and source IDs. These are writer
claims requiring independent review. The combined check retrieves its own
leads. Inspect candidate.txt alongside review.html and the approved dossier.
Read the entire script for repetition, transitions, a single appropriate
closing, unsupported implications and omissions. Compare errors by topic
and source across drafts because passage IDs change. Keep label files
separate. Do not import, approve, render or publish from this workflow.

If interrupted, refresh sudo and repeat the same live command with
`--resume "$HOME/.local/state/patch-notes-qualification/shadow-XXXXXXXX"`
using the actual printed folder. Keep the same Git commit, input revision,
research and models. Completed batches and accepted sections are retained.
For validation failures inspect rejections or rejected_assembly privately.
If the evidence is insufficient, stop for editorial review. Do not add filler
or repeatedly restart a rejected section. Only share aggregate console output.
No measured audio duration or release authorization is produced here.

### Recover a paused opening or history section

The writer reserves about one minute each for the opening, coating section
and closing. Body sections share the remaining time. Length retries show
the measured word count and requested range. Short or long drafts up to
6,000 characters are supplied for revision as untrusted text. The same
limit applies when correcting other validation errors. For a duplicate
fact, the local writer receives the conflicting point and a direction to
remove a previously covered claim or keep a single occurrence within the
current section. Console messages and rejection logs identify positions
without including the point. Rewritten sections undergo all checks again. The limit
remains three attempts per section per invocation. The duration, integrity
and evidence checks still apply to the assembled candidate.

The response schema caps the ledger at ten facts. When formatting fails,
the retry reports the type and character position of each detected
artifact category and any invalid ledger count. It keeps earlier format
rules in the current section without carrying over stale character positions.
The writer sees evidence text keyed by short IDs. The original research
retains source metadata for the independent review.

Before validating new narration, the private writer separates standalone
short citations such as `[e12]` or `[e12, e17]` only when every ID occurs
in the supplied evidence for that section and its returned fact ledger.
It records the original draft in `original_text` and the source IDs with
zero-based character offsets in `citations` on that section in shadow.json.
The cleaned text must pass the same validation as any other section.
The checker retrieves evidence independently. Review attribution manually
because a ledger entry alone cannot establish support for a sentence.
Unknown or unlisted IDs, ambiguous brackets and bare IDs still fail.
Retries omit rejected text containing inline citations to avoid copying them.

Cross-version recovery requires an unfinished reconstruction without a
candidate or checker work. The supported accepted sections depend on the
commit that wrote the checkpoint.

- 4c25810 and ba8f149 require only the cold open.
- d157221 and ee5eb5a require the cold open and opening, in that order.

Use the printed directory from the paused run in Ubuntu WSL.

```bash
cd ~/repos/patch-notes-v2-clean &&
test "$(git branch --show-current)" = integration/studio-v2 &&
git pull --ff-only origin integration/studio-v2 &&
sudo -v &&
./studio-qualify shadow --reconstruct --live --sudo-docker \
  --resume "$HOME/.local/state/patch-notes-qualification/shadow-XXXXXXXX"
```

The command copies the accepted sections and writer identity into a new private
directory. It requires matching episode, revision, version, script and
research digests, checker revisions and writer identity. It revalidates
each saved section before requesting the next one. The original directory
stays intact. Use the new printed path for any later same-version resume.
