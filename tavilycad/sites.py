import re
from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class Site:
    key: str
    label: str
    domain: str
    model_path: re.Pattern


# Path patterns for individual model pages. Written from knowledge of each site's
# URL scheme and not yet checked against live search results; adjust here if a
# site changes its URLs.
SITES: dict[str, Site] = {
    s.key: s
    for s in [
        Site("grabcad", "GrabCAD", "grabcad.com", re.compile(r"^/library/(?!software/|tag/|category/)[^/]+/?$")),
        Site("thingiverse", "Thingiverse", "thingiverse.com", re.compile(r"^/thing:\d+")),
        Site("printables", "Printables", "printables.com", re.compile(r"^(/[a-z]{2})?/model/\d+")),
        Site("makerworld", "MakerWorld", "makerworld.com", re.compile(r"^(/[a-z]{2})?/models/\d+")),
        Site("thangs", "Thangs", "thangs.com", re.compile(r"^/designer/[^/]+/3d-model/")),
        Site("cults3d", "Cults3D", "cults3d.com", re.compile(r"^(/[a-z]{2})?/3d-model/")),
        Site("myminifactory", "MyMiniFactory", "myminifactory.com", re.compile(r"^/object/")),
        Site("sketchfab", "Sketchfab", "sketchfab.com", re.compile(r"^/3d-models/")),
    ]
}


def domains_for(keys: list[str] | None) -> list[str]:
    selected = [SITES[k] for k in keys] if keys else list(SITES.values())
    return [s.domain for s in selected]


def match_site(url: str, allowed_keys: list[str] | None = None) -> Site | None:
    """Return the site if `url` is an individual model page on a supported site."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    for site in SITES.values():
        if allowed_keys and site.key not in allowed_keys:
            continue
        if host == site.domain or host.endswith("." + site.domain):
            if site.model_path.match(parsed.path):
                return site
    return None


# Domains that dominate open-web results but never host downloadable models.
OPEN_WEB_BLOCKLIST = [
    "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "pinterest.com",
    "reddit.com", "etsy.com", "amazon.com", "ebay.com", "linkedin.com", "quora.com", "wikipedia.org", "medium.com",
]


def label_for_host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host
