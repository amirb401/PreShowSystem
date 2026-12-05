from app.evidence import Evidence

def ev(source, url, via="name", text="", title="t", meta=None):
    return Evidence(source=source, title=title, url=url, text=text, via=via, meta=meta or {})
