"""Token Factory (OpenAI-compatible) calls: describe an image, write/fix/edit CadQuery scripts, critique renders."""
import base64
import json
import os
import re
import threading

from openai import OpenAI

from .config import TOKEN_FACTORY_BASE_URL, require_env

CADQUERY_RULES = """You write CadQuery (Python) scripts that produce a single 3D-printable solid.

Rules:
- Start with `import cadquery as cq`. Only `cadquery`, `math`, `itertools`, `functools`, `typing`, `collections`, `enum` and `dataclasses` may be imported. No file, network or OS access, no exporting: the host exports the model.
- Put every key dimension in millimetres as a named constant at the top, one per line, in exactly this form:
  NAME = 40.0  # param min=10 max=120 unit=mm
  Use UPPER_CASE names and plain numbers (no expressions) on those lines. Derive everything else from them.
- The final object must be assigned to a variable named `result` (a cq.Workplane holding one solid).
- Design for FDM printing: a flat base or one stable orientation, walls of at least 1.2 mm, avoid features thinner than 0.8 mm, avoid large unsupported overhangs, keep it one connected solid.
- Prefer simple, robust operations (box, cylinder, extrude, cut, union, fillet with small radii). Wrap risky fillets/chamfers sparingly; a model that builds beats a fancy one that fails.
- Reply with ONLY one ```python code block. No explanation."""

DESCRIBE_SYSTEM = """You analyze a reference image (and/or a text request) of an object someone wants to 3D print, and describe it so a CAD programmer can model it.
Return ONLY a JSON object with these keys:
- "object": short name
- "is_flat_logo": true if it is a flat 2D logo/badge/silhouette better extruded than modeled
- "organic": true if it is mostly organic/freeform (animal, face, plant) and will only be approximated
- "shapes": list of primary solid shapes with approximate relative proportions and positions
- "features": list of holes, slots, fillets, text, patterns, symmetry
- "proportions": width:depth:height ratio as numbers
- "print_notes": anything that affects printing (overhangs, thin parts, suggested orientation)"""


class ModelOutputTruncated(RuntimeError):
    pass


def _client() -> OpenAI:
    return OpenAI(api_key=require_env("NEBIUS_API_KEY"), base_url=TOKEN_FACTORY_BASE_URL)


