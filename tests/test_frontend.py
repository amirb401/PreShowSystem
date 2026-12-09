import re
from pathlib import Path


def test_frontend_has_instagram_field():
    html = Path("static/index.html").read_text(encoding="utf-8")
    assert 'id="instagram"' in html and '"instagram"' in html.split("const fields")[1][:200] and html.count("innerHTML") == 0
    assert "שם המשתמש המדויק שלך באינסטגרם (לא חובה — אם תמלאו, רק החשבון הזה ייסרק)" in html


def test_sensitive_section_closed_and_not_printed():
    html = Path("static/index.html").read_text(encoding="utf-8")
    tag = re.search(r"<details[^>]*id=\"sensWrap\"[^>]*>", html).group(0)
    assert " open" not in tag and "noprint" in tag and "⚠️ מידע רגיש" in html
    assert re.search(r"@media print\s*\{[^}]*#sensWrap[^}]*display:\s*none", html, re.S)
    assert "sensList" in html.split("function resetReport")[1].split("}")[0]
    assert "sensWrap" in html.split("function resetReport")[1].split("}")[0]
    render = html.split("function renderSensitive")[1].split("\n  }")[0]
    assert "link(" not in render and "state.sens.accounts" in render and "state.sens.breaches" in render
    assert "(מופיעים בחלק 'מידע רגיש')" in html and "רק את/ה רואה את זה; לא נכלל בקובץ ה-PDF" in html


def test_frontend_badge():
    html = Path("static/index.html").read_text(encoding="utf-8")
    assert "כנראה שלך" in html and "a.badge" in html and html.count("innerHTML") == 0
    render = html.split("function renderAccounts")[1].split("\n  }")[0]
    assert "via_username" in render and "שנמצא דרך חשבון אחר, הוביל ל-${" in html


def test_new_account_ids_reset():
    html = Path("static/index.html").read_text(encoding="utf-8")
    reset = html.split("function resetReport")[1].split("}")[0]
    for id_ in re.findall(r'id="(acc[A-Za-z]*)"', html):
        assert id_ in reset


def test_frontend_habits():
    html = Path("static/index.html").read_text(encoding="utf-8")
    reset = html.split("function resetReport")[1].split("\n  }")[0]
    assert 'id="habitsWrap"' in html and "habitsWrap" in reset and "habitsList" in reset
    assert "🕒 מתי את/ה מפרסם/ת" in html and 'o.type === "habits"' in html and "DAY_HE" in html
    assert html.count("innerHTML") == 0
    render = html.split("function renderHabits")[1].split("\n  }")[0]
    assert "habitsList" in render and "habitsWrap" in render


def test_frontend_phone_kinds():
    html = Path("static/index.html").read_text(encoding="utf-8")
    assert '"registered"' in html and '"unchecked"' in html and 'phone: "מספר הטלפון"' in html
    assert "ספק: " in html and "(לפי הקידומת; ייתכן שהמספר הועבר)" in html and html.count("innerHTML") == 0


def test_frontend_archive():
    html = Path("static/index.html").read_text(encoding="utf-8")
    reset = html.split("function resetReport")[1].split("\n  }")[0]
    assert 'id="archiveWrap"' in html and 'wayback: "ארכיון האינטרנט"' in html and "🗄️ מה נשמר עליך בארכיון האינטרנט" in html
    assert "archiveWrap" in reset and "archiveList" in reset and 'o.type === "archive"' in html and html.count("innerHTML") == 0
    render = html.split("function renderArchive")[1].split("\n  }")[0]
    assert "oldest_url" in render and "safeUrl" in render


def _html():
    return Path("static/index.html").read_text(encoding="utf-8")


def test_picked_ig_dropped_only_for_server_accepted_handle():
    html = _html()
    assert "state.ig = " in html.split("async function start")[1].split("\n  }")[0]
    cfs = html.split("const confirmedForScan")[1].split("\n")[0]
    assert "state.ig" in cfs and '$("instagram")' not in cfs


def test_picker_hides_ig_candidates_for_exact_handle():
    html = _html()
    render = html.split("function renderCands")[1].split("\n  }\n")[0]
    assert "state.ig" in render and 'c.platform !== "instagram"' in render
    assert "ממלאת/ממלא חשבון אינסטגרם מדויק — רק הוא ייסרק" in html and html.count("innerHTML") == 0


def test_archive_count_has_unit():
    render = _html().split("function renderArchive")[1].split("\n  }")[0]
    assert "נשמר ב-${Number(a.count) || 0} חודשים שונים" in render


def test_relations_card_has_no_namesake_disclaimer():
    add = _html().split("function addFact")[1].split("\n  }")[0]
    assert 'f.confidence === "low" && f.category !== "relations"' in add


def test_instagram_row_label_shows_handles():
    html = _html()
    fn = html.split("function setSource")[1].split("\n  }\n")[0]
    assert "o.handles" in fn and '"אינסטגרם · "' in fn and "textContent" in fn and 'map((h) => "@" + h)' in fn
    assert html.count("innerHTML") == 0


def test_fixes_live_in_one_collapsible_section():
    html = _html()
    card = html.split("function addFact")[1].split("\n  }\n")[0] if "function addFact" in html else html
    assert "איך מעלימים את זה?" not in html
    assert '<details id="fixWrap" class="card hidden">' in html and "<summary>🧹 איך מעלימים את זה</summary>" in html
    assert 'id="fixList"' in html and 'id="fixWrap" class="card hidden" open' not in html
    reset = html.split("function resetReport")[1].split("\n  }")[0]
    assert '"fixList"' in reset and '"fixWrap"' in reset and '$("fixWrap").open = false' in reset
    assert "#fixWrap > * { display: block !important; }" in html and "beforeprint" in html and "afterprint" in html
    assert html.index('id="fixWrap"') < html.index('id="pdfBtn"') and html.count("innerHTML") == 0
