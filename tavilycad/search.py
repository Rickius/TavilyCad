import concurrent.futures as cf
import re
from collections import Counter
from urllib.parse import urlparse

from pydantic import BaseModel
from tavily import TavilyClient

from .config import ConfigError, require_env
from .events import EventLog
from .sites import OPEN_WEB_BLOCKLIST, SITES, domains_for, label_for_host, match_site

NON_THUMBNAIL = re.compile(r"(logo|icon|avatar|sprite|favicon|\.svg(\?|$))", re.I)
QUERY_SUFFIX = " 3D printable model"


class ModelResult(BaseModel):
    title: str
    url: str
    snippet: str
    source_site: str  # a site key, or "web" for open-web results
    source_label: str
    kind: str = "site"  # site | web
    page_type: str | None = None  # web results only: model | collection
    thumbnail_url: str | None = None
    score: float | None = None


def _client() -> TavilyClient:
    return TavilyClient(api_key=require_env("TAVILY_API_KEY"))


def _pick_thumbnail(images: list) -> str | None:
    for img in images or []:
        url = img if isinstance(img, str) else img.get("url", "")
        if url.startswith("http") and not NON_THUMBNAIL.search(url):
            return url
    return None


def _site_results(response: dict, allowed: list[str] | None) -> tuple[list[ModelResult], list[str]]:
    kept, dropped, seen = [], [], set()
    for item in response.get("results", []):
        url = item.get("url", "")
        site = match_site(url, allowed)
        if not site or url in seen:
            dropped.append(url)
            continue
        seen.add(url)
        kept.append(
            ModelResult(
                title=item.get("title", "").strip() or url, url=url, snippet=(item.get("content") or "").strip()[:300],
                source_site=site.key, source_label=site.label, score=item.get("score"),
            )
        )
    return kept, dropped


def add_thumbnails(results: list[ModelResult], client: TavilyClient, log: EventLog | None = None) -> None:
    """Fill thumbnail_url using Tavily Extract (batches run in parallel). Failures leave thumbnails empty."""
    urls = [r.url for r in results if not r.thumbnail_url]
    if not urls:
        return
    log = log or EventLog()

    def extract(batch: list[str]) -> list[dict]:
        try:
            return client.extract(urls=batch, include_images=True).get("results", [])
        except Exception:
            return []

    with log.span("tavily", f"Fetching preview images for {len(urls)} pages", "Tavily Extract", endpoint="extract", params=f"{len(urls)} page URLs, with images") as ev:
        batches = [urls[i : i + 20] for i in range(0, len(urls), 20)]
        with cf.ThreadPoolExecutor(max_workers=len(batches)) as ex:
            by_url = {item.get("url"): item for items in ex.map(extract, batches) for item in items}
        for r in results:
            item = by_url.get(r.url)
            if item and not r.thumbnail_url:
                r.thumbnail_url = _pick_thumbnail(item.get("images", []))
        found = sum(1 for r in results if r.url in urls and r.thumbnail_url)
        ev.detail = f"found a preview for {found} of {len(urls)} pages"


def _search_other(query: str, client: TavilyClient, llm, log: EventLog, max_results: int = 15) -> list[ModelResult]:
    supported = [s.domain for s in SITES.values()]
    sent = query + QUERY_SUFFIX + " STL download"
    excluded = supported + OPEN_WEB_BLOCKLIST
    with log.span("tavily", "Searching the open web", "skipping the listed sites, social media and shops", endpoint="search",
                  query=sent, params=f"no domain filter · excluding {len(supported)} listed sites + {len(OPEN_WEB_BLOCKLIST)} social/shop domains · max {max_results} results") as ev:
        response = client.search(query=sent, exclude_domains=excluded, max_results=max_results, search_depth="basic")
        candidates = []
        for item in response.get("results", []):
            url = item.get("url", "")
            if urlparse(url).path.strip("/") == "":  # site front pages are never model pages
                continue
            candidates.append({"title": item.get("title", "").strip() or url, "url": url,
                               "snippet": (item.get("content") or "").strip(), "score": item.get("score")})
        ev.detail = f"{len(response.get('results', []))} pages from {len({label_for_host(c['url']) for c in candidates})} other sites"
    if not candidates:
        return []

    keep: dict[int, str] = {i: "model" for i in range(len(candidates))}
    try:
        with log.span("token_factory", "Checking which pages are real 3D models", f"{len(candidates)} pages",
                      model=getattr(llm, "code_model", "")) as ev:
            keep = llm.classify_pages(candidates)
            usage = llm.pop_usage() if hasattr(llm, "pop_usage") else None
            if usage:
                ev.meta["tokens"] = usage["total"]
            kinds = list(keep.values())
            ev.detail = f"kept {len(keep)} of {len(candidates)} ({kinds.count('model')} model pages, {kinds.count('collection')} collections)"
    except Exception:
        log.add("local", "Showing unfiltered web results", "the Token Factory check failed, so only the domain blocklist was applied")
    return [
        ModelResult(title=candidates[i]["title"], url=candidates[i]["url"], snippet=candidates[i]["snippet"][:300], source_site="web",
                    source_label=label_for_host(candidates[i]["url"]), kind="web", page_type=keep[i], score=candidates[i]["score"])
        for i in sorted(keep)
    ]


