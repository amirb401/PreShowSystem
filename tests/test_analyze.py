import pytest
from app.analyze import clean_line, stream_findings
from app.evidence import EvidenceStore
from app.inputs import ScanInput
from app.prompt import build_user_content, SYSTEM_PROMPT
from tests.helpers import ev

def test_fact_gets_real_url():
    store = EvidenceStore(); store.add([ev("instagram","https://www.instagram.com/p/abc/", via="provided")])
    f = clean_line('{"type":"fact","category":"travel","text":"היית בתאילנד","source":"I1 – פוסט","e":"I1","risk":"high","confidence":"high","fix":"x"}', store)
    assert f["url"] == "https://www.instagram.com/p/abc/" and f["category"] == "travel" and f["source"] == "פוסט"
def test_unknown_evidence_id_gives_no_url():
    assert clean_line('{"type":"fact","text":"t","e":"G9"}', EvidenceStore())["url"] == ""
def test_ai_url_ignored():
    assert clean_line('{"type":"fact","text":"t","e":"","url":"https://evil"}', EvidenceStore())["url"] == ""
def test_malformed_line_ignored(): assert clean_line('{"type":"fact", oops', EvidenceStore()) is None
def test_non_json_ignored(): assert clean_line('Here is your report:', EvidenceStore()) is None
def test_empty_fact_dropped(): assert clean_line('{"type":"fact","text":"  "}', EvidenceStore()) is None
def test_bad_category_becomes_other(): assert clean_line('{"type":"fact","text":"t","category":"zzz"}', EvidenceStore())["category"] == "other"
def test_new_categories(): assert clean_line('{"type":"fact","text":"t","category":"breaches"}', EvidenceStore())["category"] == "breaches"
def test_summary_clamped(): assert clean_line('{"type":"summary","score":42}', EvidenceStore())["score"] == 10
def test_tip(): assert clean_line('{"type":"tip","text":"do x"}', EvidenceStore()) == {"type": "tip", "text": "do x"}

def test_content_truncated():
    store = EvidenceStore(); store.add([ev("instagram", f"https://i/{i}", text="x"*2000) for i in range(100)])
    blocks = build_user_content(store, [], ScanInput())
    assert sum(len(b.get("text","")) for b in blocks) <= 62000

def test_content_has_ids_images_and_inputs():
    store = EvidenceStore(); store.add([ev("google", "https://a.com", via="phone", text="snip")])
    blocks = build_user_content(store, [{"media_type":"image/png","data":"AAA"}], ScanInput(name="Dana", phone="+972501234567"))
    assert blocks[0]["type"] == "text" and "S1" in blocks[0]["text"] and blocks[1]["type"] == "image"
    allt = " ".join(b.get("text","") for b in blocks)
    assert "[G1]" in allt and "https://a.com" in allt and "Dana" in allt and "050-1234567" in allt

def test_prompt_mentions_rules():
    for s in ('"e"', "accounts", "breaches", "I", "רגיש"):
        assert s in SYSTEM_PROMPT

async def test_stream_findings_parses_chunks(monkeypatch, settings):
    store = EvidenceStore(); store.add([ev("google", "https://a.com", via="phone")])
    chunks = ['{"type":"fact","text":"a","e":"G1"}\n{"type":"ti', 'p","text":"b"}\n', '{"type":"summary","score":5,"headline":"h"}']
    async def fake_text(*a, **k):
        for c in chunks: yield c
    monkeypatch.setattr("app.analyze._text_stream", fake_text)
    out = [o async for o in stream_findings(store, [], ScanInput(name="Dana"), settings)]
    assert [o["type"] for o in out] == ["fact", "tip", "summary"] and out[0]["url"] == "https://a.com"


def test_portrait_line():
    o = clean_line('{"type":"portrait","appearance":"שיער כהה ומשקפיים","life":"גר כנראה בתל אביב"}', EvidenceStore())
    assert o == {"type": "portrait", "appearance": "שיער כהה ומשקפיים", "life": "גר כנראה בתל אביב"}
    assert clean_line('{"type":"portrait","appearance":"","life":""}', EvidenceStore()) is None


def test_portrait_prompt_rules():
    for s in ("portrait", "appearance", "צבע עור", "מוצא", "משקל", "- P = "):
        assert s in SYSTEM_PROMPT


def test_photos_labeled_in_content():
    blocks = build_user_content(EvidenceStore(), [], ScanInput(name="Dana"), photos=[{"media_type": "image/jpeg", "data": "AA", "label": "תמונת פרופיל"}])
    assert blocks[0]["type"] == "text" and "[P1]" in blocks[0]["text"] and blocks[1]["type"] == "image"


@pytest.mark.parametrize("key", ["", "k"])
def test_anthropic_client_ignores_auth_token_env(monkeypatch, key):
    from app.analyze import anthropic_client
    from app.config import Settings
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "leaked-token")
    c = anthropic_client(Settings(anthropic_api_key=key))
    assert c.auth_token is None


