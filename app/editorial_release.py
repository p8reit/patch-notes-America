"""Prepare and approve an exact, unpublished release manifest."""
import json
from pathlib import Path
import re

from app.editorial_audio_qa import contained, digest
from app.editorial_workflow import Stage, fingerprint
from app.editorial_store import Conflict


def validate_artifacts(output, report):
    job=report.get("job_id")
    if not isinstance(job,str) or not re.fullmatch(r"[A-Za-z0-9_-]+",job):
        raise ValueError("Invalid release job")
    root=(Path(output)/job).resolve()
    if root.parent!=Path(output).resolve():
        raise ValueError("Unsafe release directory")
    artifacts=report.get("artifacts")
    if not isinstance(artifacts,dict) or not {"job.json","metadata.json","script.txt",report.get("audio")}.issubset(artifacts):
        raise ValueError("Incomplete QA artifact fingerprints")
    for name,expected in artifacts.items():
        if digest(contained(root,name))!=expected:
            raise ValueError("Release artifact changed: "+name)


class ReleaseManager:
    def __init__(self,workspace,output):
        self.workspace,self.output=workspace,output

    def build(self,episode_id):
        episode,state,payloads=self.workspace.store.get(episode_id)
        revision=state.current(Stage.SCRIPT)
        if not revision or not state.approved(Stage.RESEARCH) or not state.approved(Stage.SCRIPT):
            raise ValueError("Approved research and script required")
        if self.workspace.feedback.pending(episode_id):
            raise ValueError("Editorial feedback outstanding")
        if not self.workspace.verification.ready(episode_id,revision):
            raise ValueError("Current script verification required")
        links=[r for r in self.workspace.render.records(episode_id)
               if r["revision"]==revision.number and r["digest"]==revision.digest and r["status"]=="complete"]
        if len(links)!=1:
            raise ValueError("Exactly one completed current render required")
        link=links[0]
        reports=[r for r in self.workspace.qa.records(episode_id)
                 if r["revision"]==revision.number and r["job_id"]==link["job_id"] and r["status"]=="reviewed"]
        if len(reports)!=1:
            raise ValueError("Successful audio QA required")
        report=json.loads(reports[0]["report"])
        if (report.get("status")!="reviewed" or report.get("job_id")!=link["job_id"]
            or report.get("revision")!=revision.number or report.get("script_digest")!=revision.digest):
            raise ValueError("QA report does not match approved render")
        validate_artifacts(self.output,report)
        script=payloads["script"]
        description=script.get("description")
        if not isinstance(description,str) or not description.strip():
            raise ValueError("Release description required")
        document={"schema":1,"episode_id":episode_id,"title":episode["title"],
                  "description":description,"host":script.get("host","Wade Mercer"),
                  "format":script.get("format","hotfix"),
                  "artwork_prompt":script.get("image_prompt",""),
                  "artwork_status":"not packaged",
                  "research_digest":state.current(Stage.RESEARCH).digest,
                  "script_revision":revision.number,"script_digest":revision.digest,
                  "qa":report,"publication":"manual; not published"}
        return episode,state,document

    def prepare(self,episode_id,version):
        episode,state,document=self.build(episode_id)
        if episode["version"]!=version:
            raise Conflict("Episode changed; reload before preparing release")
        return self.workspace.store.revise(episode_id,Stage.RELEASE,document,version)

    def approve(self,episode_id,version,expected,reviewer,warnings_acknowledged):
        episode,state,document=self.build(episode_id)
        if episode["version"]!=version or state.current(Stage.RELEASE)!=expected:
            raise Conflict("Release revision changed; reload")
        if fingerprint(document)!=expected.digest:
            raise Conflict("Release package changed; prepare a new revision")
        if document["qa"]["warnings"] and not warnings_acknowledged:
            raise ValueError("Explicit acknowledgement of QA warnings required")
        return self.workspace.store.approve(episode_id,Stage.RELEASE,expected,reviewer,version)

    def readiness(self,episode_id):
        """Historical approval alone never authorizes a changed file."""
        try:
            episode,state,document=self.build(episode_id)
            revision=state.current(Stage.RELEASE)
            if not revision or not state.approved(Stage.RELEASE) or fingerprint(document)!=revision.digest:
                return False,"Current release requires human approval"
            return True,"Approved package; not published"
        except (ValueError,OSError,KeyError,TypeError) as exc:
            return False,str(exc)[:500]
