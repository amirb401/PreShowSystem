from app.sensitive import is_sensitive, split_sensitive

def test_sensitive():
    assert is_sensitive("Tinder") and is_sensitive("SomeSite", ["dating"]) and not is_sensitive("GitHub", ["coding"])
    assert is_sensitive("pornhub.com")
def test_split():
    assert split_sensitive([{"site":"GitHub","tags":[]},{"site":"Grindr","tags":[]}]) == ([{"site":"GitHub","tags":[]}], 1)


def test_sensitive_normalized():
    assert is_sensitive("Adult-Friend-Finder") and is_sensitive("plenty of fish") and is_sensitive("parler.com") and not is_sensitive("github")
    assert is_sensitive("babeshows") and is_sensitive("x", "adult") and is_sensitive("tinder.co.il") and not is_sensitive("x", None)