def run_search(
    query: str, sites: list[str], include_other: bool, client: TavilyClient | None = None, llm=None,
    log: EventLog | None = None, thumbnails: bool = True, max_results: int = 20, on_partial=None,
) -> dict:
    query = query.strip()
    if not query:
        raise ValueError("Query is empty.")
    unknown = [s for s in sites if s not in SITES]
    if unknown:
        raise ValueError(f"Unknown sites: {', '.join(unknown)}")
    if not sites and not include_other:
        raise ValueError("Turn on at least one site or 'Include other sites'.")
    log = log or EventLog()
    client = client or _client()

    pool = cf.ThreadPoolExecutor(max_workers=2)
    other_future = pool.submit(_search_other, query, client, llm, log) if include_other else None
    try:
        return _run_search(query, sites, include_other, client, log, thumbnails, max_results, other_future, on_partial)
    finally:
        pool.shutdown(wait=False)


def _run_search(query, sites, include_other, client, log, thumbnails, max_results, other_future, on_partial) -> dict:
    results: dict[str, ModelResult] = {}
    if sites:
        labels = ", ".join(SITES[k].label for k in sites)
        sent, cap, doms = query + QUERY_SUFFIX, min(max_results, 20), domains_for(sites)
        with log.span("tavily", f"Searching {len(sites)} model sites", labels, endpoint="search",
                      query=sent, params=f"only {', '.join(doms)} · max {cap} results") as ev:
            response = client.search(query=sent, include_domains=doms, max_results=cap, search_depth="basic")
            kept, dropped = _site_results(response, sites)
            for r in kept:
                results.setdefault(r.url, r)
            raw = len(response.get("results", []))
            ev.detail = f"{raw} pages returned · {len(kept)} are model pages" + (f" · {len(dropped)} skipped (tag, category or blog pages)" if dropped else "")

        by_site = Counter(r.source_site for r in results.values())
        missing = [k for k in sites if by_site[k] == 0]
        if missing:
            def top_up(key: str) -> list[ModelResult]:
                site = SITES[key]
                sent = query + QUERY_SUFFIX
                with log.span("tavily", f"Looking on {site.label} directly", f"{site.label} had no model pages in the combined search", endpoint="search",
                              query=sent, params=f"only {site.domain} · max 6 results") as ev:
                    resp = client.search(query=sent, include_domains=[site.domain], max_results=6, search_depth="basic")
                    found, _ = _site_results(resp, [key])
                    ev.detail = f"{len(found)} model pages" if found else "nothing found"
                    return found
            with cf.ThreadPoolExecutor(max_workers=min(8, len(missing))) as ex:
                for found in ex.map(top_up, missing):
                    for r in found:
                        results.setdefault(r.url, r)

    other = other_future.result() if other_future else []
    other = [r for r in other if r.url not in results]

    ordered = sorted(results.values(), key=lambda r: -(r.score or 0))
    by_site = Counter(r.source_site for r in ordered)
    site_status = {k: {"count": by_site[k], "status": "ok" if by_site[k] else "empty"} for k in sites}
    summary = " · ".join(f"{SITES[k].label} {site_status[k]['count']}" for k in sites)
    log.add("local", "Combined the results", summary + (f" · other sites {len(other)}" if include_other else ""))

    def payload() -> dict:
        return {"query": query, "results": [r.model_dump() for r in ordered], "other": [r.model_dump() for r in other], "site_status": site_status}

    if on_partial:
        on_partial(payload())  # show results now; previews are filled in below
    if thumbnails:
        add_thumbnails(ordered + other, client, log)
    return payload()


def probe_sites(client: TavilyClient, log: EventLog, query: str = "phone stand", sites: list[str] | None = None) -> dict:
    """Query each site on its own to see which ones actually return model pages."""
    keys = sites or list(SITES)

    def one(key: str) -> tuple[str, dict]:
        site = SITES[key]
        sent = query + QUERY_SUFFIX
        with log.span("tavily", f"Testing {site.label}", f"checking that {site.domain} returns model pages", endpoint="search",
                      query=sent, params=f"only {site.domain} · max 10 results") as ev:
            try:
                resp = client.search(query=sent, include_domains=[site.domain], max_results=10, search_depth="basic")
                found, _ = _site_results(resp, [key])
                info = {"count": len(found), "sample": found[0].url if found else None, "error": None}
                ev.detail = f"{len(found)} model pages" if found else "no model pages"
            except Exception as e:
                info = {"count": 0, "sample": None, "error": str(e)[:200]}
                ev.detail = f"failed: {info['error']}"
        return key, info

    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, keys))


def search_logo_images(query: str, max_results: int = 12, client: TavilyClient | None = None, log: EventLog | None = None) -> list[dict]:
    query = query.strip()
    if not query:
        raise ValueError("Query is empty.")
    log = log or EventLog()
    client = client or _client()
    sent = query if re.search(r"\blogo\b", query, re.I) else f"{query} logo"
    with log.span("tavily", "Searching for logo images", "image search with descriptions", endpoint="search",
                  query=sent, params=f"images on · max {max_results} results") as ev:
        response = client.search(
            query=sent, max_results=max_results, include_images=True,
            include_image_descriptions=True, search_depth="basic",
        )
        images = []
        for img in response.get("images", []):
            if isinstance(img, str):
                images.append({"url": img, "description": ""})
            else:
                images.append({"url": img.get("url", ""), "description": img.get("description", "")})
        images = [i for i in images if i["url"].startswith("http")]
        ev.detail = f"{len(images)} candidate images"
    return images


__all__ = ["ConfigError", "ModelResult", "add_thumbnails", "probe_sites", "run_search", "search_logo_images"]
