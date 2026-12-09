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
