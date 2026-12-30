# Local editorial operator workflow

This is an initial runnable interface to the editorial store, not the final
browser workflow. Run on a trusted local account using a dedicated database
outside the repository. It does not modify existing episode files.

    python -m app.editorial_cli --db "$HOME/.patchnotes/editorial.sqlite3" create "Episode title"
    python -m app.editorial_cli --db "$HOME/.patchnotes/editorial.sqlite3" list
    python -m app.editorial_cli --db "$HOME/.patchnotes/editorial.sqlite3" show EPISODE_ID
    python -m app.editorial_cli --db "$HOME/.patchnotes/editorial.sqlite3" revise EPISODE_ID research research.json --version 0

To approve, use the episode version, research revision number and digest
returned by show:

    python -m app.editorial_cli --db "$HOME/.patchnotes/editorial.sqlite3" approve EPISODE_ID research --version 1 --revision 1 --digest DIGEST

The operator must type APPROVE after inspecting the exact document. The OS
username is recorded as a local attribution, not cryptographic identity.
Then revise a script using a JSON object with a transcript string and the
current episode version. The same approval procedure applies to the script.

    python -m app.editorial_cli --db "$HOME/.patchnotes/editorial.sqlite3" history EPISODE_ID

Release approval is deliberately unavailable in this interface until the
approved script is bound to actual produced assets and the release manifest.
Do not treat the CLI as a production or publication authorization boundary.
There is no internet research automation yet.

The browser integration needs a trusted operator identity and mutation
protection; do not expose unauthenticated approval endpoints. No existing
application routes, deployment configuration or credential handling changed.

### Feedback on 25-minute scripts

With the structured local writer, request focused edits to narration, cold open or description. One request can
edit up to eight passages with 350 replacement words total. Edit image direction
separately. Review the entire resulting revision and its fresh checks before
human approval. A truncated response saves no partial revision. A failed
feedback request and an existing verification result can coexist.

During 25-minute expansion, Studio retries proposals containing bracketed source
IDs, Markdown emphasis, web addresses, a repeated opening or repeated runs of
12 words. For proposals of 40 words or more, sharing at least 60% of consecutive
three-word groups with one earlier passage also triggers a retry. This heuristic
can flag repeated technical language and miss paraphrases. Review the full
script. Exhausted retries leave the saved revision intact.

For a 25-minute script with the structured local writer, begin feedback with
“Revise only the cold opening.” Include “Keep it under 80 words.” for a
79-word maximum. Studio sends the opening, supported claim statements and
your instructions. It validates the replacement, then checks the full revision
without automatic rewrites. Other findings remain blocking. Script Desk can
display the HTTP status for new Ollama rejections without the response body.

### Verification length limits

For batched production reviews, a length-limited response is discarded. Studio
splits the affected group in half up to twice. Each smaller group keeps all
evidence and the other lines of its batch as context. Every group must finish
before Studio accepts the report. Script Desk shows when smaller groups are
being checked. For a failed opening-only revision, choose **Retry verification**
on the existing revision. A new feedback request would create another edit.

When a batched production review still cites the wrong passage after the
group retry and the quote matches two or three other targets, Studio reviews
the cited passage and each matching occurrence separately. It checks the
remaining targets together. The other lines remain available as context.
No finding is automatically reassigned. An invalid follow-up blocks approval.

When a quoted sentence exists in the script but has no match in the current
review targets, Studio can recheck up to eight passages per request. Each
target has a required findings array. Studio supplies the passage ID and
checks quotations and evidence again. Missing or repeated result keys and
misattributed quotations invalidate the response. Context lines cannot receive
findings in that request. Retry verification on the saved revision only.
