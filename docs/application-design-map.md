# Application design map

This document is the shared product, interface, and system map for **Patch Notes: America**. It describes the application as it exists today so that product, design, and engineering work can start from the same model.

## 1. Product at a glance

**Purpose:** turn researched story material into an editable, character-driven, multi-host podcast, synthesize it with persistent host voices, and make downloadable episode and social-clip assets.

**Primary user:** a podcast producer who owns the entire workflow—from cast and source preparation through the final audio export.

**Core object hierarchy:**

```text
Workspace
├── Persistent cast
│   └── Host profile + reference voice + performance settings
├── Saved episodes
│   ├── Research packet / quick notes
│   ├── Conversation settings
│   ├── Editable script
│   └── Show-open settings + optional intro track
└── Rendered episodes
    ├── Durable generation job + speech chunks
    ├── Final MP3
    └── Suggested and rendered social clips
```

## 2. Experience map

The product is a single, vertically scrolling production workspace organized into six numbered regions. A sticky side navigator identifies the current region on screens at least 1200px wide. On smaller screens it sits above the editor; on narrow screens it becomes a non-sticky, single-column list. The usual path is left-to-right below; users can also skip AI drafting and write a script directly.

```mermaid
flowchart LR
    A[Check service readiness] --> B[Load or name episode]
    B --> C[Configure cast and voices]
    C --> D[Add research packet or quick notes]
    D --> E[Draft conversation]
    E --> F[Review and edit script]
    F --> G[Configure show open]
    G --> H[Submit render job]
    H --> I[Monitor durable queue]
    I --> J[Download MP3]
    J --> K[Find clip moments]
    K --> L[Render and download MP4]

    D -. write manually .-> F
    B -. resume saved work .-> F
    B -. import episode JSON .-> F
```

### Key user states

| Stage | User goal | System feedback | Exit condition |
| --- | --- | --- | --- |
| Readiness | Confirm audio generation is available | Service status, diagnostic detail, Chatterbox link | Chatterbox reports synthesis-ready |
| Episode setup | Start new work or resume a saved episode | Saved-episode selector and save status | Episode has a title |
| Cast | Establish speakers and their behavior | Voice badge, upload/preview status, inline controls | At least one valid host exists |
| Research | Assemble facts and framing | Packet save/draft status | Packet or source notes are present |
| Writing | Produce and refine dialogue | Editable script with speaker-tag guidance | Required script is non-empty |
| Show open | Add intro music and spoken intro | File state, overlap toggle, volume value | Optional settings are accepted |
| Rendering | Generate speech without holding the page open | Submit progress, queue state, chunk count, timer/errors, cancellation | Job is complete, failed, or cancelled |
| Distribution | Extract a shareable moment | Suggested windows, clip controls, rendered result | MP4 is downloadable |

## 3. Screen and information architecture

The application has three top-level tabs: **Video Studio** adds persistent scene storyboards, a source-tracked B-roll library, provider-selected generated images, and mixed-media video exports. Audio completes independently by default; the optional legacy automatic clip mode is controlled by `AUTO_SOCIAL_CLIPS`. **Podcast Studio** contains the existing end-to-end episode workflow, while **Image Studio** creates one-off PNG artwork without reading or changing episode state. Image Studio's Creation activity panel reports elapsed time and observed request/response events, including HTTP status, PNG size, and errors. It does not report the provider's internal generation progress.

```text
Production Studio
├── Shared production queue (active job and FIFO waiting positions)
├── Podcast Studio
│   ├── Services status card
│   ├── Numbered workflow navigation
│   ├── 1. Episode setup
│   ├── Episode file (load / save)
│   ├── Episode title
│   ├── Episode description (read-only publishing copy + copy action)
│   ├── Optional JSON import (paste / file, episode selection, import for review)
│   ├── 2. Cast
│   │   └── Repeating host card
│   │       ├── Identity and role
│   │       ├── Reference voice and preview
│   │       ├── Collapsed voice + advanced Chatterbox controls
│   │       └── Character personality
│   ├── 3. Research and draft
│   │   ├── Collapsible research packet
│   │   ├── Quick story / source notes
│   │   └── Duration and tone
│   ├── 4. Script and show open
│   ├── Collapsed optional show-open settings
│   ├── Episode image prompt
│   └── Episode script
│       └── Single-host performance editor and beat previews
│   ├── 5. Render and download
│   ├── Generate action and latest result
│   └── Background render queue
│       ├── Search, status filter, and chronological sort
│       └── Persistent summary, cancel controls, and episode download actions
│   └── 6. Distribution
│       └── Clip Studio (revealed after a completed episode is selected)
└── Image Studio
    ├── Prompt and aspect controls
    └── Generated PNG preview and download
```

### Responsive behavior and visual language

