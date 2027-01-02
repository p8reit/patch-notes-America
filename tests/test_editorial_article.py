from datetime import datetime, timezone
import pytest
from app.editorial_article import collect_article

CANDIDATE = {"title":"Report","url":"https://example.org/report"}


def test_extract_article():
    body = "A technical report contains substantive information. " * 10
    html = f"<nav><p>Navigation</p></nav><article><p>{body}</p><script>ignore me</script></article>"
    result = collect_article(CANDIDATE,lambda _: (html.encode(),"text/html"),
                             datetime(2026,12,15,tzinfo=timezone.utc))
    assert result["excerpt"] == body.strip()
    assert result["retrieved_on"] == "2026-12-15"


def test_reject_insufficient_evidence():
    with pytest.raises(ValueError):
        collect_article(CANDIDATE,lambda _: (b"<p>Paywall</p>","text/html"))


def test_reject_non_https():
    with pytest.raises(ValueError):
        collect_article({"title":"Bad","url":"http://localhost/a"},lambda _: pytest.fail("must not fetch"))