def test_source_prefix_stripped_any_letter():
    assert clean_line('{"type":"fact","text":"t","source":"[V2] – Gravatar"}', EvidenceStore())["source"] == "Gravatar"
    assert clean_line('{"type":"fact","text":"t","source":"h1: Google"}', EvidenceStore())["source"] == "Google"
    assert clean_line('{"type":"fact","text":"t","source":"N1 - numint"}', EvidenceStore())["source"] == "numint"


def test_new_vias_described_in_hebrew():
    store = EvidenceStore()
    store.add([ev("photos", "https://acme.com/team", via="photo_match"), ev("linkedin", "https://wix.com/team", via="mention"),
               ev("accounts", "https://github.com/x", via="derived")])
    text = "\n".join(b["text"] for b in build_user_content(store, [], ScanInput(name="Dana")) if b["type"] == "text")
    assert "התאמת תמונה באתר אחר" in text and "דף שמזכיר את המשתמש" in text and "שם משתמש שנמצא דרך חשבון אחר" in text


def test_sensitive_count_line_only_when_positive():
    def text(n):
        return " ".join(b["text"] for b in build_user_content(EvidenceStore(), [], ScanInput(name="Dana"), sensitive_count=n) if b["type"] == "text")
    assert "נמצאו 3 חשבונות או דליפות באתרים בקטגוריה רגישה. השמות לא נמסרים לך." in text(3)
    assert "בקטגוריה רגישה" not in text(0)


def test_prompt_has_sensitive_count_rule():
    assert "השמות לא נמסרים לך" in SYSTEM_PROMPT and "יש מקור שעלול לחשוף עליך מידע אישי רגיש" in SYSTEM_PROMPT


async def test_stream_findings_passes_sensitive_count(monkeypatch, settings):
    seen = {}

    async def fake_text(s, content):
        seen["t"] = " ".join(b.get("text", "") for b in content)
        yield '{"type":"summary","score":2,"headline":"h"}'
    monkeypatch.setattr("app.analyze._text_stream", fake_text)
    out = [o async for o in stream_findings(EvidenceStore(), [], ScanInput(name="Dana"), settings, sensitive_count=2)]
    assert out[-1]["type"] == "summary" and "נמצאו 2 חשבונות" in seen["t"]


def test_prompt_renders_likely_you_and_via_username():
    store = EvidenceStore()
    store.add([ev("accounts", "https://github.com/dana_levi", via="derived", title="חשבון ב-GitHub",
                  meta={"likely_you": True, "via_username": "dana_levi"}),
               ev("accounts", "https://gitlab.com/x", via="username", title="חשבון ב-GitLab", meta={"likely_you": False})])
    text = "\n".join(b["text"] for b in build_user_content(store, [], ScanInput(name="Dana")) if b["type"] == "text")
    line = next(l for l in text.splitlines() if "GitHub" in l)
    assert "likely_you" in line and "דרך שם המשתמש dana_levi" in line
    assert "likely_you" not in next(l for l in text.splitlines() if "GitLab" in l)


def test_prompt_a_legend_and_single_sensitive_rule():
    assert "אם ראיה A לא מסומנת likely_you, כתוב 'ייתכן ש...' וסמן confidence low" in SYSTEM_PROMPT
    assert SYSTEM_PROMPT.count("יש מקור שעלול לחשוף עליך מידע אישי רגיש") == 1


H = {"n_posts": 12, "top_days": ["Thursday", "Monday"], "top_hours": ["20:00", "08:00"], "share": 0.83}


def test_habits_line_in_content():
    from app.prompt import _habits_line
    t = build_user_content(EvidenceStore(), [], ScanInput(name="D"), habits=H)[-1]["text"]
    assert "הרגלי פרסום" in t and "12 פוסטים" in t and "20:00" in t
    assert "הרגלי פרסום" not in build_user_content(EvidenceStore(), [], ScanInput(name="D"))[-1]["text"]
    assert _habits_line(None) == ""


async def test_stream_findings_passes_habits(monkeypatch, settings):
    seen = {}
    async def fake(s, content):
        seen["t"] = " ".join(b.get("text", "") for b in content)
        yield '{"type":"summary","score":3,"headline":"h"}\n'
    monkeypatch.setattr("app.analyze._text_stream", fake)
    out = [o async for o in stream_findings(EvidenceStore(), [], ScanInput(name="Dana"), settings, habits=H)]
    assert out[-1]["type"] == "summary" and "הרגלי פרסום" in seen["t"]


def test_source_prefix_keeps_real_text():
    def src(s):
        return clean_line('{"type":"fact","text":"t","source":"%s"}' % s, EvidenceStore())["source"]
    assert src("H2O Magazine") == "H2O Magazine"
    assert src("[I3] – פוסט") == "פוסט"
    assert src("G1 - x") == "x"
    assert src("G1") == ""


