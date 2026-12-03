import io
import re

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from tavilycad import logo, main, pipeline
from tavilycad.logo import FetchError, UnsafeURL, check_url_safe, fetch_image_bytes
from tests.helpers import wait_job

PUBLIC = {"example.com": ["93.184.216.34"], "cdn.example.com": ["93.184.216.35"]}


def resolver(host):
    return PUBLIC.get(host) or {"internal.test": ["10.0.0.5"], "loop.test": ["127.0.0.1"], "localhost": ["127.0.0.1"], "v6.test": ["::1"], "mixed.test": ["93.184.216.34", "192.168.1.9"]}[host]


# ---------------------------------------------------------------- synthetic images


def png(im: Image.Image) -> bytes:
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def ring_image(size=200, bg=(255, 255, 255), fg=(0, 0, 0), transparent=False) -> Image.Image:
    s = size * 4
    hole = (0, 0, 0, 0) if transparent else bg + (255,)
    im = Image.new("RGBA", (s, s), hole if transparent else bg + (255,))
    d = ImageDraw.Draw(im)
    d.ellipse([s * 0.1, s * 0.1, s * 0.9, s * 0.9], fill=fg + (255,))
    d.ellipse([s * 0.3, s * 0.3, s * 0.7, s * 0.7], fill=hole)
    return im.resize((size, size), Image.LANCZOS)


def photo_image(size=200) -> Image.Image:
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[:size, :size]
    arr = np.stack([xx * 1.2, yy * 1.2, (xx + yy) * 0.6], -1) + rng.normal(0, 18, (size, size, 3))
    return Image.fromarray(np.clip(arr, 0, 255).astype("uint8"))


def subpaths(svg: str) -> int:
    return svg.count("M")


# -------------------------------------------------------------------- flatness


def test_flat_logo_scores_high_and_photo_low():
    flat = logo.flatness(logo.prepare(png(ring_image())))
    photo = logo.flatness(logo.prepare(png(photo_image())))
    assert flat >= logo.FLAT_THRESHOLD > photo
    assert flat > 0.9 and photo < 0.5


def test_shaded_gradient_is_not_flat():
    yy, xx = np.mgrid[:200, :200]
    shaded = np.clip(255 * np.hypot(yy - 100, xx - 100) / 140, 0, 255).astype("uint8")
    assert logo.flatness(logo.prepare(png(Image.fromarray(shaded)))) < logo.FLAT_THRESHOLD


def test_blank_image_is_not_flat():
    assert logo.flatness(logo.prepare(png(Image.new("RGB", (100, 100), "white")))) <= 0.2


# --------------------------------------------------------------------- tracing


def test_trace_ring_keeps_hole_as_second_subpath():
    svg = logo.trace_svg(logo.prepare(png(ring_image())))
    assert svg.startswith("<svg") and 'fill-rule="evenodd"' in svg
    assert svg.count("<path") == 1 and subpaths(svg) == 2


def test_trace_invert_swaps_foreground_and_background():
    p = logo.prepare(png(ring_image()))
    normal, inverted = logo.trace_svg(p), logo.trace_svg(p, invert=True)
    assert subpaths(normal) == 2
    assert subpaths(inverted) == 3  # background plate, ring edge, hole edge
    assert normal != inverted


def test_trace_light_logo_on_dark_background_uses_logo_as_foreground():
    svg = logo.trace_svg(logo.prepare(png(ring_image(bg=(0, 0, 0), fg=(255, 255, 255)))))
    assert subpaths(svg) == 2


def test_trace_white_on_transparent_uses_alpha():
    p = logo.prepare(png(ring_image(fg=(255, 255, 255), transparent=True)))
    assert 0.3 < p.fg.mean() < 0.45
    assert subpaths(logo.trace_svg(p)) == 2


def test_trace_y_axis_points_down():
    arr = np.full((200, 200), 255, np.uint8)
    arr[10:40, 10:40] = 0
    svg = logo.trace_svg(logo.prepare(png(Image.fromarray(arr))))
    nums = [float(n) for n in re.findall(r"-?\d+\.\d+", svg[svg.index(' d="'):])]
    assert max(nums) <= 40.5 and min(nums) >= 9.5  # blob stays top-left


def test_trace_downscales_to_600_and_reports_size():
    result = logo.trace_svg(logo.prepare(png(ring_image(size=1200))))
    p = logo.prepare(png(ring_image(size=1200)))
    assert p.size == (600, 600) and p.original_size == (1200, 1200)
    assert 'width="600"' in result


