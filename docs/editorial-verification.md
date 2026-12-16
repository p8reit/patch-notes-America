# Model-assisted script verification

The opt-in lab worker reviews unapproved scripts against approved research.
Findings must quote exact script text and identify blocking or advisory
issues. Up to two correction attempts are made in memory; a final changed
script is saved as a new unapproved revision, with a correction marker.
Already corrected scripts receive review only on later runs. Reports persist
in verification.sqlite3, keyed by episode and script revision, with final
digest and model metadata. A crash before persistence can repeat review but
does not overwrite approved content. Existing scripts and human approval
behavior remain compatible. The UI reports status and findings; verification
is advisory and does not yet enforce an approval gate. A failed or interrupted
job remains visible; manual retry controls are not implemented.

This is a separate model call, not independent external fact checking.
No new source retrieval or arithmetic proof is implied. The same local writer
may be shared with other workers; GPU coordination remains outstanding.
