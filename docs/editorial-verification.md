# Model-assisted script verification

The opt-in lab worker reviews unapproved scripts against approved research.
Findings must quote exact script text and identify blocking or advisory
issues. Up to two correction attempts are made in memory; a final changed
script is saved as a new unapproved revision, with a correction marker.
For structured local reviews, script passages are separated by field and
preserve common initials and titles. Numeric or other factual contradictions
must select a numbered passage from supplied source excerpts or supported
dossier claims. The application constrains the model's passage IDs and attaches
the exact evidence text itself; the model does not transcribe an evidence quote.
Other findings may omit an evidence ID or select a valid ID for context. The
application labels that exact excerpt as context, not proof of a contradiction;
unknown context IDs still fail validation.
An unknown or ungrounded ID is retried once and then fails closed. If a structured
review remains invalid after both attempts, a non-production preview retains
the current draft with a blocking incomplete-verification finding and attention
status, without a rewrite based on invalid findings or script-adoption eligibility.
Ordinary editorial verification failures remain retryable. This provenance check does not establish
that the model's interpretation of a genuine quote is correct. Unsupported
factual claims and required editorial-policy defects block even if the model labels them advisory;
only explicitly optional style suggestions may be advisory. Python checks
spoken length, cold-open length, verbatim repetition and web addresses.
Structured reviews also check for explicit years absent from all supplied
source excerpt text and supported claim statements, when source excerpts are
available. Publication/retrieval metadata and uncertain claims do not establish
date support. This conservative presence check does not establish correct
attribution or chronological relationships, and is not a general date parser.
The review prompt requires distinguishing rounded from precise figures,
equivalent chronological statements, separate proceedings and adjacent context,
including explicit attribution. Corrections must check the cited evidence rather
than blindly implement findings. No factual finding is automatically downgraded.
For structured previews, a deterministic duration check triggers an early model
repair if the initial draft is outside the allowed range. It gives the writer the
actual count, target range and approximate net word adjustment, spends one of the
existing two correction attempts, and retains the initial draft unless the gap
strictly improves. An accepted repair retains a deterministic findings report
for the initial draft and must undergo a full model review. A malformed revision
does not replace an existing preview; service failures still surface as errors.
For underlength previews, the early repair (and any later length-only repair)
requests a single new explanatory passage of at most 350 target words, rather
than another complete script. Python inserts it before the final paragraph,
falling back to the final sentence, and recomputes spoken length. The original
cold open, description, image prompt and research remain unchanged. These
expansion requests have a dedicated 1,024-token output allowance; their
context is unchanged. The assembled script, including the new
passage, is reviewed in full. No generated addition is treated as evidence.
An incomplete Ollama response is distinguished from service failures and reports
available prompt/output token counts without exposing partial text. Truncated
initial writing fails explicitly; a truncated repair retains the current draft;
a truncated review retains the current preview with a blocking incomplete-review
finding rather than retrying an exhausted output. Production failures remain
fail-closed and must be retried explicitly. No partial model output is accepted.
The same bounded correction loop serves previews and editorial revisions:
only blockers are sent for repair, the exact acceptable word range is supplied,
and a correction that moves farther outside that range is rejected before
re-review. A rejected correction consumes an attempt and is logged, while the
last reviewed draft and its digest remain intact.
For structured previews already within the duration range, factual and policy
repairs now request a small array of passage replacements instead of the full
script. Each correction attempt permits up to eight uniquely anchored blocking
passages and 350 total replacement words, with a per-passage word/character cap
and a 2,048-token output budget. The decoder is constrained to eligible passage
IDs and the application validates the entire response before applying exact
offset replacements. It preserves unaffected narration, cold open, description,
image prompt and generation metadata. Ambiguous or unlocatable quotes are not
guessed; the original blockers remain unresolved. An empty edit list never
clears a finding, and unsupported or malformed edits cannot waive a review.
The model is instructed to omit changes based on misidentified passages or
findings contradicted by their own evidence. Any changed draft must undergo a
fresh full-script review, with the same duration and deterministic quality gates.
A malformed or truncated patch preserves the prior reviewed draft. Out-of-range
duration handling, non-structured adapters, and production correction behavior
remain unchanged. Context and non-patch output budgets are unchanged.
A completed one-shot test marked attention can explicitly **Re-review and
correct saved draft**. A new test record binds the original research digest,
script digest and selected reviewer, and revalidates them when running. It
starts with a fresh audit of the exact retained draft rather than regenerating
research or initial narration, then has at most two correction attempts. Its
earlier test record and review passes remain unchanged. A model switch or
mismatched input fingerprint before execution fails the retry. Incomplete or
blocking reviews remain ineligible for script adoption.
Already corrected scripts receive review only on later runs. Reports persist
in verification.sqlite3, keyed by episode and script revision, with final
digest and model metadata. A crash before persistence can repeat review but
does not overwrite approved content. Existing scripts and human approval
behavior remain compatible. The UI reports status and findings; when
verification is enabled, script approval requires a reviewed report for the
exact current revision. Review never grants approval. Failed or interrupted
jobs remain visible and may be retried explicitly.

This is a separate model call, not independent external fact checking.
No new source retrieval or arithmetic proof is implied. The same local writer
may be shared with other workers; see [shared GPU integration](editorial-shared-gpu.md).
The correction logic does not change that integration.

## Long-form integrity preflight

Before model verification or length repair, the Studio verification path
checks saved 25-minute scripts for deterministic spoken-text defects and
explicit repeated or misplaced Hotfix greetings and sign-offs. A structural
block returns attention on the exact revision without calling the model or
automatically rewriting the script. A word-count gap alone still permits
bounded repair. Expansion inserts material before a recognized closing,
rejects new greeting and sign-off cues and rechecks the assembled draft.
The prompt requests one introduction and one closing. Cue checks cannot
prove the presence or quality of a natural introduction or ending. Human
review remains necessary. This code takes effect in Studio only after a
separate candidate deployment. Existing verification records remain intact.
