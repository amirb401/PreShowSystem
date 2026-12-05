from app.matching import match, name_score, translit, username_score


def test_translit_basic():
    assert translit("דנה לוי") == translit("דנה לוי").lower()
    assert "dn" in translit("דנה").replace("a", "").replace("e", "")


def test_hebrew_name_matches_english():
    assert name_score("עמיר בליזובסקי", "Amir Blizovsky") >= 0.75
    assert name_score("דנה לוי", "Dana Levi") >= 0.75
    assert name_score("יוסי כהן", "Yossi Cohen") >= 0.7


def test_reordered_names():
    assert name_score("Dana Levi", "Levi Dana") >= 0.9


def test_unrelated_low():
    assert name_score("Dana Levi", "Michael Jordan") < 0.4
    assert name_score("דנה לוי", "Michael Jordan") < 0.4


def test_empty_names():
    assert name_score("", "Dana Levi") == 0 and name_score("Dana", "") == 0


def test_username_score():
    assert username_score("amir.b92", ["amirb"]) >= 0.7
    assert username_score("totally_else", ["amirb"]) < 0.5
    assert username_score("x", []) == 0


def test_match_strong_and_reasons():
    score, reasons = match("Dana Levi", ["danalevi"], "dana.levi", "Dana Levi", "Tel Aviv 🇮🇱", strong=True)
    assert score >= 90 and len(reasons) == 4


def test_match_weak():
    score, reasons = match("Dana Levi", [], "mj23", "Michael Jordan", "Chicago", strong=False)
    assert score < 30 and reasons == []


def test_cap_99():
    score, _ = match("Dana Levi", ["dana.levi"], "dana.levi", "Dana Levi", "Israel", strong=True)
    assert score == 99


def test_exact_name_beats_extra_words():
    assert name_score("National Geographic", "National Geographic") > name_score("National Geographic", "National Geographic Africa")
    assert name_score("Dana Levi", "Dana Levi Cohen") >= 0.75  # a third name still matches well
