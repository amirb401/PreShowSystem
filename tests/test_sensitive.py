from app.sensitive import is_sensitive, split_sensitive

def test_sensitive():
    assert is_sensitive("Tinder") and is_sensitive("SomeSite", ["dating"]) and not is_sensitive("GitHub", ["coding"])
    assert is_sensitive("pornhub.com")
def test_split():
    assert split_sensitive([{"site":"GitHub","tags":[]},{"site":"Grindr","tags":[]}]) == ([{"site":"GitHub","tags":[]}], 1)
