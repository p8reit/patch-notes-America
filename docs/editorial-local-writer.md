# Local Ollama editorial writer

The lab optionally accepts --model INSTALLED_MODEL and --ollama-url
http://127.0.0.1:11434/api/chat. No OpenAI fallback, proxy or redirects.
The adapter requests JSON; research generation and research feedback use an explicit
Ollama JSON Schema with capable built-in adapters. Existing validators still
reject invalid claims or altered source metadata. Script generation, correction and verification also use stage-specific JSON Schema constraints.
No automatic retry or fallback is added. The adapter saves new unapproved
editorial revisions directly. A concurrent edit prevents overwriting work.
Research generation requires operator-supplied source excerpts as JSON;
automatic source collection remains pending. Script generation uses approved
research, the repository policy, Wade Mercer and the Hotfix format.
The initial target is 25 minutes; actual length is an estimate, not enforced.
Long outputs may be truncated by smaller models; chapter-based generation,
independent verification, GPU coordination and production integration remain
pending. Requests block their browser tab until the local model responds.
Do not run alongside GPU-intensive production until resource contention is
evaluated. Only use an existing trusted loopback Ollama service; no deployment
or port changes are included.

Test: PYTHONPATH=. pytest -q tests/test_editorial_local_writer.py

Structured research requests return source IDs; the application hydrates source metadata from the exact supplied excerpts before dossier validation. Unknown IDs, duplicate references and explicitly altered metadata remain rejected. Plain callable adapters keep the existing full-metadata validation contract.

Structured research requires non-empty, claim-specific evidence notes. If the model returns a dossier that fails validation, the adapter makes one fresh structured request using the original evidence and corrective instructions. It does not reuse rejected output, fill in notes or weaken dossier validation. A second validation failure remains a failed research job. Transport errors are not retried by this mechanism.

Structured consistency review uses numbered exact passages from transcript, cold open and description. The model returns passage IDs, reasons and severities; the application resolves IDs to exact quotes before the existing finding validation. Invalid structured findings receive one fresh review attempt; unknown IDs or invalid findings still fail closed. Plain callable review retains its exact-quote contract. Stored findings retain the original quote/reason/severity shape.

Structured consistency review treats every reported editorial defect as blocking regardless of model severity. Prompts exclude optional stylistic preferences and require neutral, evidence-grounded narration, one early humorous CTA and a constructive close. Deterministic checks add blocking findings for spoken word counts outside ±15% of the target, cold opens exceeding the estimated limit, repeated cold-open starts or long repeated phrases, and web addresses. The two-correction budget and exact-revision approvals remain unchanged. These are limited quality checks, not proof of fact accuracy. Plain callable adapters retain the previous review contract.