- The workspace uses up to `1380px` on wide screens, with a 195px workflow navigator beside the podcast editor; below 1200px it returns to a centered `980px` layout.
- Layered slate cards, compact headings and consistent controls establish the hierarchy; nested panels group host settings and optional tools. The script has a larger reading surface. Design references and rationale are recorded in [studio design reference](studio-design-reference.md).
- Green is the primary action/success color, blue indicates active/informational state, red indicates destructive/error state, and muted gray supports secondary copy.
- Multi-column host, queue, and clip controls collapse progressively at `900px`, `760px`, and `700px` breakpoints.
- Native inputs, disclosure widgets, file pickers, and audio players keep the interaction model lightweight and accessible.

## 4. Interaction model

### Episode and cast editing

- The browser keeps the active form state and serializes host cards into `hosts_json` before saving or rendering.
- Dynamic workflow feedback is announced politely to assistive technology. Actionable validation and job failures use assertive alerts, identify their related fields, and move keyboard focus to the first invalid control; disabled actions expose their reason in adjacent text.
- The browser compares the active episode, cast, research, show-open, image-prompt, and script fields with the last successfully loaded or saved snapshot. It warns before navigation or replacing that work with another episode or AI draft; it does not autosave episode or research documents.
- Saving an episode persists its editable document and copies its uploaded intro track into that saved episode's directory.
- JSON runtime estimates accept finite numbers or decimal numeric strings within 2–60 minutes. Import normalizes them to the editor's whole-minute numeric target while preserving the original metadata in source notes.
- Episode setup displays an imported description below the title with a copy action for publishing. Importing, loading, or starting an episode refreshes this read-only display from the production metadata already retained in source notes. Missing descriptions clear the display; unavailable clipboard access selects the text for manual copying. The saved-document format is unchanged.
- Episode setup also accepts a single JSON episode, a bare episode array, or a schema-version 1.0 production document with either a singular `episode` object or an `episodes` array. Runtime can use `estimated_runtime_minutes` or the `estimated_runtime_minutes_at_145_wpm` estimate. A collection needs no episode title of its own, and multiple episodes require explicit selection before import. Browser-only validation feeds the existing editor fields. Import reuses a uniquely matching host profile, maps fact checks/sources to research, and retains production metadata and promotional directions in source notes. The cold open fills the existing intro lines and reveals the show-open controls. An identical opening passage is separated from the main script, with the original transcript retained in notes. It starts a new unsaved session using the existing replacement warning and saved-document format; no import API, automatic save, or render is involved. Other episodes stay available in the import list. Manual entry and drafting remain available.
- Host profiles are workspace-level entities. A host can use a legacy Chatterbox voice or a normalized, host-specific reference recording.
- Voice preview is transient: it synthesizes sample text, returns WAV audio, and removes the preview artifact after the response is served.

### Conversation generation

- The producer can draft from quick notes or from a structured, multi-story research packet. Saved packets can be selected and restored into the editor; the browser warns before replacement when the current packet differs from the last saved or loaded state.
- The backend builds a cast-aware prompt containing personalities, target duration, tone, source constraints, and required speaker-tag syntax.
- Generation uses the configured OpenAI provider by default or an optional local Ollama-compatible service.
- Generated dialogue always returns to the editable script field; it is not sent directly to rendering.

### Single-host performance editing

- With exactly one host, the producer can deterministically analyze the editable transcript into performance beats.
- Adjacent paragraphs with the same inferred delivery are grouped to avoid unnecessary synthesis boundaries.
- Each beat retains editable spoken text, a delivery preset, intensity, and resolved exaggeration/CFG values derived from the host baseline.
- Resolution is sequential and continuity-limited so adjacent beats cannot make abrupt control jumps; repeated intent can build gradually and baseline returns taper naturally.
- Beats can be split, merged, previewed, saved with the episode, or disabled without being discarded.
- Enabled settings are resolved before a generation job is accepted and stored on its speech chunks; workers and retries never re-run delivery inference.
- Multi-host episodes continue to use the existing host-level controls and cannot enable performance beats.

### Rendering and recovery

```mermaid
sequenceDiagram
    actor Producer
    participant UI as Browser workspace
    participant API as FastAPI app
    participant Queue as Async job queue
    participant TTS as Chatterbox
    participant FFmpeg
    participant Disk as Mounted storage

    Producer->>UI: Submit episode
    UI->>API: POST /api/generation-jobs
    API->>Disk: Save script, intro, and job.json
    API->>Queue: Enqueue job ID
    API-->>UI: 202 + queued job
    loop Poll while queued/running
        UI->>API: GET /api/generation-jobs/{id}
        API-->>UI: Status and chunk progress
    end
    Queue->>TTS: Synthesize each speaker chunk
    TTS-->>Queue: WAV bytes
    Queue->>Disk: Persist and normalize chunk WAVs
    Queue->>FFmpeg: Assemble speech, intro, and final MP3
    FFmpeg->>Disk: Write episode.mp3 and metadata
    opt AUTO_SOCIAL_CLIPS enabled
    Queue->>FFmpeg: Render opening + two ranked content clips
    FFmpeg->>Disk: Write three vertical MP4s
    end
    API-->>UI: Complete + episode download URL and any legacy clips
    Producer->>API: Download episode
```

Jobs are filesystem-backed rather than browser-backed. On application startup, incomplete manifests are re-enqueued, valid completed chunks are reused, and a producer can leave and later return to the queue.

