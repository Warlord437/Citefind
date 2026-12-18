from citefind.snippets import highlight_query


def test_stopwords_are_not_highlighted():
    assert highlight_query("the late fee is due", "late fee") == "the **late** **fee** is due"
    assert highlight_query("the late fee is due", "is the late fee") == "the **late** **fee** is due"


def test_query_of_only_stopwords_still_highlights():
    assert highlight_query("what is the plan", "the is") == "what **is** **the** plan"
