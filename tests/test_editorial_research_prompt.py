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
