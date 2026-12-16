# Shared production GPU integration (opt-in)

The alternate Uvicorn application factory runs the editorial workers in the
same process and event loop as the existing production queue and GPU manager.
It does not change normal app.main:app startup or Compose, public routes,
credentials, rendering manifests or recovery rules.

For an isolated development deployment, use the existing app environment
with GPU_MODEL_HANDOFF=true, LOCAL_AI_URL pointing to the existing Ollama
/api/chat service and LOCAL_AI_MODEL set to an installed model. Select
`uvicorn app.editorial_integrated:create_app --factory --workers 1 --host 127.0.0.1 --port 8081`.
Do not run this alongside a production app using the same GPU. Do not enable
until the separate AA-Voice workload has been moved and the target GPU has
been validated. No automatic deployment is included.

The existing trusted single-user editorial lab binds only to loopback
(port 8095 by default; EDITORIAL_LAB_PORT overrides). Its data directory is
DATA_DIR/editorial by default (EDITORIAL_DATA_DIR overrides). To reuse lab
data, point to the same directory only after stopping the standalone lab.
No existing data is moved. Normal production HTTP endpoints stay unchanged.
Within a container the lab is reachable only inside that container unless
the operator explicitly configures access; this change does not publish a port.

All editorial model calls reserve a shared FIFO editorial turn, then use
the existing planner lease for model handoff and restoration. Blocking
worker threads await the production loop without blocking it. Each inference
call is separately admitted; a multi-pass editorial job may yield to other
production jobs between calls. Recovery reservations are established before
editorial workers start. Graceful shutdown stops admission and waits for
accepted inference and worker threads; this can take as long as queued
production work and model/network requests. Forced termination and network
timeouts are not proof that a remote provider has stopped inference.

Requires one application process and one lab per database directory.
The standalone lab remains available for offline/manual development, but
its independent model lock must not be used concurrently on the production
GPU. Automatic approved-script rendering is a separate next integration.