def test_trace_blank_image_has_no_shape():
    with pytest.raises(logo.NoShape):
        logo.trace_svg(logo.prepare(png(Image.new("RGB", (80, 80), "white"))))


def test_prepare_rejects_garbage_and_huge_images():
    with pytest.raises(logo.ImageError):
        logo.prepare(b"<html>not an image</html>")
    with pytest.raises(logo.ImageError):
        logo.prepare(png(Image.new("L", (6000, 6000))))


# ------------------------------------------------------------------------ SSRF


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/a.png",
        "http://localhost/a.png",
        "http://127.0.0.1/a.png",
        "http://[::1]/a.png",
        "http://10.1.2.3/a.png",
        "http://192.168.0.1/a.png",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0/a.png",
        "http://224.0.0.1/a.png",
        "http://[::ffff:127.0.0.1]/a.png",
        "http://internal.test/a.png",
        "http://loop.test/a.png",
        "http://v6.test/a.png",
        "http://mixed.test/a.png",
        "http://user:pw@example.com/a.png",
        "http:///nohost",
    ],
)
def test_unsafe_urls_are_refused(url):
    with pytest.raises(UnsafeURL):
        check_url_safe(url, resolver)


def test_public_url_is_allowed():
    check_url_safe("https://example.com/logo.png", resolver)
    check_url_safe("http://93.184.216.34/logo.png", resolver)


def transport(handler):
    return httpx.MockTransport(handler)


def test_fetch_returns_bytes():
    t = transport(lambda req: httpx.Response(200, content=b"abc", headers={"content-type": "image/png"}))
    assert fetch_image_bytes("https://example.com/a.png", transport=t, resolver=resolver) == b"abc"


def test_fetch_follows_public_redirect():
    def handler(req):
        if req.url.host == "example.com":
            return httpx.Response(302, headers={"location": "https://cdn.example.com/b.png"})
        return httpx.Response(200, content=b"ok")

    assert fetch_image_bytes("https://example.com/a.png", transport=transport(handler), resolver=resolver) == b"ok"


def test_fetch_refuses_redirect_to_private_address():
    def handler(req):
        return httpx.Response(302, headers={"location": "http://internal.test/secret"})

    with pytest.raises(UnsafeURL):
        fetch_image_bytes("https://example.com/a.png", transport=transport(handler), resolver=resolver)


def test_fetch_refuses_redirect_to_file_scheme_and_loopback_literal():
    for location in ("file:///etc/passwd", "http://127.0.0.1:8000/api/health"):
        t = transport(lambda req, loc=location: httpx.Response(301, headers={"location": loc}))
        with pytest.raises(UnsafeURL):
            fetch_image_bytes("https://example.com/a.png", transport=t, resolver=resolver)


def test_fetch_limits_redirects_to_three():
    hops = []

    def handler(req):
        hops.append(str(req.url))
        return httpx.Response(302, headers={"location": f"https://example.com/{len(hops)}"})

    with pytest.raises(FetchError, match="redirects"):
        fetch_image_bytes("https://example.com/0", transport=transport(handler), resolver=resolver)
    assert len(hops) == logo.MAX_REDIRECTS + 1


def test_fetch_rejects_oversize_by_header_and_by_stream():
    declared = transport(lambda req: httpx.Response(200, content=b"x", headers={"content-length": str(10_000_000)}))
    with pytest.raises(FetchError, match="larger"):
        fetch_image_bytes("https://example.com/a.png", transport=declared, resolver=resolver)

    streamed = transport(lambda req: httpx.Response(200, content=b"x" * 2000))
    with pytest.raises(FetchError, match="larger"):
        fetch_image_bytes("https://example.com/a.png", max_bytes=1000, transport=streamed, resolver=resolver)


def test_fetch_wraps_http_errors_and_timeouts():
    with pytest.raises(FetchError, match="404"):
        fetch_image_bytes("https://example.com/a.png", transport=transport(lambda r: httpx.Response(404)), resolver=resolver)

    def boom(req):
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(FetchError, match="Download failed"):
        fetch_image_bytes("https://example.com/a.png", transport=transport(boom), resolver=resolver)


# ------------------------------------------------------------- ranking and API


@pytest.fixture
def api(monkeypatch):
    images = {
        "https://example.com/photo.jpg": png(photo_image()),
        "https://example.com/logo.png": png(ring_image()),
        "https://example.com/white.png": png(ring_image(fg=(255, 255, 255), transparent=True)),
        "https://example.com/broken.png": b"not an image",
    }

    def fake_fetch(url, **kw):
        if url == "https://example.com/gone.png":
            raise FetchError("The server answered 404.")
        if url == "http://internal.test/x.png":
            raise UnsafeURL("That address is not allowed.")
        return images[url]

    monkeypatch.setattr(logo, "fetch_image_bytes", fake_fetch)
    return TestClient(main.app)