def extract_code(text: str) -> str:
    m = re.search(r"```(?:python)?\s*\n(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip() + "\n"


def extract_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("Model did not return JSON.")
    return json.loads(m.group(0))


def _image_part(data: bytes, mime: str) -> dict:
    b64 = base64.b64encode(data).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


CLASSIFY_SYSTEM = """You help a 3D-printing search tool. For each numbered web page (title, URL, snippet) decide what it is:
- "model": the page of one specific downloadable or purchasable 3D-printable model (an STL, STEP or 3MF file).
- "collection": a page on a 3D-model site or marketplace that lists many downloadable models for the search (a search, tag or category page).
Exclude everything else: blog posts and articles, news, social media, videos, forum threads, software or hardware product pages, and shops selling finished physical products.
Return ONLY JSON: {"models": [numbers], "collections": [numbers]}"""


class TokenFactory:
    def __init__(self, client: OpenAI | None = None, vision_model: str | None = None, code_model: str | None = None):
        self._client_override = client
        self._vision_model = vision_model
        self._code_model = code_model
        self._local = threading.local()

    def pop_usage(self) -> dict | None:
        """Token usage of the most recent call made on this thread."""
        usage = getattr(self._local, "usage", None)
        self._local.usage = None
        return usage

    @property
    def client(self) -> OpenAI:
        return self._client_override or _client()

    @property
    def vision_model(self) -> str:
        return self._vision_model or require_env("NEBIUS_VISION_MODEL")

    @property
    def code_model(self) -> str:
        return self._code_model or require_env("NEBIUS_CODE_MODEL")

    def _chat(self, model: str, system: str, user_content, temperature: float = 0.2) -> str:
        # Reasoning models spend most of the budget thinking; the API default (8192) often leaves nothing for the answer.
        resp = self.client.chat.completions.create(
            model=model,
            temperature=temperature,
            max_tokens=int(os.environ.get("NEBIUS_MAX_TOKENS", "32000")),
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user_content}],
        )
        usage = getattr(resp, "usage", None)
        self._local.usage = (
            {"prompt": usage.prompt_tokens, "completion": usage.completion_tokens, "total": usage.total_tokens}
            if usage else None
        )
        choice = resp.choices[0]
        if choice.finish_reason == "length":
            raise ModelOutputTruncated(
                f"{model} ran out of tokens before finishing its answer. "
                "Raise NEBIUS_MAX_TOKENS or choose a model that reasons less."
            )
        return choice.message.content or ""

    def list_models(self) -> list[str]:
        return sorted(m.id for m in self.client.models.list())

    def describe(self, prompt: str, height_mm: float, image: bytes | None = None, mime: str = "image/png") -> dict:
        text = f"Overall height of the real object: {height_mm:g} mm.\nRequest: {prompt or 'Model the object in the image.'}"
        content: list = [{"type": "text", "text": text}]
        if image:
            content.append(_image_part(image, mime))
        return extract_json(self._chat(self.vision_model, DESCRIBE_SYSTEM, content))

    def classify_pages(self, pages: list[dict]) -> dict[int, str]:
        """Map 0-based page index to "model" or "collection" for pages worth showing; everything else is omitted."""
        lines = [f"{i + 1}. {p['title']}\n   {p['url']}\n   {p['snippet'][:200]}" for i, p in enumerate(pages)]
        data = extract_json(self._chat(self.code_model, CLASSIFY_SYSTEM, "\n".join(lines), temperature=0))
        out: dict[int, str] = {}
        for key, kind in (("collections", "collection"), ("models", "model")):
            for n in data.get(key, []):
                if isinstance(n, (int, float)) and 1 <= int(n) <= len(pages):
                    out[int(n) - 1] = kind
        return out

    def write_script(self, description: dict, height_mm: float) -> str:
        user = (
            f"Model this object for 3D printing. Overall height must be {height_mm:g} mm.\n"
            f"Description:\n{json.dumps(description, indent=2)}"
        )
        return extract_code(self._chat(self.code_model, CADQUERY_RULES, user))

    def fix_script(self, script: str, error: str, extra: str = "") -> str:
        user = f"This script failed.\n\nScript:\n```python\n{script}\n```\n\nError:\n{error}\n\nReturn the corrected full script."
        return extract_code(self._chat(self.code_model, CADQUERY_RULES + extra, user))

    def edit_script(self, script: str, instruction: str, extra: str = "") -> str:
        user = (
            f"Here is the current CadQuery script:\n```python\n{script}\n```\n\n"
            f"Change request: {instruction}\n\nReturn the full updated script, keeping the parameter-line convention."
        )
        return extract_code(self._chat(self.code_model, CADQUERY_RULES + extra, user))

    def critique(self, reference: bytes | None, mime: str, renders: list[bytes], description: dict, script: str, dims_mm: tuple | None = None) -> dict:
        system = (
            "You compare renders of a generated 3D model against the original request. "
            'Return ONLY JSON: {"good_enough": bool, "differences": [short strings, most important first]}. '
            "Judge shape, proportions and missing/extra features, not rendering style. "
            "Proportions matter most: compare the model's width:depth:height ratio with the reference and say which dimension is too large or too small, "
            "and roughly by how much (for example 'width should be about 25% smaller'). Only return good_enough=true if the proportions match."
        )
        measured = (
            f"\nThe generated model's bounding box is {dims_mm[0]:.0f} x {dims_mm[1]:.0f} x {dims_mm[2]:.0f} mm (width x depth x height)."
            if dims_mm else ""
        )
        content: list = [{"type": "text", "text": f"Intended object:\n{json.dumps(description)}{measured}\n\nThe first image is the reference; the rest are renders (two isometric views from opposite corners, then front, side, top)."}]
        if reference:
            content.append(_image_part(reference, mime))
        else:
            content[0]["text"] = content[0]["text"].replace("The first image is the reference; the rest are", "Images are")
        content.extend(_image_part(r, "image/png") for r in renders)
        return extract_json(self._chat(self.vision_model, system, content))

    def revise_from_critique(self, script: str, differences: list[str], extra: str = "") -> str:
        notes = "\n".join(f"- {d}" for d in differences)
        user = f"Current script:\n```python\n{script}\n```\n\nA reviewer compared the render to the reference and found:\n{notes}\n\nReturn the full improved script."
        return extract_code(self._chat(self.code_model, CADQUERY_RULES + extra, user))
