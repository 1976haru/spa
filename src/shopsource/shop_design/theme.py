"""Builds a complete Shopify theme (folder or ZIP) from a design.

The theme is our own.  It works before any collection, page or menu exists in the shop:
category links search the shop until the matching collection has products.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from ..design_presets import contrast_ratio
from .content import LOOKS, promises, questions

FILES = Path(__file__).with_name("theme")
LOGO_FILE, HERO_FILE = "shop-logo", "shop-hero"
PICTURES = {".png", ".jpg", ".jpeg", ".webp"}


def _group(kind: str, name: str, sections: dict) -> dict:
    return {"type": kind, "name": name, "sections": sections, "order": list(sections)}


def _blocks(kind: str, rows: list[dict]) -> dict:
    blocks = {f"{kind}_{number}": {"type": kind, "settings": row} for number, row in enumerate(rows, 1)}
    return {"blocks": blocks, "block_order": list(blocks)}


def button_color(accent: str, ink: str) -> str:
    """White words sit on the accent colour, so an accent that is too light gives way to the text colour."""
    return accent if contrast_ratio(accent, "#FFFFFF") >= 4.5 else ink if contrast_ratio(ink, "#FFFFFF") >= 4.5 else "#1F2937"


def settings(design: dict) -> dict:
    heading, body, radius, _ = LOOKS[design["preset"]]
    colors = design["colors"]
    background, ink = colors["secondary"], colors["primary"]
    if contrast_ratio(background, ink) < 7:  # reading comes first; keep the hue only in buttons and tints
        background, ink = "#FFFFFF", "#1F2937"
    return {"color_background": background, "color_text": ink, "color_accent": button_color(colors["accent"], ink),
            "heading_font": heading, "body_font": body, "radius": radius, "hero_layout": design["layout"]}


def documents(design: dict, logo: str = "", hero: str = "") -> dict[str, dict]:
    """The JSON files that carry this shop's own words."""
    categories, promise_rows = design["categories"], promises(design)
    link = [{key: row[key] for key in ("title", "handle", "phrase")} for row in categories]
    tiles = [{key: row[key] for key in ("title", "handle", "phrase", "icon")} for row in categories]
    free = promise_rows[0]["title"]
    sections = {
        "hero": {"type": "hero", **_blocks("category", tiles), "settings": {
            "title": design["hero_title"], "text": design["hero_text"], "button": design["hero_button"], "note": free, "image_file": hero}},
        "promises": {"type": "promises", **_blocks("promise", promise_rows), "settings": {}},
        "categories": {"type": "category-grid", **_blocks("category", tiles), "settings": {"title": "Shop by category"}},
        "products": {"type": "featured-products", "settings": {"title": "New in the shop", "count": 8}},
        "story": {"type": "story", "settings": {"title": design["story_title"], "text": design["story"]}},
        "faq": {"type": "faq", **_blocks("question", [{"question": row["q"], "answer": row["a"]} for row in questions(design)]), "settings": {"title": "Good to know"}},
    }
    order = {"mosaic": ["hero", "promises", "products", "categories", "story", "faq"],
             "editorial": ["hero", "promises", "categories", "products", "story", "faq"],
             "banner": ["hero", "products", "promises", "categories", "story", "faq"]}[design["layout"]]
    facts = [{"icon": "local_shipping", "text": f"Ships in {design['handling']} business days, arrives {design['delivery']} business days later"},
             {"icon": "assignment_return", "text": f"{design['returns']}-day returns" if design["returns"] else "Damaged on arrival? We replace or refund it"},
             {"icon": "lock", "text": "Secure checkout by Shopify"}]
    return {
        "config/settings_data.json": {"current": settings(design)},
        "sections/header-group.json": _group("header", "Header", {
            "announcement": {"type": "announcement", "settings": {"text": free + " in the U.S."}},
            "header": {"type": "header", **_blocks("category", link[:4]), "settings": {"name": design["name"], "logo_file": logo}}}),
        "sections/footer-group.json": _group("footer", "Footer", {
            "footer": {"type": "footer", **_blocks("category", [{key: row[key] for key in ("title", "handle")} for row in categories]),
                       "settings": {"name": design["name"], "text": design["hero_text"], "email": design["email"]}}}),
        "templates/index.json": {"sections": {key: sections[key] for key in order}, "order": order},
        "templates/product.json": {"sections": {
            "main": {"type": "main-product", **_blocks("fact", facts), "settings": {"shipping": free}},
            "related": {"type": "related-products", "settings": {}}}, "order": ["main", "related"]},
        "templates/cart.json": {"sections": {"main": {"type": "main-cart", "settings": {"free_over": design["free_over"]}}}, "order": ["main"]},
    }


def _picture(path: str | Path | None, name: str) -> tuple[str, bytes] | None:
    if not path:
        return None
    file = Path(path)
    if file.suffix.lower() not in PICTURES or not file.is_file():
        return None
    return name + file.suffix.lower(), file.read_bytes()


def files(design: dict, logo: str | Path | None = None, hero: str | Path | None = None) -> dict[str, bytes]:
    """Every file of the theme by its path inside the theme."""
    result = {path.relative_to(FILES).as_posix(): path.read_bytes() for path in sorted(FILES.rglob("*")) if path.is_file()}
    pictures = [_picture(logo, LOGO_FILE), _picture(hero, HERO_FILE)]
    for picture in pictures:
        if picture:
            result["assets/" + picture[0]] = picture[1]
    names = [picture[0] if picture else "" for picture in pictures]
    for name, document in documents(design, *names).items():
        result[name] = json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8")
    return result


def write_folder(design: dict, folder: Path, **pictures) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    fresh = files(design, **pictures)
    for old in folder.rglob("*"):
        if old.is_file() and old.relative_to(folder).as_posix() not in fresh:
            old.unlink()
    for name, data in fresh.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return folder


def zip_bytes(design: dict, **pictures) -> bytes:
    box = io.BytesIO()
    with zipfile.ZipFile(box, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files(design, **pictures).items():
            archive.writestr(name, data)
    return box.getvalue()