def test_relations_only_from_own_profiles():
    store = EvidenceStore()
    store.add([ev("instagram", "https://www.instagram.com/p/a/", via="provided"),   # I1
               ev("facebook", "https://facebook.com/me/posts/1", via="username"),   # F1
               ev("gravatar", "https://gravatar.com/me", via="email"),              # V1
               ev("instagram", "https://www.instagram.com/p/collab/", via="derived")])  # I2: someone else's post
    for e in ("G1", "A1", "E1", "R1", "L1", "W1", "N1", "", "I9", "I2"):
        assert clean_line(f'{{"type":"fact","category":"relations","text":"t","e":"{e}"}}', store) is None
    for e in ("I1", "F1", "V1", "i1"):
        assert clean_line(f'{{"type":"fact","category":"relations","text":"t","e":"{e}"}}', store)["category"] == "relations"


def test_relations_h_evidence_allowed():
    store = EvidenceStore()
    store.add([ev("google_account", "https://maps.google.com/contrib/1", via="email")])  # H1
    assert clean_line('{"type":"fact","category":"relations","text":"t","e":"H1"}', store)["category"] == "relations"


def test_prompt_relations_rules():
    assert "relations" in SYSTEM_PROMPT and "בן/בת זוג" in SYSTEM_PROMPT and "I, F, V או H" in SYSTEM_PROMPT
    assert "G, A, E, B, L, R, N או W" in SYSTEM_PROMPT
    assert "|breaches|relations|sensitive|" in SYSTEM_PROMPT


def test_frontend_relations_cat():
    from pathlib import Path
    html = Path("static/index.html").read_text(encoding="utf-8")
    assert 'relations: ["🫂", "אנשים סביבך"]' in html and 'family: ["👨‍👩‍👧", "משפחה"]' in html


async def test_refusal_gives_error(monkeypatch, settings):
    from app.analyze import AnalysisRefused, REFUSAL_MESSAGE
    assert REFUSAL_MESSAGE == "הניתוח נעצר לפני שהסתיים. הרשימות למטה עדיין נכונות. נסו שוב."

    async def fake_text(*a, **k):
        yield '{"type":"tip","text":"a"}\n'
        raise AnalysisRefused()
    monkeypatch.setattr("app.analyze._text_stream", fake_text)
    out = [o async for o in stream_findings(EvidenceStore(), [], ScanInput(name="Dana"), settings)]
    assert out == [{"type": "tip", "text": "a"}, {"type": "error", "text": REFUSAL_MESSAGE}]


def test_prompt_has_wayback_letter_and_order():
    from app import prompt
    assert "- W = גרסאות ישנות של דפים שלו בארכיון האינטרנט" in prompt.SYSTEM_PROMPT and "wayback" in prompt._ORDER


def test_bracketed_evidence_id_accepted():
    store = EvidenceStore(); store.add([ev("instagram", "https://www.instagram.com/p/a/", via="provided")])
    f = clean_line('{"type":"fact","category":"travel","text":"t","e":"[I1]"}', store)
    assert f["url"] == "https://www.instagram.com/p/a/"
    assert clean_line('{"type":"fact","category":"relations","text":"t","e":"[I1]"}', store)["category"] == "relations"


def test_family_facts_follow_relations_guard():
    store = EvidenceStore()
    store.add([ev("instagram", "https://www.instagram.com/p/a/", via="provided"),        # I1
               ev("google", "https://namesake.example/", via="name"),                    # G1
               ev("instagram", "https://www.instagram.com/p/collab/", via="derived")])   # I2
    for e in ("G1", "I2", "", "I9"):
        assert clean_line(f'{{"type":"fact","category":"family","text":"t","e":"{e}"}}', store) is None
    assert clean_line('{"type":"fact","category":"family","text":"t","e":"I1"}', store)["category"] == "family"


def test_prompt_names_go_to_relations_only():
    assert "כל ממצא שמזכיר אדם מסוים בשמו → בקטגוריה relations בלבד" in SYSTEM_PROMPT


def test_header_has_exact_instagram_handle():
    allt = " ".join(b.get("text", "") for b in build_user_content(EvidenceStore(), [], ScanInput(name="Dana", instagram="dana.real")))
    assert "| אינסטגרם: @dana.real" in allt
    allt = " ".join(b.get("text", "") for b in build_user_content(EvidenceStore(), [], ScanInput(name="Dana")))
    assert "אינסטגרם: @" not in allt


def test_life_names_people_around_and_pets():
    assert "ב-life אל תחזור על שמות שכבר הופיעו בממצאי relations" not in SYSTEM_PROMPT
    assert "ב-life כן הזכר בשמם" in SYSTEM_PROMPT and "ההורים שלך X ו-Y, בן/בת הזוג לשעבר Z, והכלב W" in SYSTEM_PROMPT
    assert "בן/בת זוג לשעבר" in SYSTEM_PROMPT and "הכלב שלך" in SYSTEM_PROMPT and "חיות מחמד נחשבות" in SYSTEM_PROMPT
