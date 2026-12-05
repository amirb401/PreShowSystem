from app.birthday import detect_birthday, is_own_birthday_post, age_in
from app.evidence import EvidenceStore
from tests.helpers import ev


def post(url, date, caption, via="provided", source="instagram"):
    key = "caption" if source == "instagram" else "text"
    return ev(source, url, via=via, meta={"kind": "post", "date": date, key: caption})


def test_own_birthday_posts_detected():
    for c in ["It's my birthday!", "happy birthday to me 🎂", "Turned 30 today", "היום אני בת 30", "יום הולדת לי",
              "יומולדת 25 שמח לי 🎂", "30th birthday vibes", "bday weekend with the girls"]:
        assert is_own_birthday_post(c), c


def test_greetings_to_others_ignored():
    for c in ["Happy birthday to my amazing mom!", "happy birthday @dana ❤️", "יום הולדת שמח לאחותי",
              "מזל טוב לבן שלי שהיום בן 5", "Happy bday bro", "Celebrating my dad's 60th birthday", "Nice sunset"]:
        assert not is_own_birthday_post(c), c


def test_age_extraction():
    assert age_in("Turned 30 today") == 30 and age_in("היום אני בת 31") == 31 and age_in("my 25th birthday") == 25
    assert age_in("birthday!") is None and age_in("turned 150") is None


def test_recurring_date_across_years_is_high_confidence():
    s = EvidenceStore()
    s.add([post("https://www.instagram.com/p/A/", "2024-03-12", "It's my birthday 🎂"),
           post("https://www.instagram.com/p/B/", "2025-03-13", "Turned 30 yesterday, thank you all!"),
           post("https://www.instagram.com/p/C/", "2025-07-01", "Beach day")])
    b = detect_birthday(s)
    assert b["day"] == 12 and b["month"] == 3 and b["confidence"] == "high"
    assert b["year"] == 1995 and b["years_seen"] == [2024, 2025]
    assert b["urls"] == ["https://www.instagram.com/p/A/", "https://www.instagram.com/p/B/"]


def test_single_post_with_today_is_medium():
    s = EvidenceStore()
    s.add([post("https://www.instagram.com/p/A/", "2025-06-02", "Today I turned 28!")])
    b = detect_birthday(s)
    assert (b["day"], b["month"], b["year"], b["confidence"]) == (2, 6, 1997, "medium")


def test_single_vague_post_is_low():
    s = EvidenceStore()
    s.add([post("https://www.instagram.com/p/A/", "2025-06-05", "birthday weekend 🎂")])
    assert detect_birthday(s)["confidence"] == "low"


def test_only_own_accounts_count():
    s = EvidenceStore()
    s.add([post("https://www.instagram.com/p/A/", "2025-03-12", "It's my birthday", via="username"),
           post("https://www.facebook.com/x/posts/1", "2025-03-12", "It's my birthday", via="name", source="facebook")])
    assert detect_birthday(s) is None


def test_facebook_own_posts_count():
    s = EvidenceStore()
    s.add([post("https://www.facebook.com/me/posts/1", "2023-11-20", "יום הולדת לי היום 🎂", source="facebook")])
    b = detect_birthday(s)
    assert (b["day"], b["month"]) == (20, 11)


def test_nothing_found():
    assert detect_birthday(EvidenceStore()) is None