`app/production_queue.py` provides one FIFO admission queue shared by audio,
video and image features. Durable jobs reserve positions at enqueue time and
keep admission for their entire processing/retry/cleanup lifecycle. Nested
model leases reuse that turn. Only one job runs, independent of `JOB_WORKERS`
and `GPU_MODEL_HANDOFF`; model handoffs still own authenticated memory cleanup
and readiness. Startup merges recoverable audio/video work by `created_at`,
then deterministic identifiers; manifests lacking valid timestamps recover
first. Their existing schemas and cancellation/reuse rules remain intact.
Synchronous images, previews, local planning and legacy render/clip routes also
wait for admission, retaining their response contracts and in-memory lifetime.
They require resubmission after restart. Chatterbox readiness still gates audio
submission. `GET /api/production-queue` and the shared panel expose the active
kind/ID and numbered waiting positions without changing existing job APIs.
Coordination requires one app process/instance per GPU.

Queued or running jobs can be cancelled from the queue. Cancellation is durable:
cancelled jobs are not re-enqueued on startup or processed from stale queue
entries. The app cancels the job's task and active provider request while
retaining completed audio, including an MP3 assembled before automatic artwork
was cancelled. Queue workers remain available for subsequent jobs. Normal app
shutdown keeps interrupted jobs recoverable instead of marking them cancelled.
The local image service runs inference outside the request event loop and stops
disconnected requests before inference or at the next denoising checkpoint;
external providers may continue computation after their connection closes.
GPU handoff control retries busy responses for up to 120 seconds, allowing
cancelled inference to finish before model release and speech restoration.
When no GPU lease is active, health checks recover speech left parked by an
interrupted handoff through the normal speech lease and synthesis smoke test.
Genuine synthesis failures remain unready; busy image cleanup never permits
loading speech alongside the active image model.

### Clip production

The completed episode metadata is enriched with a chunk timeline. After MP3 assembly, the worker automatically renders a vertical opening clip and up to two non-overlapping content clips scored for strong hooks, useful duration, and multiple speakers. The selected image provider—OpenAI Images or the optional local CUDA SDXL Base/Turbo service—combines the producer's optional episode image prompt with the episode context and fixed visual-safety constraints to generate a topic-aware, hyper-realistic editorial image with lifelike fictional people when relevant; the validated raster file is persisted beside the MP4 and becomes its visual background. The same producer direction is reused when creating a custom clip from the active episode. Branding and synchronized captions remain layered above the art, with each spoken passage rendered once so duplicate text cannot overlap. Image-provider failures are recorded separately and fall back to the dark branded background, while clip errors remain isolated from the completed episode. The producer may also accept a suggestion or set exact bounds, title, and aspect ratio. FFmpeg produces a captioned MP4 in vertical (`9:16`), square (`1:1`), or horizontal (`16:9`) format.

## 5. System architecture

```mermaid
flowchart TB
    Browser[Browser\nHTML + CSS + vanilla JavaScript]

    subgraph App[FastAPI application container :8080]
        Routes[UI and JSON/form routes]
        Domain[Episode, cast, script, and clip logic]
        Workers[Persistent async render workers]
        Audio[Audio validation, normalization, and stitching]
    end

    subgraph Speech[Chatterbox container :8000]
        Health[Model health + synthesis smoke test]
        SpeechAPI[POST /v1/audio/speech]
        Model[Chatterbox TTS model]
    end

    AI{Conversation provider}
    OpenAI[OpenAI Responses API]
    Ollama[Optional Ollama service :11434]
    Images{Clip image provider}
    OpenAIImages[OpenAI Images API]
    LocalImages[Optional CUDA SDXL Base/Turbo service :8000]
    FFmpeg[FFmpeg subprocess]

    subgraph Storage[Bind-mounted filesystem]
        Config[config/host_profiles.json]
        Voices[data/voices/{host}/reference.wav]
        Saved[episodes/saved/{id}/]
        Packets[config/research_packets/]
        Output[output/{job}/]
    end

    Browser <--> Routes
    Routes --> Domain
    Routes --> Workers
    Workers --> SpeechAPI
    SpeechAPI --> Model
    Routes --> Health
    Domain --> AI
    AI --> OpenAI
    AI --> Ollama
    Domain --> Images
    Images --> OpenAIImages
    Images --> LocalImages
    Domain --> FFmpeg
    Workers --> FFmpeg
    Domain <--> Storage
    Workers <--> Storage
    Audio <--> Workers
```

### Responsibility boundaries

| Layer | Owns | Does not own |
| --- | --- | --- |
| Browser | Form state, dynamic host/story cards, validation cues, polling, rendering API results | Durable job execution or canonical persistence |
| FastAPI routes | Input validation, orchestration, downloads, provider boundaries | TTS model inference |
| Domain/audio functions | Script cleanup/chunking, speaker mapping, prompts, quality checks, assembly, clip timing | Presentation layout |
| Render workers | Queue consumption, retries, resumability, manifest transitions | User session state |
| Chatterbox service | Model lifecycle, device validation, voice discovery, WAV synthesis | Episode semantics or final assembly |
| Filesystem | Editable documents, references, manifests, intermediates, exports | Querying or relational integrity |

