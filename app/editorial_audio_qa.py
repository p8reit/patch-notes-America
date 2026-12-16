"""Read-only checks of completed editorial audio artifacts."""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess
import wave


def contained(root, relative):
    if not isinstance(relative,str) or not relative or Path(relative).is_absolute():
        raise ValueError("Invalid artifact path")
    path=(root/relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("Missing or unsafe artifact")
    return path


def digest(path):
    h=sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()


def probe_audio(path):
    result=subprocess.run(["ffprobe","-v","error","-show_entries",
        "format=duration:stream=codec_type,codec_name","-of","json",str(path)],
        capture_output=True,text=True,check=True,timeout=30)
    data=json.loads(result.stdout)
    if not any(s.get("codec_type")=="audio" and s.get("codec_name")=="mp3" for s in data["streams"]):
        raise ValueError("Final artifact is not MP3 audio")
    duration=float(data["format"]["duration"])
    if not math.isfinite(duration) or duration<=0 or duration>14400:
        raise ValueError("Invalid or excessive audio duration")
    result=subprocess.run(["ffmpeg","-nostdin","-hide_banner","-v","info","-xerror",
        "-i",str(path),"-map","0:a:0","-af","silencedetect=noise=-45dB:d=1.5,volumedetect",
        "-f","null","-"],capture_output=True,text=True,check=True,timeout=600)
    log=result.stderr
    def metric(name):
        match=re.search(rf"{name}:\s*(-?(?:\d+(?:\.\d+)?|inf)) dB",log)
        if not match:
            raise ValueError("Missing decoded audio level measurement")
        value=float(match[1])
        return value if math.isfinite(value) else None
    silences=[float(s) for s in re.findall(r"silence_duration:\s*(\d+(?:\.\d+)?)",log)]
    return {"duration":duration,"mean_db":metric("mean_volume"),
            "peak_db":metric("max_volume"),"silences":silences}


def inspect_render(output, link, episode, state, payloads, canonicalize, probe=probe_audio):
    """Bind checks to current approved revision and renderer-normalized text."""
    from app.editorial_workflow import Stage
    revision=state.current(Stage.SCRIPT)
    if not revision or not state.approved(Stage.SCRIPT) or revision.number!=link["revision"] or revision.digest!=link["digest"]:
        raise ValueError("Render no longer matches current approved script")
    job_id=link["job_id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+",job_id or ""):
        raise ValueError("Invalid production identifier")
    root=(Path(output)/job_id).resolve()
    if root.parent!=Path(output).resolve():
        raise ValueError("Unsafe production directory")
    paths={}
    for name in ("job.json","metadata.json","script.txt"):
        paths[name]=contained(root,name)
    job=json.loads(paths["job.json"].read_text(encoding="utf-8"))
    metadata=json.loads(paths["metadata.json"].read_text(encoding="utf-8"))
    if job.get("id")!=job_id or job.get("status")!="complete" or metadata.get("episode")!=job_id:
        raise ValueError("Production manifest is not complete or does not match")
    if job.get("title")!=episode["title"] or metadata.get("title")!=episode["title"]:
        raise ValueError("Production title mismatch")
    script,intro=canonicalize(payloads["script"])
    if paths["script.txt"].read_text(encoding="utf-8")!=script:
        raise ValueError("Persisted transcript differs from approved normalized transcript")
    if job.get("intro",{}).get("lines")!=intro:
        raise ValueError("Persisted cold open differs from approved normalized cold open")
    if intro:
        paths["intro-lines.txt"]=contained(root,"intro-lines.txt")
        if paths["intro-lines.txt"].read_text(encoding="utf-8")!=intro:
            raise ValueError("Cold open file mismatch")
    chunks=job.get("chunks")
    if not isinstance(chunks,list) or not chunks or len(chunks)>10000:
        raise ValueError("Missing or invalid chunk manifest")
    if metadata.get("utterances")!=chunks:
        raise ValueError("Metadata chunk manifest mismatch")
    warnings=[]
    for i,chunk in enumerate(chunks,1):
        if chunk.get("status")!="complete" or chunk.get("number")!=i:
            raise ValueError("Missing or unordered completed chunk")
        for key in ("output","normalized_output"):
            relative=chunk.get(key)
            path=contained(root,relative)
            with wave.open(str(path),"rb") as wav:
                if wav.getnframes()<=0 or wav.getframerate()<=0:
                    raise ValueError("Empty chunk audio")
                # Decode all declared PCM frames, in bounded blocks.
                remaining=wav.getnframes()
                frame_bytes=wav.getnchannels()*wav.getsampwidth()
                while remaining:
                    count=min(remaining,65536)
                    if len(wav.readframes(count))!=count*frame_bytes:
                        raise ValueError("Truncated chunk audio")
                    remaining-=count
            paths[relative]=path
    mp3s=list(root.glob("*.mp3"))
    if len(mp3s)!=1:
        raise ValueError("Expected exactly one final MP3")
    audio=contained(root,mp3s[0].name)
    paths[audio.name]=audio
    before={name:digest(path) for name,path in paths.items()}
    metrics=probe(audio)
    expected=float(metadata["duration"])
    if not math.isfinite(expected) or expected<=0 or abs(metrics["duration"]-expected)>max(0.5,expected*0.005):
        raise ValueError("MP3 duration differs from production metadata")
    if metrics["mean_db"] is None or metrics["mean_db"]<=-60:
        raise ValueError("Final audio is silent or nearly silent")
    if metrics["peak_db"] is None:
        raise ValueError("Missing finite peak level")
    if metrics["peak_db"]>=-0.1:
        warnings.append("Decoded peak near full scale; inspect for clipping")
    if metrics["mean_db"]<-30:
        warnings.append("Low mean audio level")
    if metrics["silences"] or job.get("audio_qa"):
        warnings.append("Long silence regions detected; listen for unintended gaps")
    if job.get("clip_error") or job.get("clip_art_error"):
        warnings.append("Optional clip or artwork generation reported an error")
    after={name:digest(path) for name,path in paths.items()}
    if before!=after:
        raise ValueError("Production artifacts changed during QA")
    return {"job_id":job_id,"revision":revision.number,"script_digest":revision.digest,
            "status":"reviewed","warnings":warnings,"metrics":metrics,
            "chunk_count":len(chunks),"audio":audio.name,"artifacts":after}
