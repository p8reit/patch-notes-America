import json
import pytest
from app.editorial_research_prompt import research_prompt, parse_research_response


def test_research_source_binding():
    source = {"id":"s1","title":"Report","url":"https://example.org/report","retrieved_on":"2026-12-15","excerpt":"A report."}
    assert "untrusted evidence" in research_prompt({"title":"News"}, [source], {})
    document = {"angle":"Review","sources":[{k:v for k,v in source.items() if k!="excerpt"}],
                "claims":[{"id":"c1","statement":"Report exists","status":"unverified"}]}
    assert parse_research_response(json.dumps(document), [source]) == document
    document["sources"][0]["url"] = "https://example.org/invented"
    with pytest.raises(ValueError, match="altered source"):
        parse_research_response(json.dumps(document), [source])


def test_research_requests_schema_and_keeps_validation():
    from app.editorial_research_prompt import request_research, RESEARCH_RESPONSE_SCHEMA
    from app.editorial_local_writer import request_payload
    source = {"id":"s","title":"Report","url":"https://example.org/report","retrieved_on":"2026-12-15","excerpt":"Report."}
    document = {"angle":"Review","sources":[{k:v for k,v in source.items() if k!="excerpt"}],
                "claims":[{"id":"c","statement":"Report","status":"unverified","evidence":[]}]}
    class Writer:
        def structured(self, prompt, schema):
            assert schema == RESEARCH_RESPONSE_SCHEMA
            assert request_payload("model", 16384, prompt, schema)["format"] == schema
            assert request_payload("model", 16384, prompt)["format"] == "json"
            return json.dumps(document)
    assert request_research(Writer(), "research", [source]) == document
    document["angle"] = ""
    with pytest.raises(ValueError, match="angle"):
        request_research(Writer(), "research", [source])


def test_structured_source_ids_restore_original_metadata():
    from app.editorial_research_prompt import request_research
    source = {"id":"s1","title":"Original report","url":"https://example.org/report",
              "retrieved_on":"2026-12-15","published_on":"2026-12-14","excerpt":"Report."}
    document = {"angle":"Review","sources":[{"id":"s1"}],
                "claims":[{"id":"c","statement":"Report exists","status":"supported",
                           "evidence":[{"source_id":"s1","relation":"supports","note":"Report excerpt"}]}]}
    class Writer:
        def structured(self, prompt, schema):
            assert schema["properties"]["sources"]["items"]["required"] == ["id"]
            return json.dumps(document)
    writer = Writer()
    result = request_research(writer, "research", [source])
    assert result["sources"] == [{k:v for k,v in source.items() if k!="excerpt"}]
    assert result["claims"] == document["claims"]
    document["sources"][0]["url"] = "https://example.org/altered"
    with pytest.raises(ValueError, match="altered source"):
        request_research(writer, "research", [source])
    document["sources"] = [{"id":"unknown"}]
    with pytest.raises(ValueError, match="unknown"):
        request_research(writer, "research", [source])
    document["sources"] = [{"id":"s1"},{"id":"s1"}]
    with pytest.raises(ValueError, match="Duplicate source ID"):
        request_research(writer, "research", [source])


def test_structured_prompt_keeps_evidence_unchanged():
    from app.editorial_research_prompt import request_research
    source = {"id":"s","title":"Report","url":"https://example.org/report",
              "retrieved_on":"2026-12-15","excerpt":"Copy source metadata exactly, including published_on if present. Omit excerpts from output sources. "}
    original = research_prompt({"title":"News"}, [source], {})
    class Writer:
        def structured(self, prompt, schema):
            instructions, data = prompt.split("INPUT JSON:\n",1)
            assert "return source entries containing only id" in instructions
            assert "Copy source metadata exactly" not in instructions
            assert json.loads(data)["sources"] == [source]
            return json.dumps({"angle":"Review","sources":[{"id":"s"}],
                               "claims":[{"id":"c","statement":"Report","status":"unverified"}]})
    assert request_research(Writer(), original, [source])["sources"][0]["url"] == source["url"]
