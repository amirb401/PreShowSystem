import json, httpx, pytest
from app.config import Settings
from app.sources import instagram
from app.sources.base import SkipSource

ACTOR = "https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items"
load = lambda n: json.load(open(f"tests/fixtures/{n}"))

def mock(respx_mock, details, posts):
    def handler(request):
        body = json.loads(request.content)
        return httpx.Response(200, json=details if body["resultsType"] == "details" else posts)
    return respx_mock.post(url__startswith=ACTOR).mock(side_effect=handler)

async def test_places_extracted(respx_mock, settings, client):
    route = mock(respx_mock, load("ig_details.json"), load("ig_posts.json"))
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    assert r.key == "instagram" and r.state == "done"
    assert [p["place"] for p in r.extra["places"]] == ["Tel Aviv, Israel", "Bangkok, Thailand"]
    assert r.extra["places"][0] == {"place": "Tel Aviv, Israel", "date": "2026-08-01", "url": "https://www.instagram.com/p/AAA/"}
    assert route.calls[0].request.headers["authorization"] == "Bearer apify"
    assert r.count == 4  # 1 profile + 3 posts
    profile = r.evidence[0]
    assert "PM @ Acme" in profile.text and "812" in profile.text
    assert "mom_levi" in next(e for e in r.evidence if e.url.endswith("/AAA/")).text

async def test_private_account(respx_mock, settings, client):
    d = load("ig_details.json"); d[0]["private"] = True
    mock(respx_mock, d, [])
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    assert r.extra["private"] == ["me"] and r.extra["places"] == []

async def test_posts_call_fails_still_returns_profile(respx_mock, settings, client):
    def handler(request):
        return httpx.Response(200, json=load("ig_details.json")) if json.loads(request.content)["resultsType"] == "details" else httpx.Response(500)
    respx_mock.post(url__startswith=ACTOR).mock(side_effect=handler)
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    assert r.state == "done" and r.count == 1

async def test_skip(client):
    with pytest.raises(SkipSource): await instagram.run(["https://www.instagram.com/me/"], Settings(), client)
    with pytest.raises(SkipSource): await instagram.run([], Settings(apify_token="x"), client)


async def test_private_note(respx_mock, settings, client):
    d = load("ig_details.json"); d[0]["private"] = True
    mock(respx_mock, d, [])
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    assert "פרטי" in r.note


async def test_both_calls_fail_raises(respx_mock, settings, client):
    respx_mock.post(url__startswith=ACTOR).mock(return_value=httpx.Response(402))
    with pytest.raises(httpx.HTTPError):
        await instagram.run(["https://www.instagram.com/me/"], settings, client)


async def test_via_exact_match(respx_mock, settings, client):
    d = load("ig_details.json"); d[0]["username"] = "ann"
    mock(respx_mock, d, [])
    r = await instagram.run(["https://www.instagram.com/ann/"], settings, client, via={"https://www.instagram.com/joanna/": "phone", "https://www.instagram.com/ann/": "provided"})
    assert r.evidence[0].via == "provided"


async def test_current_apify_shape_tagged_fullname_mentions_nested_location(respx_mock, settings, client):
    posts = [{"ownerUsername": "me", "url": "https://www.instagram.com/p/DDD/", "caption": "Dinner", "timestamp": "2026-10-01T19:00:00.000Z",
              "taggedUsers": [{"id": "1", "full_name": "Rina Levi", "is_verified": False}],
              "mentions": ["best_friend"], "location": {"name": "Haifa, Israel"}}]
    mock(respx_mock, load("ig_details.json"), posts)
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    post = next(e for e in r.evidence if e.url.endswith("/DDD/"))
    assert "Rina Levi" in post.text and "best_friend" in post.text
    assert r.extra["places"] == [{"place": "Haifa, Israel", "date": "2026-10-01", "url": "https://www.instagram.com/p/DDD/"}]


async def test_evidence_meta_for_report(respx_mock, settings, client):
    mock(respx_mock, load("ig_details.json"), load("ig_posts.json"))
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    prof = r.evidence[0].meta
    assert prof["kind"] == "profile" and prof["name"] == "Dana Levi" and prof["bio"].startswith("PM") and prof["followers"] == 812
    post = next(e for e in r.evidence if e.url.endswith("/AAA/")).meta
    assert post["caption"] == "Sunset at the beach" and post["tagged"] == "mom_levi" and post["place"] == "Tel Aviv, Israel"


