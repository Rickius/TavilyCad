import pytest

from tavilycad.events import EventLog
from tavilycad.search import probe_sites, run_search
from tavilycad.sites import match_site


@pytest.mark.parametrize(
    "url,site",
    [
        ("https://www.thingiverse.com/thing:12345", "thingiverse"),
        ("https://www.thingiverse.com/search?q=ornament", None),
        ("https://www.printables.com/model/123-snowflake", "printables"),
        ("https://www.printables.com/en/model/123-snowflake", "printables"),
        ("https://www.printables.com/tag/christmas", None),
        ("https://makerworld.com/en/models/456-star", "makerworld"),
        ("https://grabcad.com/library/xmas-ornament-1", "grabcad"),
        ("https://grabcad.com/library/tag/ornament", None),
        ("https://grabcad.com/library/software/solidworks", None),
        ("https://sketchfab.com/3d-models/tree-abc123", "sketchfab"),
        ("https://cults3d.com/en/3d-model/home/bauble", "cults3d"),
        ("https://cults3d.com/en/tags/christmas", None),
        ("https://www.myminifactory.com/object/3d-print-bell-1", "myminifactory"),
        ("https://thangs.com/designer/someone/3d-model/Star-123", "thangs"),
        ("https://example.com/thing:1", None),
        ("https://evil.com/?u=thingiverse.com/thing:1", None),
    ],
)
def test_match_site(url, site):
    found = match_site(url)
    assert (found.key if found else None) == site


PRINT = {"title": "Snowflake", "url": "https://www.printables.com/model/1-snow", "content": "A snowflake", "score": 0.9}
THING = {"title": "Thing", "url": "https://www.thingiverse.com/thing:9", "content": "x" * 500, "score": 0.8}
GRAB = {"title": "Grab ornament", "url": "https://grabcad.com/library/ornament-1", "content": "cad", "score": 0.5}
TAGPAGE = {"title": "Tag", "url": "https://www.printables.com/tag/xmas", "content": "", "score": 0.4}
YEGGI = {"title": "Ornament STL files", "url": "https://www.yeggi.com/q/ornament/stl-1", "content": "download", "score": 0.7}
BLOG = {"title": "Top 10 ornaments", "url": "https://printblog.example/top-10", "content": "article", "score": 0.6}
FRONT = {"title": "Home", "url": "https://printblog.example/", "content": "", "score": 0.1}


class FakeTavily:
    """The combined call is crowded: only Printables and Thingiverse come back. GrabCAD only answers when asked alone."""

    def __init__(self):
        self.calls = []

    def search(self, **kw):
        self.calls.append(kw)
        if "exclude_domains" in kw:
            return {"results": [YEGGI, BLOG, FRONT]}
        domains = kw["include_domains"]
        if len(domains) == 1:
            return {"results": [GRAB]} if domains == ["grabcad.com"] else {"results": []}
        return {"results": [PRINT, THING, TAGPAGE, dict(PRINT)]}

    def extract(self, urls, include_images):
        return {"results": [{"url": urls[0], "images": ["https://cdn.x/logo.png", "https://cdn.x/photo.jpg"]}]}


class FakeLLM:
    code_model = "fake-code-model"

    def __init__(self, keep=None, fail=False):
        self.keep, self.fail = keep if keep is not None else {0: "model"}, fail

    def classify_pages(self, pages):
        if self.fail:
            raise RuntimeError("model down")
        assert all({"title", "url", "snippet"} <= p.keys() for p in pages)
        return self.keep

    def pop_usage(self):
        return {"total": 321}


def search(**kw):
    log = EventLog()
    client = FakeTavily()
    args = dict(query="ornament", sites=["grabcad", "thingiverse", "printables"], include_other=False, client=client, llm=FakeLLM(), log=log)
    args.update(kw)
    return run_search(**args), client, log.snapshot()


def test_combined_search_filters_dedupes_and_thumbnails():
    out, client, _ = search(sites=["thingiverse", "printables"])
    assert [r["source_site"] for r in out["results"]] == ["printables", "thingiverse"]
    assert out["results"][0]["thumbnail_url"] == "https://cdn.x/photo.jpg"
    assert out["results"][1]["thumbnail_url"] is None and len(out["results"][1]["snippet"]) == 300
    assert sorted(client.calls[0]["include_domains"]) == ["printables.com", "thingiverse.com"]
    assert out["other"] == []


def test_site_missing_from_combined_call_is_topped_up_and_logged():
    out, client, events = search()
    assert {r["source_site"] for r in out["results"]} == {"grabcad", "thingiverse", "printables"}
    assert out["site_status"] == {
        "grabcad": {"count": 1, "status": "ok"}, "thingiverse": {"count": 1, "status": "ok"}, "printables": {"count": 1, "status": "ok"},
    }
    assert [c["include_domains"] for c in client.calls[1:2]] == [["grabcad.com"]]
    actions = [e["action"] for e in events]
    assert "Searching 3 model sites" in actions and "Looking on GrabCAD directly" in actions
    assert all(e["actor"] in ("tavily", "local") for e in events)
    combined = next(e for e in events if e["action"] == "Searching 3 model sites")
    assert "model pages" in combined["detail"] and "skipped" in combined["detail"]
    combined_summary = next(e for e in events if e["action"] == "Combined the results")
    assert combined_summary["actor"] == "local" and "GrabCAD 1" in combined_summary["detail"]


