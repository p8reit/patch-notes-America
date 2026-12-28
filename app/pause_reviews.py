"""Independent, read-only consumer of completed Studio episode masters."""
import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from threading import Event, Thread
from typing import BinaryIO, Iterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates

from app.editorial_audio_qa import digest

LOG = logging.getLogger(__name__)
RATE = 44100
FRAME = struct.Struct("<hh")  # Studio masters are stereo.
THRESHOLD = 32768 * 10 ** (-45 / 20)
KEEP_SIDE = 350 * RATE // 1000
FADE = 12 * RATE // 1000
BLOCK = RATE * FRAME.size
VALID_ID = re.compile(r"[a-z0-9][a-z0-9_-]*")


def interior_pauses(stream: BinaryIO) -> Iterator[tuple[int, int]]:
    """Exact frame bounds. Both channels must be quiet for strictly over 2 s."""
    index = 0
    start = None
    while block := stream.read(BLOCK):
        for left, right in FRAME.iter_unpack(block):
            if abs(left) < THRESHOLD and abs(right) < THRESHOLD:
                if start is None:
                    start = index
            elif start is not None:
                if start > 0 and index - start > 2 * RATE:
                    yield start, index
                start = None
            index += 1
    # No following speech means trailing silence. Leave it alone.


def compact_pcm(stream: BinaryIO, pauses: list[tuple[int, int]]) -> int:
    """Compact temporary PCM only, joining the quiet centers with a 12 ms crossfade."""
    size = FRAME.size
    total = stream.seek(0, 2) // size
    removed = 0
    for i, (start, end) in enumerate(pauses):
        left = start + KEEP_SIDE
        right = end - KEEP_SIDE - FADE
        stream.seek((left - FADE) * size)
        head = stream.read(FADE * size)
        stream.seek(right * size)
        tail = stream.read(FADE * size)
        blend = bytearray()
        for n, (a, b) in enumerate(zip(FRAME.iter_unpack(head), FRAME.iter_unpack(tail))):
            w = n / (FADE - 1)
            blend.extend(FRAME.pack(*(round(x + (y - x) * w) for x, y in zip(a, b))))
        stream.seek((left - FADE - removed) * size)
        stream.write(blend)
        removed += right - left + FADE
        # Move retained frames forward once. Stop short of the next join.
        limit = pauses[i + 1][0] + KEEP_SIDE - FADE if i + 1 < len(pauses) else total
        source = right + FADE
        while source < limit:
            stream.seek(source * size)
            block = stream.read(min(BLOCK, (limit - source) * size))
            if not block:
                raise OSError("Incomplete PCM")
            stream.seek((source - removed) * size)
            stream.write(block)
            source += len(block) // size
    stream.truncate((total - removed) * size)
    return removed


def ffmpeg(*args: str | Path) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *args],
                   check=True, timeout=1800, capture_output=True)


def make_review(source: Path, scratch: Path) -> dict:
    """Decode one master, measure, and encode only when there is an edit."""
    raw = scratch / "working.pcm"
    audio = scratch / "review.mp3"
    fmt = ("-f", "s16le", "-ar", str(RATE), "-ac", "2")
    ffmpeg("-i", source, "-map", "0:a:0", *fmt, raw)
    with raw.open("r+b") as stream:
        pauses = list(interior_pauses(stream))
        removed = compact_pcm(stream, pauses)
    if pauses:
        ffmpeg(*fmt, "-i", raw, "-c:a", "libmp3lame", "-b:a", "192k", audio)
        ffmpeg("-i", audio, "-f", "null", "-")
    return {"count": len(pauses), "removed": round(removed / RATE, 3)}