## 6. Data and artifact map

| Location | Artifact | Lifecycle |
| --- | --- | --- |
| `config/host_profiles.json` | Persistent host identities, personalities, and synthesis settings | Replaced when cast is saved |
| `data/voices/<host-id>/reference.wav` | Normalized reference voice per host | Created/replaced/deleted through host voice APIs |
| `episodes/saved/<episode-id>/episode.json` | Complete editable episode document | Created or updated by Save episode |
| `episodes/saved/<episode-id>/intro.*` | Saved intro source file | Optional; copied with episode |
| `config/research_packets/<packet-id>.json` | Structured story packet | Saved independently for reuse |
| `output/<job-id>/job.json` | Durable render manifest and status | Updated atomically throughout rendering |
| `output/<job-id>/chunk-*.wav` | Raw and normalized speech segments | Reused during retry/resume |
| `output/<job-id>/metadata.json` | Episode, speaker, chunk, and timing metadata | Produced/enriched with the episode |
| `output/<job-id>/<slug>.mp3` | Finished episode | Downloadable result |
| `output/<job-id>/clips/*.mp4` | Captioned social exports | Created on demand |

### Editable episode document

```text
Episode
├── version, title
├── hosts[]
│   ├── id, name, role
│   ├── voice / reference voice state
│   ├── tempo + Chatterbox parameters
│   └── personality and speaking behavior
├── research_packet { angle, stories[] }
├── story_notes
├── target_minutes + conversation_tone
├── script
├── performance { version, enabled, host_id, beats[] }
│   └── beat { id, text, preset, intensity, resolved controls }
└── intro_lines + overlap + music volume + optional audio file
```

## 7. API surface map

| Area | Methods and paths | Purpose |
| --- | --- | --- |
| Workspace | `GET /`, `GET /api/health` | Render the workspace and report end-to-end readiness |
| Images | `POST /api/images/generations` | Generate a standalone portrait, square, or landscape PNG without episode state |
| Cast | `GET/POST /api/host-profiles` | Load and replace persistent cast configuration |
| Voices | `GET /api/chatterbox-voices`; `POST/DELETE /api/hosts/{id}/voice`; `GET .../voice/audio`; `POST .../voice/preview` | Discover legacy voices and manage per-host references |
| Episodes | `GET/POST /api/saved-episodes`; `GET /api/saved-episodes/{id}` | List, save, and restore editable episodes |
| Research | `GET/POST /api/research-packets`; `GET /api/research-packets/{id}` | Persist structured source packets |
| Drafting | `POST /api/conversation-draft`; `POST /api/conversation-draft-packet` | Generate an editable multi-host script |
| Performance | `POST /api/performance-analysis`; `POST /api/performance-preview` | Suggest and audition deterministic single-host delivery beats |
| Rendering | `POST/GET /api/generation-jobs`; `GET /api/generation-jobs/{id}`; `POST /api/generation-jobs/{id}/cancel` | Create, list, monitor, and cancel durable jobs |
| Compatibility | `POST /api/generate`; `POST /api/chunk-preview` | Synchronous generation and chunk inspection paths |
| Downloads | `GET /api/episodes/{slug}/download` | Serve the completed MP3 |
| Clips | `GET /api/episodes/{slug}/clip-suggestions`; `POST /api/episodes/{slug}/clips`; `GET .../clips/{clip-id}/download` | Suggest, render, and serve social clips |

The internal Chatterbox boundary exposes `GET /health`, `GET /voices`, and `POST /v1/audio/speech`.

## 8. Operational states and failure design

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running: worker claims job
    running --> complete: all chunks and assembly succeed
    running --> failed: retry budget or assembly fails
    queued --> cancelled: producer cancels
    running --> cancelled: producer cancels
    queued --> queued: application restarts and re-enqueues
    running --> queued: application restarts before completion
    complete --> [*]
    failed --> [*]
    cancelled --> [*]