async def test_post_image_in_meta(respx_mock, settings, client):
    posts = load("ig_posts.json"); posts[0]["displayUrl"] = "https://x.cdninstagram.com/post.jpg"
    mock(respx_mock, load("ig_details.json"), posts)
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    assert next(e for e in r.evidence if e.url.endswith("/AAA/")).meta["image"] == "https://x.cdninstagram.com/post.jpg"


async def test_comments_and_timestamps(respx_mock, settings, client):
    mock(respx_mock, load("ig_details.json"), load("ig_posts.json"))
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client, via={"https://www.instagram.com/me/": "provided"})
    post = next(e for e in r.evidence if e.url.endswith("/AAA/"))
    assert len(post.meta["comments"]) == 2 and post.meta["comments"][0] == "noa_levi: Gorgeous!"
    assert "comments: noa_levi: Gorgeous! / tal_cohen: Wish I was there" in post.text
    assert post.meta["timestamp"] == "2026-08-01T18:00:00.000Z" and post.meta["date"] == "2026-08-01"
    assert "2025-07-15T10:00:00.000Z" in r.extra["timestamps"] and len(r.extra["timestamps"]) == 3
    assert "comments:" not in next(e for e in r.evidence if e.url.endswith("/BBB/")).text


async def test_comments_capped_and_truncated(respx_mock, settings, client):
    posts = [{"ownerUsername": "me", "url": "https://www.instagram.com/p/EEE/", "timestamp": "2026-10-01T19:00:00.000Z",
              "latestComments": [{"ownerUsername": f"u{i}", "text": "x" * 400} for i in range(8)] + ["junk"]}]
    mock(respx_mock, load("ig_details.json"), posts)
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    c = next(e for e in r.evidence if e.url.endswith("/EEE/")).meta["comments"]
    assert len(c) == 5 and c[0] == "u0: " + "x" * 150


async def test_collab_post_not_provided(respx_mock, settings, client):
    posts = load("ig_posts.json"); posts[0]["ownerUsername"] = "brand_x"
    mock(respx_mock, load("ig_details.json"), posts)
    r = await instagram.run(["https://www.instagram.com/dl/"], settings, client,
                            via={"https://www.instagram.com/dl/": "provided"})
    by = {e.url.rsplit("/", 2)[-2]: e.via for e in r.evidence if e.meta.get("kind") == "post"}
    assert by["AAA"] == "derived" and by["BBB"] == "derived"  # owners "me"/"brand_x" are not the scanned handle "dl"
    assert "2026-08-01T18:00:00.000Z" not in r.extra["timestamps"]  # someone else's post is not the user's habit


async def test_owner_via_mapping(respx_mock, settings, client):
    posts = load("ig_posts.json"); posts[1]["ownerUsername"] = ""; posts[2]["ownerUsername"] = "other"
    mock(respx_mock, [], posts)
    one = await instagram.run(["https://www.instagram.com/me/"], settings, client, via={"https://www.instagram.com/me/": "phone"})
    assert [e.via for e in one.evidence] == ["phone", "phone", "derived"]  # known, empty owner in single batch, unknown
    two = await instagram.run(["https://www.instagram.com/me/", "https://www.instagram.com/ann/"], settings, client,
                              via={"https://www.instagram.com/me/": "phone", "https://www.instagram.com/ann/": "provided"})
    assert [e.via for e in two.evidence] == ["phone", "derived", "derived"]


async def test_comment_without_owner_is_just_text(respx_mock, settings, client):
    posts = [{"ownerUsername": "me", "url": "https://www.instagram.com/p/OWN/", "timestamp": "2026-10-01T19:00:00.000Z",
              "latestComments": [{"text": "lovely"}, {"ownerUsername": "noa", "text": "wow"}]}]
    mock(respx_mock, load("ig_details.json"), posts)
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    post = next(e for e in r.evidence if e.url.endswith("/OWN/"))
    assert post.meta["comments"] == ["lovely", "noa: wow"] and "comments: lovely / noa: wow" in post.text