def read_document(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def source_for(directory: Path) -> Path | None:
    """Admit only a complete job or a finalized legacy episode."""
    if not VALID_ID.fullmatch(directory.name) or directory.is_symlink() or not directory.is_dir():
        return None
    manifest = directory / "job.json"
    if manifest.exists() or manifest.is_symlink():
        if read_document(manifest).get("status") != "complete":
            return None
    elif not read_document(directory / "metadata.json").get("duration"):
        return None
    files = list(directory.glob("*.mp3"))
    if len(files) != 1 or files[0].is_symlink() or not files[0].is_file():
        return None
    return files[0]


def identity(source: Path) -> str:
    stat = source.stat()
    return sha256(f"v1:{source.parent.name}:{source.name}:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ino}".encode()).hexdigest()


class PauseReviews:
    def __init__(self, output: Path, data: Path):
        self.output = output
        self.root = data / "pause-reviews"

    def result(self, key: str) -> dict:
        report = read_document(self.root / (key + ".json"))
        audio = self.root / (key + ".mp3")
        if report.get("count") and (audio.is_symlink() or not audio.is_file()):
            return {}
        return report

    def preferred_audio(self, source: Path) -> Path:
        """Select only a finished edit belonging to the current completed master."""
        try:
            if source_for(source.parent) == source:
                key = identity(source)
                count = self.result(key).get("count")
                edit = self.root / (key + ".mp3")
                if type(count) is int and count > 0 and edit.stat().st_size:
                    return edit
        except OSError:
            LOG.warning("Pause edit unavailable for %s", source.parent.name)
        return source

    def process(self, source: Path) -> None:
        key = identity(source)
        if self.result(key):
            return
        self.root.mkdir(exist_ok=True, parents=True)
        original = digest(source)
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            scratch = Path(temp)
            report = make_review(source, scratch)
            if (source_for(source.parent) != source or identity(source) != key
                    or digest(source) != original):
                raise ValueError("Master changed during pause review")
            report["source_sha256"] = original
            if report["count"]:
                (scratch / "review.mp3").replace(self.root / (key + ".mp3"))
            marker = scratch / "done.json"
            marker.write_text(json.dumps(report), encoding="utf-8")
            marker.replace(self.root / (key + ".json"))

    def scan(self, stop: Event) -> None:
        for directory in sorted(self.output.iterdir(), reverse=True):
            if stop.is_set():
                return
            try:
                source = source_for(directory)
                if source:
                    self.process(source)
            except (OSError, ValueError, subprocess.SubprocessError, struct.error):
                LOG.exception("Pause review failed for %s; original retained", directory.name)

    def run(self, stop: Event) -> None:
        while not stop.is_set():
            try:
                self.scan(stop)
            except OSError:
                LOG.exception("Cannot scan completed episodes")
            stop.wait(15)

    @asynccontextmanager
    async def running(self):
        stop = Event()
        worker = Thread(target=self.run, args=(stop,), daemon=True, name="pause-reviews")
        worker.start()
        try:
            yield
        finally:
            stop.set()
            await asyncio.to_thread(worker.join, 5)

    def router(self, templates: Jinja2Templates) -> APIRouter:
        routes = APIRouter()

        @routes.get("/pause-reviews", response_class=HTMLResponse)
        def index(request: Request):
            rows = []
            for directory in sorted(self.output.iterdir(), reverse=True):
                source = source_for(directory)
                if source:
                    title = read_document(directory / "metadata.json").get("title") or directory.name
                    rows.append((directory.name, title, self.result(identity(source))))
            return templates.TemplateResponse(request=request, name="pause-reviews.html",
                                              context={"rows": rows})

        @routes.get("/pause-reviews/{episode}/audio")
        def review_audio(episode: str, download: bool = False):
            if VALID_ID.fullmatch(episode):
                source = source_for(self.output / episode)
                if source:
                    key = identity(source)
                    if self.result(key).get("count"):
                        return FileResponse(self.root / (key + ".mp3"), media_type="audio/mpeg",
                                            filename=f"{episode}-pause-edit.mp3" if download else None)
            raise HTTPException(404, "No pause edit available")

        return routes
