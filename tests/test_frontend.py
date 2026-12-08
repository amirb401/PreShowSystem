from pathlib import Path


def test_frontend_has_instagram_field():
    html = Path("static/index.html").read_text(encoding="utf-8")
    assert 'id="instagram"' in html and '"instagram"' in html.split("const fields")[1][:200] and html.count("innerHTML") == 0
    assert "שם המשתמש המדויק שלך באינסטגרם (לא חובה — אם תמלאו, רק החשבון הזה ייסרק)" in html
