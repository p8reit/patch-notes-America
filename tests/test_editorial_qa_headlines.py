from app.editorial_story_candidates import related_pairs


def item(key, host, title, summary, date="2026-12-16T12:00:00+00:00"):
    return {"id":key, "payload":{"title":title,"summary":summary,"category":"science",
             "url":f"https://{host}/{key}", "published_at":date}}


def test_qa_headline_format_is_not_shared_evidence():
    science = item("a", "science.example", "AI in science: 5 existential questions, answered",
                   "Adam had three mechanical arms and a centrifuge to investigate yeast genetics.")
    politics = item("b", "politics.example", "Why does the US give Israel so much aid? Your questions answered",
                    "Listeners ask about foreign aid and congressional opposition.")
    assert related_pairs([science, politics]) == []

    # Keep legitimate Q&A pairs when the subject itself overlaps.
    experiment = item("c", "lab.example", "Yeast genetics questions answered",
                      "Adam performs a laboratory experiment for science.")
    assert related_pairs([science, experiment])
