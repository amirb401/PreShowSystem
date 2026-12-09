from app.habits import compute_habits


def test_habits_thursday_evening():
    ts = [f"2026-01-{d:02d}T18:30:00Z" for d in (1, 8, 15, 22, 29)] * 2 + ["2026-01-05T06:00:00Z", "2026-01-12T06:00:00Z"]
    h = compute_habits(ts)
    assert h["n_posts"] == 12 and h["top_days"][0] == "Thursday" and h["top_hours"][0] == "20:00" and h["share"] == 1.0


def test_habits_too_few():
    assert compute_habits(["2026-01-01T10:00:00Z"] * 9) is None


def test_habits_ties_earlier_first_and_bad_ts_ignored():
    ts = ["2026-01-05T10:00:00Z"] * 5 + ["2026-01-06T10:00:00Z"] * 5 + ["garbage"]
    h = compute_habits(ts)
    assert h["top_days"] == ["Monday", "Tuesday"] and h["n_posts"] == 10
