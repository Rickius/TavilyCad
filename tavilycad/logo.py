"""Logo candidates: safe image fetching, flatness ranking and bitmap-to-SVG tracing."""
import io
import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx
import numpy as np
import potrace
from PIL import Image

MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 10.0
MAX_REDIRECTS = 3
MAX_PIXELS = 25_000_000
TRACE_MAX_SIDE = 600
FLAT_THRESHOLD = 0.72
USER_AGENT = "Mozilla/5.0 (compatible; TavilyCAD/0.1)"


class UnsafeURL(ValueError):
    """The URL is not allowed to be fetched by the server."""


class FetchError(RuntimeError):
    """The URL could not be downloaded."""


class ImageError(ValueError):
    """The bytes are not a usable image."""


class NoShape(ValueError):
    """No foreground shape was found to trace."""


# ---------------------------------------------------------------- safe fetching


def _resolve(host: str) -> list[str]:
    try:
        return [info[4][0] for info in socket.getaddrinfo(host, None)]
    except socket.gaierror as e:
        raise FetchError(f"Could not resolve {host}.") from e


def _is_public(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_url_safe(url: str, resolver=None) -> None:
    """Raise UnsafeURL unless `url` is http(s) and every address it resolves to is public."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURL("Only http and https URLs are allowed.")
    host = parsed.hostname
    if not host:
        raise UnsafeURL("The URL has no host.")
    if parsed.username or parsed.password:
        raise UnsafeURL("URLs with credentials are not allowed.")
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        addresses = (resolver or _resolve)(host)
    if not addresses:
        raise FetchError(f"Could not resolve {host}.")
    for addr in addresses:
        if not _is_public(addr):
            raise UnsafeURL("That address is not allowed.")


def fetch_image_bytes(url: str, *, max_bytes: int = MAX_BYTES, timeout: float = TIMEOUT_S, transport=None, resolver=None) -> bytes:
    """Download `url` with SSRF checks on every hop, a redirect limit and a size cap.

    Residual risk: the host is resolved here and again when connecting, so a hostile DNS
    server could answer differently the second time (DNS rebinding).
    """
    with httpx.Client(transport=transport, timeout=timeout, follow_redirects=False, headers={"User-Agent": USER_AGENT}) as client:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            check_url_safe(current, resolver)
            try:
                with client.stream("GET", current) as resp:
                    if resp.is_redirect:
                        location = resp.headers.get("location")
                        if not location:
                            raise FetchError("Redirect without a location.")
                        current = urljoin(current, location)
                        continue
                    if resp.status_code >= 400:
                        raise FetchError(f"The server answered {resp.status_code}.")
                    declared = resp.headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > max_bytes:
                        raise FetchError("The image is larger than 5 MB.")
                    buf = bytearray()
                    for chunk in resp.iter_bytes():
                        buf += chunk
                        if len(buf) > max_bytes:
                            raise FetchError("The image is larger than 5 MB.")
                    return bytes(buf)
            except httpx.HTTPError as e:
                raise FetchError(f"Download failed: {e.__class__.__name__}.") from e
        raise FetchError("Too many redirects.")


# ------------------------------------------------------------- image analysis


@dataclass
class Prepared:
    rgb: np.ndarray  # HxWx3 uint8, composited on white
    gray: np.ndarray  # HxW uint8
    fg: np.ndarray  # HxW bool, default foreground
    pixels: np.ndarray  # HxW bool, pixels that count for flatness (opaque ones)
    original_size: tuple[int, int]

    @property
    def size(self) -> tuple[int, int]:
        return self.gray.shape[1], self.gray.shape[0]


def otsu_threshold(gray: np.ndarray) -> int:
    hist = np.bincount(gray.ravel(), minlength=256).astype(float)
    total = hist.sum()
    levels = np.arange(256)
    w_b = np.cumsum(hist)
    w_f = total - w_b
    sum_b = np.cumsum(hist * levels)
    with np.errstate(divide="ignore", invalid="ignore"):
        m_b = sum_b / w_b
        m_f = (sum_b[-1] - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
    between = np.nan_to_num(between)
    return int(np.argmax(between))


def prepare(data: bytes, max_side: int = TRACE_MAX_SIDE) -> Prepared:
    try:
        img = Image.open(io.BytesIO(data))
        if img.size[0] * img.size[1] > MAX_PIXELS:
            raise ImageError("The image is too large.")
        img.load()
    except ImageError:
        raise
    except Exception as e:
        raise ImageError("Could not read an image from that data.") from e

    original_size = img.size
    img = img.convert("RGBA")
    img.thumbnail((max_side, max_side), Image.LANCZOS)
    rgba = np.asarray(img)
    alpha = rgba[..., 3]

    white = Image.new("RGBA", img.size, (255, 255, 255, 255))
    rgb_img = Image.alpha_composite(white, img).convert("RGB")
    rgb = np.asarray(rgb_img)
    gray = np.asarray(rgb_img.convert("L"))

    transparent = float((alpha < 128).mean())
    if 0.02 <= transparent <= 0.98:
        fg = alpha >= 128
        pixels = fg.copy()
    else:
        pixels = np.ones(gray.shape, dtype=bool)
        if int(gray.min()) == int(gray.max()):
            fg = np.zeros(gray.shape, dtype=bool)
        else:
            dark = gray <= otsu_threshold(gray)
            h, w = gray.shape
            b = max(1, int(0.015 * min(h, w)))
            border = np.zeros(gray.shape, dtype=bool)
            border[:b, :] = border[-b:, :] = border[:, :b] = border[:, -b:] = True
            background_is_dark = dark[border].mean() > 0.5
            fg = ~dark if background_is_dark else dark
    return Prepared(rgb, gray, fg, pixels, original_size)


def flatness(p: Prepared) -> float:
    """0..1, higher means a flat, few-colour image that extrudes cleanly. Deterministic, no model call."""
    px = p.pixels
    if px.sum() < 16:
        return 0.0
    colors = (p.rgb[px] >> 4).astype(np.int32)
    bins = colors[:, 0] * 256 + colors[:, 1] * 16 + colors[:, 2]
    counts = np.sort(np.bincount(bins, minlength=4096))[::-1]
    top4 = counts[:4].sum() / counts.sum()

    g = p.gray[px]
    if int(g.min()) == int(g.max()):
        off = 0.0
    else:
        thr = otsu_threshold(g)
        lo, hi = g[g <= thr], g[g > thr]
        lo_m = lo.mean() if lo.size else hi.mean()
        hi_m = hi.mean() if hi.size else lo.mean()
        nearest = np.minimum(np.abs(g.astype(float) - lo_m), np.abs(g.astype(float) - hi_m))
        off = float((nearest > 40).mean())

    score = 0.5 * top4 + 0.5 * (1 - min(1.0, off / 0.2))
    coverage = float(p.fg.mean())
    if coverage < 0.005 or coverage > 0.995:
        score = min(score, 0.2)
    return float(np.clip(score, 0, 1))


# -------------------------------------------------------------------- tracing


def trace_svg(p: Prepared, invert: bool = False) -> str:
    fg = ~p.fg if invert else p.fg
    if not fg.any():
        raise NoShape("No logo shape was found in that image.")
    # potracer fills pixels that are False, so pass the inverted mask.
    paths = potrace.Bitmap(~fg).trace(turdsize=4, alphamax=1.0, opticurve=True, opttolerance=0.2)
    parts = []
    for curve in paths:
        start = curve.start_point
        d = [f"M{start.x:.2f},{start.y:.2f}"]
        for seg in curve.segments:
            if seg.is_corner:
                d.append(f"L{seg.c.x:.2f},{seg.c.y:.2f}L{seg.end_point.x:.2f},{seg.end_point.y:.2f}")
            else:
                d.append(f"C{seg.c1.x:.2f},{seg.c1.y:.2f} {seg.c2.x:.2f},{seg.c2.y:.2f} {seg.end_point.x:.2f},{seg.end_point.y:.2f}")
        d.append("Z")
        parts.append("".join(d))
    if not parts:
        raise NoShape("No logo shape was found in that image.")
    w, h = p.size
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
        f'<path fill-rule="evenodd" d="{" ".join(parts)}"/></svg>'
    )


# -------------------------------------------------------------------- ranking


def _analyze_candidate(candidate: dict) -> dict | None:
    try:
        p = prepare(fetch_image_bytes(candidate["url"]))
    except (UnsafeURL, FetchError, ImageError):
        return None
    score = flatness(p)
    return {
        "url": candidate["url"],
        "description": candidate.get("description", ""),
        "flat": score >= FLAT_THRESHOLD,
        "flat_score": round(score, 3),
        "width": p.original_size[0],
        "height": p.original_size[1],
    }


def rank_candidates(candidates: list[dict]) -> list[dict]:
    """Download, score and rank candidates best-first; candidates that can't be fetched or decoded are dropped."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        analyzed = list(pool.map(_analyze_candidate, candidates))
    kept = [(i, a) for i, a in enumerate(analyzed) if a]
    kept.sort(key=lambda t: (-t[1]["flat_score"], t[0]))
    return [a for _, a in kept]


def trace_url(url: str, invert: bool = False) -> dict:
    p = prepare(fetch_image_bytes(url))
    svg = trace_svg(p, invert)
    w, h = p.size
    return {"svg": svg, "width": w, "height": h, "flat": flatness(p) >= FLAT_THRESHOLD}