def candidates():
    return [
        {"url": "https://example.com/photo.jpg", "description": "3D render"},
        {"url": "https://example.com/gone.png", "description": "404"},
        {"url": "https://example.com/logo.png", "description": "primary"},
        {"url": "https://example.com/broken.png", "description": "garbage"},
        {"url": "http://internal.test/x.png", "description": "blocked"},
        {"url": "https://example.com/white.png", "description": "white on transparent"},
    ]


def test_rank_candidates_orders_by_flatness_and_drops_bad_ones(api):
    ranked = logo.rank_candidates(candidates())
    assert [r["url"].rsplit("/", 1)[1] for r in ranked] == ["white.png", "logo.png", "photo.jpg"]
    assert ranked[-1]["url"].endswith("photo.jpg")
    assert [r["flat"] for r in ranked] == [True, True, False]
    scores = [r["flat_score"] for r in ranked]
    assert scores == sorted(scores, reverse=True) and all(0 <= s <= 1 for s in scores)
    assert ranked[0].keys() == {"url", "description", "flat", "flat_score", "width", "height"}
    assert (ranked[-1]["width"], ranked[-1]["height"]) == (200, 200)


def test_logo_images_job_reports_activity(api, monkeypatch):
    seen = {}

    def fake_search(query, max_results, log=None):
        seen.update(query=query, max_results=max_results)
        log.add("tavily", "Searching for logo images", "3 candidate images")
        return candidates()

    monkeypatch.setattr(main, "search_logo_images", fake_search)
    monkeypatch.setenv("TAVILY_API_KEY", "test")
    r = api.post("/api/logo-images", json={"query": "Tavily logo", "max_results": 6})
    assert r.status_code == 200
    job = wait_job(api, r.json()["job_id"])
    assert job["status"] == "done", job
    images = job["result"]["images"]
    assert len(images) == 3 and images[-1]["flat"] is False
    assert seen == {"query": "Tavily logo", "max_results": 6}
    actors = [e["actor"] for e in job["events"]]
    assert actors == ["tavily", "local"] and "flat enough" in job["events"][1]["detail"]


def test_logo_images_validation_and_missing_key(api, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "test")
    assert api.post("/api/logo-images", json={"query": "   "}).status_code == 400
    assert api.post("/api/logo-images", json={"query": "x", "max_results": 0}).status_code == 422
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    r = api.post("/api/logo-images", json={"query": "Tavily logo"})
    assert r.status_code == 503 and "TAVILY_API_KEY" in r.text


def test_from_logo_really_refuses_private_urls_without_patching_fetch():
    # No monkeypatching: the real SSRF guard runs before any network access.
    client = TestClient(main.app)
    for url in ("http://127.0.0.1:8000/api/health", "file:///etc/passwd", "http://169.254.169.254/"):
        assert client.post("/api/projects/from-logo", json={"url": url}).status_code == 400


def test_logo_project_builds_and_activity_is_local(api, monkeypatch, tmp_path):
    from tavilycad.projects import ProjectStore

    monkeypatch.setattr(main, "projects", ProjectStore(tmp_path))
    monkeypatch.setattr(pipeline, "fetch_image_bytes", lambda url, **kw: png(ring_image()))
    monkeypatch.setattr(logo, "check_url_safe", lambda url, **kw: None)
    r = api.post("/api/projects/from-logo", json={"url": "https://example.com/logo.png"})
    assert r.status_code == 200
    job = wait_job(api, r.json()["job_id"])
    assert job["status"] == "done", job["error"]
    state = api.get(f"/api/projects/{r.json()['project_id']}").json()
    assert state["kind"] == "logo" and state["current_version"] == 1
    assert {p["name"] for p in state["parameters"]} == {"WIDTH", "DEPTH", "BASE_THICKNESS", "BASE_MARGIN", "INVERT"}
    assert state["report"]["is_watertight"]
    assert all(e["actor"] == "local" for e in state["events"])  # no model call to trace and build
    assert [e["action"] for e in state["events"]][:3] == ["Downloading the image", "Tracing the outline", "Building the model"]
    # parameter changes rebuild without a model call, including the invert switch
    after = api.post(f"/api/projects/{r.json()['project_id']}/params", json={"values": {"DEPTH": 5, "INVERT": 1}})
    assert after.status_code == 200 and after.json()["current_version"] == 2
    assert api.get(f"/api/projects/{r.json()['project_id']}/reference").status_code == 200
