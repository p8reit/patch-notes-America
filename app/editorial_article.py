"""Bounded public article evidence extraction; never establishes factual truth."""
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import urlsplit
from app.editorial_feed_fetch import fetch_document

MAX_EXCERPT = 12000
BLOCKED = {"script","style","noscript","svg","nav","footer","aside","form","template"}


class ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocked = []
        self.article_depth = 0
        self.paragraph = None
        self.paragraph_article = False
        self.article = []
        self.body = []

    def handle_starttag(self, tag, attrs):
        if tag in BLOCKED:
            self.blocked.append(tag)
        if self.blocked:
            return
        if tag in ("article","main"):
            self.article_depth += 1
        if tag in ("p","h1","h2","h3","blockquote","li"):
            self.finish_paragraph()
            self.paragraph = []
            self.paragraph_article = self.article_depth > 0

    def handle_endtag(self, tag):
        if self.blocked:
            if tag == self.blocked[-1]:
                self.blocked.pop()
            return
        if tag in ("p","h1","h2","h3","blockquote","li"):
            self.finish_paragraph()
        if tag in ("article","main"):
            self.article_depth = max(0,self.article_depth-1)

    def handle_data(self, data):
        if not self.blocked and self.paragraph is not None:
            self.paragraph.append(data)

    def finish_paragraph(self):
        if self.paragraph is not None:
            value = " ".join("".join(self.paragraph).split())
            if value:
                self.body.append(value)
                if self.paragraph_article:
                    self.article.append(value)
            self.paragraph = None

    def extract(self):
        self.finish_paragraph()
        preferred = "\n".join(self.article)
        return preferred if len(preferred) >= 200 else "\n".join(self.body)


def collect_article(candidate, fetch=fetch_document, now=None):
    url = candidate["url"]
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.port not in (None,443) or parts.fragment):
        raise ValueError("Article requires public HTTPS without credentials")
    raw, media_type = fetch(url)
    if len(raw) > 2_000_000:
        raise ValueError("Article exceeds size limit")
    if media_type == "text/plain":
        text = raw.decode("utf-8-sig")
    elif media_type in ("text/html","application/xhtml+xml"):
        parser = ArticleParser()
        parser.feed(raw.decode("utf-8-sig"))
        parser.close()
        text = parser.extract()
    else:
        raise ValueError("Unsupported article content type")
    text = text.strip()
    if len(text) < 200:
        raise ValueError("Insufficient article text; no evidence fabricated from feed summary")
    stamp = now or datetime.now(timezone.utc)
    return {"id":sha256(url.encode()).hexdigest()[:24],
            "title":candidate["title"],"url":url,
            "retrieved_on":stamp.date().isoformat(),
            "excerpt":text[:MAX_EXCERPT]}