```

- Episode submission remains disabled until Chatterbox passes model loading and a real synthesis smoke test.
- Each TTS request validates that the response is a WAV/RIFF payload; audio is then checked and normalized before assembly.
- Final MP3 assembly measures the complete program and applies two-pass EBU R128 mastering at -14 LUFS integrated with a -1.5 dB true-peak ceiling.
- Retryable TTS failures use a configurable attempt count and delay. The manifest records progress and errors for the queue UI.
- GPU mode is fail-closed: a requested CUDA device must actually resolve to CUDA. CPU is the portable default.
- Uploaded voice and intro files are size-limited and normalized through FFmpeg before production use.

## 9. Design constraints and extension points

### Current constraints

- The single-page workspace favors a solo producer; there are no accounts, authorization boundaries, or concurrent-edit resolution.
- Persistence is file-based, so IDs and directory structure act as the record index.
- The page JavaScript and markup share one template, making the current experience easy to deploy but increasingly costly to modularize.
- The render queue is process-local with durable manifests; multiple app replicas would need coordinated job claiming.
- Conversation quality depends on user-supplied, verified notes—the interface does not independently verify sources.

### Natural extension points

1. **Workspace navigation:** split Cast, Research, Episodes, Queue, and Distribution into stable views while preserving the object hierarchy above.
2. **Shared production:** add users, roles, revision history, and review/approval states around saved episodes.
3. **Structured storage:** move searchable metadata and job claims to a database/queue while retaining object storage for media.
4. **Editorial confidence:** show citations and source coverage beside generated script passages.
5. **Observability:** expose per-chunk timing, retry history, inference device, and cost/latency summaries in the queue.
6. **Distribution system:** add reusable visual templates, safe-area previews, caption editing, and platform-specific exports.

## 10. Source-of-truth index

| Concern | Implementation source |
| --- | --- |
| Route, domain, persistence, and worker behavior | `app/main.py` |
| Page structure and browser interactions | `app/templates/index.html` |
| Visual tokens, layout, and breakpoints | `app/static/styles.css` |
| Audio validation and stitching | `app/audio_utils.py` |
| TTS service contract and device health | `chatterbox/server.py` |
| Runtime topology and mounted storage | `docker-compose.yml`, `docker-compose.gpu.yml` |
| Expected behavior | `tests/` |

Update this map whenever a change introduces a new primary object, workflow stage, service boundary, persistent artifact, or top-level screen region.

## Video production boundary

`app/video.py` owns a separate versioned project schema and media library under `data/video/`. It snapshots finished audio hashes and the additive `video_timeline` (including mixed intro and music timing), without altering saved episode documents. `/api/video` exposes projects, assets, provider-selected scene images, and proof exports. `app/static/video-studio.js` provides editable scene cards, import provenance, media selection, trim/crop/motion controls, and a video preview. Exports require both B-roll and generated images. GPU image inference remains fail-closed.

Full video exports retain their persistent queue with atomic `job.json` snapshots under `data/video/exports/`, with execution admitted by the shared production FIFO. Active jobs recover on restart; cancelled jobs remain terminal. Content-addressed scene outputs survive retry and exports include caption/credits/chapter sidecars. Video rendering never invokes TTS. Its lifecycle is started/stopped alongside the audio queue, and recovered jobs enter the shared FIFO before dispatch begins.

`app/video_automation.py` adds local-only visual planning, durable image batches, and bounded Pixabay/Pexels search/import. `app/gpu.py` serializes model ownership using token-authenticated `/models/load` and `/models/unload` endpoints on internal services, with no Docker daemon access. Compose shares a read-only control mount and parks images until CUDA loading and smoke testing complete. Locked scenes survive planning and concurrent edits are detected. Video Studio
passes its validated image preset into the GPU lease. Imagegen's authenticated
`POST /models/load` accepts an optional `{ "preset": "draft" | "detail" }` body;
empty-body callers retain the last-selected-preset behavior. Requested presets
load and pass CUDA smoke testing before the image request, avoiding an initial
default-model switch. Offload hooks and model references are released before
replacement/unload; a failed smoke test also releases the model. Both image
presets require full CUDA residency for UNet, VAE and text-encoder parameters
and buffers. CPU offload settings are rejected even at parked startup; Compose
and example configuration disable them. VRAM exhaustion fails without CPU
offload. Host CPU work for model loading, tokenization and PNG encoding remains.

GPU handoff HTTP errors expose a safe service name, permitted operation path,
status and targeted troubleshooting hint. Credentials, request/response bodies
and arbitrary URLs are excluded. An earlier HTTP failure can be reported when
a subsequent restoration error masks it. Ownership, cleanup, authentication,
readiness and recovery semantics remain unchanged.

Each scene chooses `media_type` (`image` or `broll`); legacy scenes infer it from
their selected asset, or default to image. `POST /api/video/projects/{id}/scenes/{scene_id}/stock`
freezes a selected search candidate under `data/video/stock-selections/{stock_id}/selection.json`
and saves its reference on the scene without downloading footage. Revision and
lock checks protect edits, and saves resolve candidate metadata from the trusted
selection record. `POST /api/video/projects/{id}/build` queues one frozen build
that downloads only selected B-roll, generates missing images through the storyboard provider (local uses one model
lease; hosted uses no image lease), and renders after all assets are ready. Asset IDs are checkpointed into
the existing video job manifest so restart recovery reuses completed work.
Completed assets populate the current storyboard only if its revision still
matches the queued plan. Audio synthesis and source MP3s remain independent.

Video Studio edits five collapsible scenes per page, with source/attention
filters and scene-number navigation. Only visible form rows are collected into
the full in-memory project; saves and builds include every scene. A sticky build
bar keeps errors and queue confirmation beside its action, with a readiness
summary and jobs above the editor. Optional GPU resource diagnostics are fetched
independently of job status, and an accepted job remains confirmed if polling
temporarily fails. New scene plans preserve the exact final audio boundary;
validation normalizes legacy millisecond rounding within the existing 2 ms
coverage tolerance, including very short final scenes.

`app/video_auto.py` adds `auto_broll: true` and a `provider` to the existing build
request. Automatic jobs defer missing-source validation until local planning and
selection finish. Unassigned, unlocked scenes are planned in bounded 12-scene
Ollama batches; selected media is preserved. The local model ranks trusted stock
results using metadata, after duration/CDN filtering. It cannot invent a URL or
choose an ID outside the results. Automatic search tries the original and
shortened phrase, then up to three concrete, context-aware local-AI rewrites.
Each phrase retrieves at most two 30-result pages, stopping on a short page.
`POST /api/video/stock/search` accepts optional `page` (1-2) and `per_page`
(3-30), with the original defaults of page 1 and ten results. Expanded searches
have separate cache keys; existing saved search IDs remain usable.
Trusted, sufficiently long clips are deduplicated by URL and ranked in batches
of ten, preferring unseen clips but allowing relevant reused footage when
fresh candidates fail. Related settings and activities can illustrate a topic
without claiming to document a named event. Up to three alternate passages
are searched if necessary to retain a mixed export. No-match scenes become images with recorded warnings; provider
or model errors remain visible failures. The planner GPU lease completes before
the image lease. Planning/selection checkpoints and per-job downloaded-stock
reuse join the existing cancellation/recovery behavior. The Auto-create button
can first create a storyboard from the selected finished episode, then enqueue
this pipeline; manual builds retain their existing preflight validation.

Video export variants freeze independent aspect, encoder, caption preset and range settings while reusing one storyboard. Per-format scene crops and deterministic image seeds round-trip in project schema version 1. Optional NVENC encoding uses a separate GPU lease and explicit video driver capability; software encoding remains the default. Actual overlapped intro speech timings are included in the video transcript rather than extending captions across the music bed.

### Image quality and provider contract

Image Studio and clip artwork use `CLIP_IMAGE_PROVIDER`; Video Studio persists
additive `image_provider` (`openai`/`local`), `image_quality` (`high`/`medium`/`low`)
and `image_preset` (`detail`/`draft`) in version 1 projects and frozen job snapshots.
New projects use environment defaults (hosted High, local Detail). Missing legacy
provider/preset preserves Local/Draft; missing hosted quality uses configuration.
Provider availability is not required to read or edit projects. Existing episode,
research, host and download contracts are unchanged. Hosted quality never becomes
a local denoising parameter; local preset/seed is never sent to OpenAI.

The image service serializes inference and switches between fp16 SDXL Turbo
(Draft: 2 steps, guidance 0, 512 square) and SDXL Base (Detail: 30 steps, guidance
5, 1024 square or 1152×768 landscape), releasing the previous pipeline first.
Detail defaults to CPU offload plus VAE slicing/tiling for 12 GB RTX 3060-class
memory budgets. Each newly loaded profile must pass model-appropriate CUDA
smoke inference; unavailable CUDA or failed smoke inference remains fail-closed.
Scene prompts preserve the project style without injecting illustration language.
Clip prompts default to photography but allow explicit producer styles while
retaining fictional-person and no-text constraints. Hosted cost, local memory,
latency and face-quality limits are documented in README; target-GPU validation
is distinct from mocked tests.

## Editorial workflow foundation (development branch)

The isolated editorial domain and SQLite event store provide episode identities,
revision digests, ordered approval gates and historical events. Research dossier
validation and versioned policy configuration are available independently of
existing production routes. A local operator CLI supports research and script
review; it cannot authorize a release. See [editorial storage](editorial-storage.md),
[research dossiers](editorial-research.md) and [operator workflow](editorial-operator.md).
The existing browser, render queues, storage paths and service contracts are
unchanged. Browser integration and actual production orchestration remain future work.

### Candidate discovery foundation

Configured RSS/Atom discovery produces unverified candidates. An isolated candidate inbox stores discovery metadata and selection/dismissal decisions in a separate SQLite file. Research prompt helpers bind model-returned source metadata to supplied excerpts. These library components are not yet connected to the browser or an automated model workflow. See [discovery](editorial-discovery.md) and [candidate inbox](editorial-candidates.md).

### Local browser editorial lab

An isolated loopback-only standard-library HTTP workspace provides candidate import and decisions, episode creation, research/script editing, revision review and human confirmation using the existing editorial stores. It is a trusted single-user development interface, not a production authentication boundary. Existing studio routes remain unchanged. See [browser lab](editorial-browser-lab.md).

### Local editorial generation

The optional loopback Ollama adapter in the browser lab generates research drafts from supplied excerpts and Hotfix scripts from approved research. Validated model JSON is saved directly as an unapproved editorial revision with optimistic concurrency checks. No production rendering or deployment changes. See [local writer](editorial-local-writer.md).

### Scheduled editorial writing

The local lab has a separate durable writing queue with Eastern-time one-shot schedules, serialized local model execution, stale revision rejection and explicit interrupted-job handling. See [scheduler](editorial-scheduler.md). Existing production queues are unchanged.

The writing queue also stores an opt-in recurring weekday/start-time policy. A reconciliation pass admits approved research without scripts once per editorial version, preserving manual jobs and terminal decisions. This is not yet recurring story creation or cross-service GPU coordination.

### Scheduled discovery

The local lab runs an optional daily feed discovery worker, persisting policy and run history in discovery.sqlite3 and importing candidates directly into the inbox. Discovery requires no AI or GPU. A manual Run discovery now action queues a separate run using saved feeds without consuming the daily schedule. See [scheduled discovery](editorial-discovery-worker.md).

### Article evidence collection

An opt-in worker retrieves selected candidate articles through the existing restricted HTTPS transport, extracts bounded text and persists evidence and failures in evidence.sqlite3. Evidence remains unverified. See [article evidence](editorial-evidence.md).

### Heuristic story selection

Optional daily-budgeted candidate grouping and selection admits related articles for evidence collection, without granting research approval. See [story selection](editorial-story-selection.md).

### Autonomous research drafts

An optional worker connects persisted automatic story selections and collected evidence to idempotent episode creation and the existing local research generator. Dossiers remain unapproved; no production integration. See [research worker](editorial-research-worker.md).

### Model-assisted script consistency review

An optional worker checks unapproved scripts against approved research, makes bounded corrections, persists revision-linked reports and leaves human approval unchanged. See [verification](editorial-verification.md).

### Editorial feedback and approval readiness

Persistent editor-requested revision jobs use the local writer and optimistic version checks. The lab browser holds approval during pending feedback and, when verification is enabled, requires a reviewed report for the exact current script. See [editorial feedback](editorial-feedback.md).

### Shared production GPU integration (opt-in)

The alternate app factory integrates editorial inference into the existing process-local FIFO and planner lease while preserving normal production startup and loopback lab access. See [shared GPU integration](editorial-shared-gpu.md).

### Approved-script production handoff

Opt-in integrated render worker calls the existing durable audio submission function, recording exact editorial revision linkage and refusing ambiguous retries. See [render handoff](editorial-render.md).

### Editorial audio QA

Integrated mode inspects completed linked renders read-only, checks revision and normalized text consistency, chunk integrity and decoded MP3 duration/levels, and stores artifact fingerprints in qa.sqlite3. See [audio QA](editorial-audio-qa.md).

### Unpublished release review

Integrated lab prepares a revision-bound release manifest from completed QA and approved editorial documents; final confirmation and warning acknowledgement revalidate artifact hashes. No publishing or artwork packaging. See [release review](editorial-release.md).

### Stabilization and render reconciliation

New render intents retain the exact submission request and admission time in a separate additive table. Explicit reconciliation can adopt a uniquely matching durable render; ambiguous outcomes remain held. See [acceptance checklist](editorial-acceptance.md).

The editorial story inbox also permits explicit selection of a current multi-host story group while recurring selection is disabled. The existing evidence and research workers must be enabled; manual selection never grants approval.

### Non-production script previews
The editorial lab can queue a script preview against an existing research dossier without requiring research approval. Preview jobs and consistency reports are stored separately in preview.sqlite3, bound to the episode version and research digest. They never create production script revisions, approvals or render requests. A changed episode makes an earlier preview historical; interrupted work requires a new request.

### One-shot test episodes
Generate Test Episode snapshots saved feeds and queues isolated work in test-episode.sqlite3. It uses the existing restricted discovery and article collectors, deterministic story ranking, research schema and shared in-memory preview builder. Optional topic keywords filter discovered headlines/categories, not an external web search. A maximum of three groups and eight articles per group are attempted; at least two distinct accessible hosts are required and at most three 4,000-character excerpts enter research. Research and final preview remain in the test database, never in production revisions or the candidate inbox. No recurring policies are changed. Queued work survives restart; active work is marked interrupted. Up to 200 completed test records provide duplicate hints: normalized identical titles, strong headline overlap, and reused source URLs. This is not semantic or published-episode deduplication. Cross-category grouping uses a stricter four-token/75% Jaccard threshold. Topic filtering considers all group member titles and categories.

A completed one-shot test may be explicitly handed off to editorial review. The operator action validates the preview/research digest and uses the stable test-preview origin to create or reopen exactly one editorial episode. Research is imported unapproved. After exact research approval, an explicit Adopt test script action may import a first unapproved script revision from the same test origin. It requires an unchanged research digest, a reviewed preview without blocking findings, an exact final script digest and current episode version. It never overwrites an existing script or transfers preview verification into the production ledger. Normal production writing, verification and approvals are unchanged.

Discovery run history and one-shot previews display per-feed retrieval outcomes and counts. Preview diagnostics additionally report story grouping, duplicate exclusions and topic matches. Existing database schemas are unchanged; legacy discovery detail records remain readable.

The local editorial browser includes anchored navigation and an overview showing active test stages, completed counts (last 20 jobs) and configured feed count. It uses manual refresh and retains its existing loopback listener; no same-port exposure is introduced.

Structured local research now binds model-returned source IDs to canonical supplied metadata rather than requiring exact model transcription of URLs and dates. Unknown/duplicate IDs and conflicting metadata fail validation. The stored dossier contract is unchanged.

One-shot preview fallback: when strict headline grouping yields no eligible multi-host match, rank distinct-host pairs using rare shared headline/summary terms and publication proximity. At most three shortlisted groups are attempted as before. A fallback pair must pass a local model check on collected article excerpts with one exact quote from each source. Related context is not independent corroboration; human review remains mandatory. Rejected pairs never enter the dossier. Diagnostics record candidate counts and evidence decisions. No network transport or production approval change.

A failed or interrupted one-shot test with saved valid research can explicitly retry writing. The retry creates a new test record with the original research, title, target and feed snapshot, copies diagnostics with the prior job ID and research digest, and skips discovery and research. The original job stays intact. It uses the existing shared GPU writer and preview review path; no production revision, approval or render is created. Structured reviews resolve numbered script passages to exact quotes, retaining the stored finding contract.

A completed one-shot attention preview can explicitly re-review its exact saved draft in a separate test job. The retry records the original job, research and script digests, and reviewer model, revalidates their identity before inference, and runs the bounded preview review/correction loop without discovery, research or initial drafting. Old jobs remain unchanged. Blocking or incomplete reviews remain ineligible for adoption, and human approvals and the production verification ledger remain separate.

Structured script previews with an out-of-range duration spend one of the existing two correction attempts on a model repair prompted by a deterministic word-count check before model review. Only a duration improvement replaces the initial draft during early repair, and the final draft must still pass verification. Numbered evidence is mandatory for contradictions and optional as context for other findings; unknown IDs are rejected. Invalid reviews and malformed corrections preserve the current preview with blocking findings where applicable. See [verification](editorial-verification.md).

For in-range structured previews the correction loop now requests up to eight eligible passage replacements, with a separate 2,048-token response budget. The application validates unique IDs and exact original offsets, limits replacement lengths, recomputes duration, and retains all unedited content and metadata. Ambiguous anchors, invalid patches, and unchanged drafts cannot clear blockers; changed drafts require a fresh review. Production correction behavior is unchanged.

Underlength preview repairs request a bounded new narration passage rather than a full rewrite. The application inserts it before the existing close and verifies the assembled draft. Incomplete model responses identify the stage and available token counts; an incomplete initial draft is rejected, while a truncated repair or review retains the latest usable preview without bypassing blocking findings or approval requirements. The shared GPU lease and production rendering workflow are unchanged.

## Studio V2 editorial and pause review

The optional integrated factory attaches the editorial workspace to Studio.
Story Desk at `/stories` supports discovery, evidence and research approval.
Script Desk at `/stories/script/{anchor}` uses the same workspace for drafting,
verification, revisions and human script approval. Release remains separate.
The calibrated 25-minute Wade Mercer target is 5,200 spoken words unless
overridden by host policy. Check actual duration on the rendered master.

Both launch modes run a background review of completed episodes. Pause
Reviews at `/pause-reviews` compares the master with derived audio cached
under `DATA_DIR/pause-reviews`. Episode downloads prefer the current cleaned
copy when available. Append `?original=true` to the episode download URL to
retrieve the original master. See [installation checks](v2-integration.md).

## Offline qualification

[studio-qualify](studio-qualification.md) reads approved research and current
drafts through read-only SQLite connections. It shares the verification
batch planner, with no Studio workers or persistence callbacks. Synthetic
regressions use no external services. Optional live replay connects only
to a separate local CPU model in a disposable Docker network namespace.
Private cases and diagnostic reports are outside the repository and Studio
storage. Results cannot approve, render or release episodes.

The optional Phase 2 benchmark uses fictional verification cases and a
disposable Ollama server with read-only model access. Explicit GPU runs
share device 0 and monitor the Studio queue. Private benchmark reports
also serve as resume checkpoints. Recommendations require human review.

Phase 2C runs synthetic document/claim pairs through one disposable
[checker container](studio-qualification.md#phase-2c-specialized-grounding-checks)
at a time. Only the explicit image build downloads weights. Offline workers
receive no Studio mount, inherit no release authority, and return binary
support decisions and timing to the private qualification report.

The [Phase 3 shadow review](studio-qualification.md#phase-3-private-shadow-review)
reads the approved research and saved plastic script through the qualification
snapshot reader. It passes candidate pairs to offline MiniCheck and a selected
subset to Granite. Private shadow.json checkpoints, review.html and exported
human labels stay outside Studio. No Studio approval or verification records
are created or updated.

The 25-minute verification path now runs a deterministic
[integrity preflight](editorial-verification.md#long-form-integrity-preflight)
before expansion or model review. Structural failures use the existing
attention outcome. A separate [contextual shadow review](studio-qualification.md#phase-3b-script-integrity-and-contextual-shadow-review)
can inspect the saved blocked revision privately without changing Studio.

[Phase 3C](studio-qualification.md#phase-3c-evidence-preservation-and-reconstruction)
combines both retrieval methods for revision 4 or for a separate private
25-minute candidate. An isolated writer uses approved research and a section
ledger. Its candidate.txt, checkpoints and evidence review stay in the private
qualification directory. There is no path from these artifacts to approval,
rendering or publishing.
