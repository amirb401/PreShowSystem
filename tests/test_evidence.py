from app.evidence import EvidenceStore, social_candidates
from tests.helpers import ev

def test_ids_per_prefix():
    s = EvidenceStore(); out = s.add([ev("google","https://a.com"), ev("accounts","https://b.com"), ev("google","https://c.com")])
    assert [e.id for e in out] == ["G1", "A1", "G2"]
def test_dedupe_by_url():
    s = EvidenceStore(); s.add([ev("google","https://www.instagram.com/x/?hl=en", via="name")])
    s.add([ev("accounts","https://instagram.com/x", via="username")])
    assert len(s.all()) == 1 and s.all()[0].via == "username"
def test_empty_url_not_deduped():
    s = EvidenceStore(); s.add([ev("screenshot",""), ev("screenshot","")])
    assert [e.id for e in s.all()] == ["S1", "S2"]
def test_get():
    s = EvidenceStore(); s.add([ev("google","https://a.com")])
    assert s.get("G1").url == "https://a.com" and s.get("g1").url == "https://a.com" and s.get("G9") is None
def test_name_only_social_not_scraped():
    s = EvidenceStore(); s.add([ev("google","https://instagram.com/stranger", via="name")])
    assert social_candidates(s, "instagram", []) == []
def test_strong_social_included_and_capped():
    s = EvidenceStore(); s.add([ev("google",f"https://instagram.com/u{i}", via="phone") for i in range(4)])
    assert social_candidates(s, "instagram", ["me"]) == ["https://www.instagram.com/me/", "https://instagram.com/u0"]
def test_provided_not_duplicated_by_found():
    s = EvidenceStore(); s.add([ev("accounts","https://www.instagram.com/me", via="username")])
    assert social_candidates(s, "instagram", ["me"]) == ["https://www.instagram.com/me/"]
def test_post_urls_excluded():
    s = EvidenceStore(); s.add([ev("google","https://instagram.com/p/abc", via="email")])
    assert social_candidates(s, "instagram", []) == []
def test_facebook_cap_and_filter():
    s = EvidenceStore(); s.add([ev("google","https://facebook.com/groups/x", via="phone"), ev("google","https://www.facebook.com/dana.levi", via="phone"), ev("google","https://facebook.com/other", via="email")])
    assert social_candidates(s, "facebook", ["ignored"]) == ["https://www.facebook.com/dana.levi"]


def test_duplicate_merges_richer_content():
    s = EvidenceStore(); s.add([ev("google", "https://www.instagram.com/john/", via="username", text="john on Instagram")])
    s.add([ev("instagram", "https://www.instagram.com/john/", via="provided", text="bio: PM at Acme", meta={"private": True})])
    (item,) = s.all()
    assert "bio: PM at Acme" in item.text and "john on Instagram" in item.text and item.meta["private"] is True


def test_linkedin_profile_handle():
    from app.evidence import profile_handle
    assert profile_handle("https://il.linkedin.com/in/dana-levi-123/", "linkedin") == "dana-levi-123"
    assert profile_handle("https://www.linkedin.com/in/DanaL?trk=x", "linkedin") == "danal"
    assert profile_handle("https://www.linkedin.com/company/wix", "linkedin") is None
    assert profile_handle("https://www.linkedin.com/posts/dana_x", "linkedin") is None
    assert profile_handle("https://example.com/in/dana", "linkedin") is None
