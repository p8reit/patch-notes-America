"""Bridge synchronous editorial workers to the existing production GPU queue."""
import asyncio
from contextvars import Context
from threading import RLock, get_ident
from urllib.parse import urlsplit

import httpx
from app import gpu, production_queue
from app.editorial_local_writer import MAX_RESPONSE, request_payload, parse_model_response


class SharedGPUWriter:
    """Construct on the production loop; call only from worker threads."""

    def __init__(self, model, url, context=16384):
        parts = urlsplit(url)
        if (parts.scheme not in ("http", "https") or not parts.hostname or
                parts.path != "/api/chat" or parts.username or parts.password or
                parts.query or parts.fragment):
            raise ValueError("Configured production Ollama URL must be an /api/chat endpoint")
        if not model.strip():
            raise ValueError("Configure an installed local model")
        self.model, self.url, self.context = model, url, context
        self.loop = asyncio.get_running_loop()
        self.loop_thread = get_ident()
        self.lock = RLock()
        self.pending = set()
        self.closed = False

    def __call__(self, prompt):
        return self.structured(prompt, None)

    def structured(self, prompt, schema):
        if get_ident() == self.loop_thread:
            raise RuntimeError("Editorial inference must run off the production event loop")
        with self.lock:
            if self.closed:
                raise ValueError("Editorial inference is shutting down")
            # A caller may have inherited another job's context through to_thread.
            # Always reserve a new editorial turn, never reuse its GPU ownership.
            future = Context().run(asyncio.run_coroutine_threadsafe, self.infer(prompt, schema), self.loop)
            self.pending.add(future)
            future.add_done_callback(self._finished)
        # Do not cancel an admitted GPU request from a worker thread.
        return future.result()

    def _finished(self, future):
        with self.lock:
            self.pending.discard(future)

    async def infer(self, prompt, schema=None):
        if not gpu.enabled:
            raise ValueError("Integrated editorial inference requires GPU_MODEL_HANDOFF=true")
        async with production_queue.turn("editorial"):
            async with gpu.lease("planner"):
                return await self.request(prompt) if schema is None else await self.request(prompt, schema)

    async def request(self, prompt, schema=None):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(900, connect=10),
                                         trust_env=False, follow_redirects=False) as client:
                async with client.stream("POST", self.url,
                        json=request_payload(self.model, self.context, prompt, schema),
                        headers={"Accept-Encoding": "identity"}) as response:
                    response.raise_for_status()
                    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                        raise ValueError("Compressed model responses are not accepted")
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > MAX_RESPONSE:
                            raise ValueError("Local model response too large")
            return parse_model_response(raw)
        except (httpx.HTTPError, KeyError, TypeError) as exc:
            raise ValueError("Local Ollama request failed; check service and installed model") from exc

    async def close(self):
        """Reject new requests and drain accepted requests before model shutdown."""
        with self.lock:
            self.closed = True
            pending = tuple(self.pending)
        if pending:
            await asyncio.gather(*(asyncio.wrap_future(future) for future in pending),
                                 return_exceptions=True)