def test_site_that_stays_empty_is_reported_empty():
    out, _, events = search(sites=["grabcad", "cults3d"])
    assert out["site_status"]["cults3d"] == {"count": 0, "status": "empty"}
    assert any(e["action"] == "Looking on Cults3D directly" and e["detail"] == "nothing found" for e in events)


def test_only_requested_sites_are_queried():
    _, client, _ = search(sites=["thingiverse"])
    assert client.calls[0]["include_domains"] == ["thingiverse.com"]
    assert len(client.calls) == 2  # combined + extract is not a search; one top-up is not needed
    assert all("exclude_domains" not in c for c in client.calls)


def test_other_sites_are_filtered_by_token_factory():
    out, client, events = search(include_other=True)
    other_call = next(c for c in client.calls if "exclude_domains" in c)
    assert "thingiverse.com" in other_call["exclude_domains"] and "facebook.com" in other_call["exclude_domains"]
    assert [r["url"] for r in out["other"]] == ["https://www.yeggi.com/q/ornament/stl-1"]  # front page dropped, classifier kept index 0
    assert out["other"][0]["kind"] == "web" and out["other"][0]["source_label"] == "yeggi.com"
    tf = next(e for e in events if e["actor"] == "token_factory")
    assert out["other"][0]["page_type"] == "model"
    assert tf["meta"]["model"] == "fake-code-model" and tf["meta"]["tokens"] == 321 and tf["detail"].startswith("kept 1 of 2")


def test_token_factory_failure_falls_back_to_blocklist_only():
    out, _, events = search(include_other=True, llm=FakeLLM(fail=True))
    assert len(out["other"]) == 2
    assert next(e for e in events if e["actor"] == "token_factory")["status"] == "error"
    assert any(e["action"] == "Showing unfiltered web results" for e in events)


def test_validation():
    with pytest.raises(ValueError):
        search(query="  ")
    with pytest.raises(ValueError):
        search(sites=["nope"])
    with pytest.raises(ValueError):
        search(sites=[], include_other=False)


def test_probe_sites_reports_counts_and_errors():
    class Flaky(FakeTavily):
        def search(self, **kw):
            if kw["include_domains"] == ["thangs.com"]:
                raise RuntimeError("boom")
            return super().search(**kw)

    log = EventLog()
    out = probe_sites(Flaky(), log, "stand", ["grabcad", "thangs", "cults3d"])
    assert out["grabcad"]["count"] == 1 and out["grabcad"]["sample"].startswith("https://grabcad.com")
    assert out["thangs"]["error"] == "boom" and out["cults3d"]["count"] == 0
    assert len(log.snapshot()) == 3 and all(e["actor"] == "tavily" for e in log.snapshot())


def test_collection_pages_are_kept_and_labelled():
    out, _, events = search(include_other=True, llm=FakeLLM(keep={0: "collection", 1: "model"}))
    assert [(r["source_label"], r["page_type"]) for r in out["other"]] == [("yeggi.com", "collection"), ("printblog.example", "model")]
    assert "1 model pages, 1 collections" in next(e for e in events if e["actor"] == "token_factory")["detail"]


def test_partial_results_arrive_before_thumbnails():
    seen = {}

    def partial(payload):
        seen["no_thumbs"] = all(r["thumbnail_url"] is None for r in payload["results"])
        seen["count"] = len(payload["results"])

    out, _, _ = search(sites=["thingiverse", "printables"], on_partial=partial)
    assert seen == {"no_thumbs": True, "count": 2}
    assert out["results"][0]["thumbnail_url"] == "https://cdn.x/photo.jpg"


def test_every_tavily_event_records_the_exact_query_and_parameters():
    out, client, events = search(include_other=True)
    tavily = [e for e in events if e["actor"] == "tavily"]
    searches = [e for e in tavily if e["meta"].get("endpoint") == "search"]
    sent = [c["query"] for c in client.calls]
    assert sorted(e["meta"]["query"] for e in searches) == sorted(sent)  # what the log shows is what was sent
    combined = next(e for e in searches if e["action"].startswith("Searching 3 model sites"))
    assert combined["meta"]["query"] == "ornament 3D printable model" and "grabcad.com" in combined["meta"]["params"]
    topup = next(e for e in searches if e["action"] == "Looking on GrabCAD directly")
    assert topup["meta"]["params"].startswith("only grabcad.com")
    other = next(e for e in searches if e["action"] == "Searching the open web")
    assert other["meta"]["query"].endswith("STL download") and "excluding 8 listed sites" in other["meta"]["params"]
    extract = next(e for e in tavily if e["meta"].get("endpoint") == "extract")
    assert "page URLs" in extract["meta"]["params"]


def test_logo_search_does_not_double_the_word_logo():
    from tavilycad.search import search_logo_images

    class C:
        def __init__(self):
            self.sent = []

        def search(self, **kw):
            self.sent.append(kw["query"])
            return {"images": [{"url": "https://x/a.png", "description": "d"}]}

    c, log = C(), EventLog()
    search_logo_images("Tavily logo", client=c, log=log)
    search_logo_images("Acme", client=c, log=log)
    search_logo_images("LOGO design for Bolt", client=c, log=log)
    assert c.sent == ["Tavily logo", "Acme logo", "LOGO design for Bolt"]
    assert [e["meta"]["query"] for e in log.snapshot()] == c.sent
