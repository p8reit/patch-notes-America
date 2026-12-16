import json
from app.editorial_reconcile import find_matches


def test_reconcile_matches_exact_request(tmp_path):
    req={"title":"Test","script":"Report.","intro_lines":"Welcome.","hosts_json":json.dumps([{"name":"Wade"}]),"image_prompt":"Art"}
    def write(key,script):
        root=tmp_path/key
        root.mkdir()
        (root/"script.txt").write_text(script)
        (root/"intro-lines.txt").write_text("Welcome.")
        (root/"job.json").write_text(json.dumps({"id":key,"title":"Test","created_at":"2026-12-15T12:00:00+00:00",
            "hosts":[{"name":"Wade"}],"image_prompt":"Art","intro":{"lines":"Welcome.","track":None,"overlap":False},"performance":{"enabled":False}}))
    write("job-1","Report.")
    write("job-2","Different.")
    canonicalize=lambda d:(d["transcript"],d["cold_open"])
    assert find_matches(tmp_path,req,"2026-12-15T11:00:00+00:00",canonicalize)==["job-1"]
    write("job-3","Report.")
    assert find_matches(tmp_path,req,"2026-12-15T11:00:00+00:00",canonicalize)==["job-1","job-3"]
