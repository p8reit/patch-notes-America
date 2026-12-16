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
