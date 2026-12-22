# Story grouping and automatic research selection

The opt-in selection worker groups recent candidates using conservative headline-token overlap. Cross-category matches require at least four shared tokens and 75% Jaccard similarity; within-category thresholds remain unchanged. A small explicit mapping normalizes
publication verb variants (publish, release, announce) while retaining the
three-shared-token and 60% Jaccard thresholds. Groups rank by distinct hostnames
and article count, not factual importance. Hostnames are not proof of
independent reporting. The daily Eastern budget defaults to three groups
with at least two hostnames; automation defaults off. Selection and its
daily budget are persisted atomically in the candidate database. Groups
containing a previously selected or dismissed article are skipped.
Selection is research admission only, never human research approval.
The existing evidence worker collects selected group members if enabled.

The inbox shows heuristic groups and scores. No model, GPU or external
search is required. Limits: 3,000 recent records scanned, 1,000 eligible
articles grouped, 14-day lookback, one category per selection pass (not per
day). Headline matching misses paraphrases and may merge related but
different stories. Persistent group-to-episode linkage, semantic ranking,
corroboration and automatic dossier generation remain future work.

The inbox offers Select story for research for a new group with at least two
hostnames. With evidence and research workers enabled and a local writer
configured, the operator can select a group even when recurring selection is
disabled. The selection is atomic, uses current grouping, counts toward the
existing daily budget, and never approves a dossier. Explicit selections may
exceed the automatic daily budget. Evidence and research remain asynchronous.

Related-article suggestions ignore common Q&A wording such as “questions answered” when measuring topic overlap. Check that both sources describe the same event before starting research.
