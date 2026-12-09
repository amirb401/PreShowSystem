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


def test_new_prefixes():
    s = EvidenceStore(); s.add([ev("phone", ""), ev("gravatar", "https://g/1"), ev("wayback", "https://w/1"), ev("google_account", "")])
    assert [e.id for e in s.all()] == ["N1", "V1", "W1", "H1"]


def test_likely_you_or_merge():
    s = EvidenceStore(); s.add([ev("accounts", "https://x.com/a", via="username", meta={"likely_you": True})])
    s.add([ev("accounts", "https://x.com/a", via="username", meta={"likely_you": False})])
    assert s.all()[0].meta["likely_you"] is True
    s.add([ev("accounts", "https://x.com/b", via="username", meta={"likely_you": False})])
    s.add([ev("accounts", "https://x.com/b", via="username", meta={"likely_you": True})])
    assert s.all()[1].meta["likely_you"] is True


def test_has_strong_url():
    s = EvidenceStore()
    s.add([ev("instagram", "https://www.instagram.com/me/", via="provided"),
           ev("photos", "https://www.facebook.com/someone.else", via="photo_match"),
           ev("linkedin", "https://wix.com/team", via="mention"),
           ev("accounts", "https://github.com/other", via="derived"),
           ev("google", "https://instagram.com/stranger", via="name")])
    assert s.has_strong_url("https://instagram.com/me") is True
    for u in ("https://facebook.com/someone.else/", "https://wix.com/team", "https://github.com/other",
              "https://instagram.com/stranger", "https://unknown.com/x", ""):
        assert s.has_strong_url(u) is False


def test_weak_vias_never_upgrade_or_become_candidates():
    s = EvidenceStore()
    s.add([ev("photos", "https://www.facebook.com/someone.else", via="photo_match"),
           ev("linkedin", "https://www.instagram.com/other_person/", via="mention"),
           ev("accounts", "https://www.instagram.com/derived_hit/", via="derived")])
    assert social_candidates(s, "facebook", []) == [] and social_candidates(s, "instagram", []) == []
    s.add([ev("instagram", "https://www.instagram.com/me/", via="provided")])
    s.add([ev("photos", "https://www.instagram.com/me/", via="photo_match")])
    assert s.has_strong_url("https://www.instagram.com/me/")  # a weak hit never downgrades a strong one


def test_strong_merge_drops_via_username():
    s = EvidenceStore()
    s.add([ev("accounts", "https://github.com/dana_levi", via="derived", meta={"via_username": "dana_levi", "likely_you": False})])
    s.add([ev("accounts", "https://github.com/dana_levi", via="derived", meta={"via_username": "dana_levi"})])
    assert s.all()[0].meta["via_username"] == "dana_levi"  # still derived: tag kept
    s.add([ev("accounts", "https://github.com/dana_levi", via="username", meta={"likely_you": False})])
    e = s.all()[0]
    assert e.via == "username" and "via_username" not in e.meta


def test_archive_order_and_cap():
    from app.evidence import ARCHIVE_CAP, archive_candidates
    from app.inputs import ScanInput
    s = EvidenceStore()
    s.add([ev("accounts", "https://gh.com/likely", via="username", meta={"likely_you": True}),
           ev("gravatar", "https://gravatar.com/dl", via="email"),
           ev("accounts", "https://a.com/u1", via="username"), ev("accounts", "https://b.com/u2", via="username")])
    out = archive_candidates(s, ScanInput(name="Dana", usernames=["dl"]),
                             ["https://www.instagram.com/picked/", "https://www.facebook.com/fbme"])
    assert ARCHIVE_CAP == 5
    assert out == ["https://www.instagram.com/picked/", "https://www.facebook.com/fbme", "https://www.instagram.com/dl/",
                   "https://gh.com/likely", "https://gravatar.com/dl"]


def test_archive_dedupes_by_norm_url():
    from app.evidence import archive_candidates
    from app.inputs import ScanInput
    s = EvidenceStore()
    s.add([ev("accounts", "https://instagram.com/dl", via="username", meta={"likely_you": True})])
    assert archive_candidates(s, ScanInput(usernames=["dl"]), ["https://www.instagram.com/dl/"]) == ["https://www.instagram.com/dl/"]


def test_archive_never_third_party():
    from app.evidence import archive_candidates
    from app.inputs import ScanInput
    s = EvidenceStore()
    s.add([ev("photos", "https://x.com/a", via="photo_match"), ev("linkedin", "https://blog.com/m", via="mention"),
           ev("accounts", "https://gh.com/d", via="derived", meta={"likely_you": True}),
           ev("google", "https://www.instagram.com/namesake/", via="name")])
    assert archive_candidates(s, ScanInput(name="Dana"), []) == []


def test_archive_exact_handle_only():
    from app.evidence import archive_candidates
    from app.inputs import ScanInput
    s = EvidenceStore()
    s.add([ev("accounts", "https://www.instagram.com/dl/", via="username", meta={"likely_you": True})])
    out = archive_candidates(s, ScanInput(usernames=["dl"], instagram="dana.real"), ["https://www.instagram.com/picked/"])
    assert [u for u in out if "instagram.com" in u] == ["https://www.instagram.com/dana.real/"] and out[0] == "https://www.instagram.com/dana.real/"


def test_archive_maigret_hits_only_when_likely_you():
    """D5: a Maigret hit triggers archiving only with a strict name match (likely_you), never just by username."""
    from app.evidence import archive_candidates
    from app.inputs import ScanInput
    s = EvidenceStore()
    s.add([ev("accounts", "https://a.com/u1", via="username", meta={"likely_you": False}),
           ev("accounts", "https://b.com/u2", via="username"),
           ev("accounts", "https://gh.com/dl", via="username", meta={"likely_you": True}),
           ev("accounts", "https://gl.com/x", via="derived", meta={"likely_you": True})])
    assert archive_candidates(s, ScanInput(name="Dana"), []) == ["https://gh.com/dl"]
