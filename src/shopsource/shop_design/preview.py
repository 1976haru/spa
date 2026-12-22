"""Draws the real theme files on this computer, with the shop's own goods or sample ones.

What the operator sees comes from the same Liquid files Shopify receives, not from a separate mock-up.
Only the parts of Liquid our theme uses are imitated.
"""
from __future__ import annotations

import base64
import json
import re
from functools import lru_cache
from html import escape
from pathlib import Path
from urllib.parse import quote

from .content import pages as shop_pages
from .theme import FILES, HERO_FILE, LOGO_FILE, documents, settings

SCREENS = {"index": "첫 화면", "collection": "상품 목록", "product": "상품 화면", "cart": "장바구니", "faq": "자주 묻는 질문", "contact": "문의하기"}
_TYPES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}
_FALLBACK = {"fraunces": "serif", "bitter": "serif", "cormorant": "serif", "playfair_display": "serif"}
_POLICIES = ("Privacy policy", "Refund policy", "Shipping policy", "Terms of service")


def _plain(text: str) -> str:
    """Swap Shopify-only tags for ordinary Liquid and HTML."""
    text = re.sub(r"\{%-?\s*schema\s*-?%\}.*?\{%-?\s*endschema\s*-?%\}", "", text, flags=re.S)
    text = re.sub(r"\{%-?\s*style\s*-?%\}", "<style>", text)
    text = re.sub(r"\{%-?\s*endstyle\s*-?%\}", "</style>", text)
    text = re.sub(r"\{%-?\s*sections '([\w-]+)'\s*-?%\}", lambda match: "{{ " + match.group(1).replace("-", "_") + " }}", text)
    text = re.sub(r"\{%-?\s*paginate .*?%\}", "{% assign paginate = no_pages %}", text)

    def form(match):
        # Adding to the cart shows the cart screen; the other forms do nothing here.
        doing = 'action="cart"' if match.group(1) == "product" else 'onsubmit="return false"'
        style = re.search(r"class: '([^']+)'", match.group(2))
        return "{% assign form = no_form %}<form " + doing + (f' class="{style.group(1)}"' if style else "") + ">"

    text = re.sub(r"\{%-?\s*form '(\w+)'(.*?)-?%\}", form, text)
    return re.sub(r"\{%-?\s*endform\s*-?%\}", "</form>", re.sub(r"\{%-?\s*endpaginate\s*-?%\}", "", text))


@lru_cache(maxsize=1)
def _environment():
    from liquid import DictLoader, Environment
    snippets = {path.stem: _plain(path.read_text(encoding="utf-8")) for path in (FILES / "snippets").glob("*.liquid")}
    env = Environment(loader=DictLoader(snippets))
    add = env.filters
    nothing = lambda context, value, *args, **more: ""
    same = lambda context, value, *args, **more: value or ""

    def image_tag(context, value, *args, **more):
        words = {"data_main": "data-main", "class": "class", "loading": "loading"}
        extra = "".join(f' {name}="{escape(str(more[key]))}"' for key, name in words.items() if key in more)
        return f'<img src="{escape(str(value))}" alt="{escape(str(more.get("alt") or ""))}"{extra}>'

    add.update(image_url=same, image_tag=image_tag, asset_url=same, stylesheet_tag=nothing, font_modify=same, font_face=nothing,
               structured_data=lambda context, value, *args, **more: "{}", payment_button=nothing, default_errors=nothing, default_pagination=nothing,
               money=lambda context, value, *args, **more: f"${(value or 0) / 100:,.2f}", json=lambda context, value, *args, **more: json.dumps(value),
               payment_type_svg_tag=nothing, time_tag=same, format_code=same)
    return env


@lru_cache(maxsize=128)
def _template(name: str):
    return _environment().parse(_plain((FILES / name).read_text(encoding="utf-8")), name=name)


def _font(handle: str) -> dict:
    name, _, weight = handle.rpartition("_n")
    family = " ".join(part.capitalize() for part in name.split("_")).replace("Dm ", "DM ")
    return {"family": f"'{family}'", "fallback_families": _FALLBACK.get(name, "sans-serif"), "weight": int(weight) * 100, "name": family}


def _icon_path(name: str) -> str:
    found = re.search(r"when '" + re.escape(name) + r"' -%\}\{%- assign d = '([^']+)'", (FILES / "snippets" / "icon.liquid").read_text(encoding="utf-8"))
    return found.group(1) if found else ""


def _sample_picture(icon: str, accent: str) -> str:
    drawing = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400"><rect width="400" height="400" fill="{accent}" opacity=".1"/>'
               f'<svg x="110" y="110" width="180" height="180" viewBox="0 -960 960 960"><path fill="{accent}" d="{_icon_path(icon)}"/></svg></svg>')
    return "data:image/svg+xml," + quote(drawing)


def _product(number: int, title: str, cents: int, images: list[str], description: str) -> dict:
    variant = {"id": number, "title": "Default Title", "price": cents, "compare_at_price": None, "available": True, "options": ["Default Title"]}
    return {"id": number, "title": title, "url": "product", "price": cents, "compare_at_price": None, "price_varies": False, "available": True,
            "featured_image": images[0] if images else None, "images": images, "description": description, "has_only_default_variant": True,
            "options_with_values": [], "variants": [variant], "selected_or_first_available_variant": variant, "object_type": "product"}


def _products(design: dict, goods: list[dict], accent: str) -> list[dict]:
    if goods:
        return [_product(number, row["title"], round(row["price"] * 100), row["images"],
                         "".join(f"<p>{escape(str(line))}</p>" for line in row.get("about") or [])) for number, row in enumerate(goods, 1)]
    prices = (2899, 3499, 4299, 2599, 5499, 3899)
    note = "<p>This is a sample. Your own products and photos will appear here.</p>"
    return [_product(number + 1, "Sample: " + row["title"], prices[number % len(prices)], [_sample_picture(row["icon"], accent)], note)
            for number, row in enumerate((design["categories"] * 8)[:8])]


def _data_uri(path: str | Path | None) -> str:
    file = Path(path) if path else None
    if not file or file.suffix.lower() not in _TYPES or not file.is_file():
        return ""
    return f"data:image/{_TYPES[file.suffix.lower()]};base64," + base64.b64encode(file.read_bytes()).decode("ascii")


def render(design: dict, screen: str = "index", goods: list[dict] | None = None, logo: str | Path | None = None, hero: str | Path | None = None) -> str:
    """One screen of the shop as a complete HTML page."""
    if screen not in SCREENS:
        screen = "index"
    look = settings(design)
    look["heading_font"], look["body_font"] = _font(look["heading_font"]), _font(look["body_font"])
    products = _products(design, goods or [], look["color_accent"])
    parts = documents(design, _data_uri(logo) and LOGO_FILE, _data_uri(hero) and HERO_FILE)
    pictures = {LOGO_FILE: _data_uri(logo), HERO_FILE: _data_uri(hero)}

    def collection(title, handle, rows):
        return {"title": title, "handle": handle, "url": "collection", "products": rows, "products_count": len(rows), "featured_image": None, "description": "",
                "filters": [], "sort_by": "", "default_sort_by": "best-selling",
                "sort_options": [{"value": value, "name": name} for value, name in (
                    ("best-selling", "Best selling"), ("price-ascending", "Price, low to high"), ("price-descending", "Price, high to low"), ("created-descending", "Newest"))]}

    collections = {"all": collection("Shop all", "all", products)}
    for row in design["categories"]:
        matching = [product for product in products if row["phrase"] in product["title"].lower()] if goods else []
        collections[row["handle"]] = {**collection(row["title"], row["handle"], matching), "products_count": len(matching) or 1}
    made = {row["handle"]: {"title": row["title"], "handle": row["handle"], "content": row["body"],
                            "url": row["handle"] if row["handle"] in SCREENS else "faq"} for row in shop_pages(design)}
    lines = [{"product": product, "variant": product["variants"][0], "url": "product", "image": product["featured_image"], "quantity": 1,
              "final_price": product["price"], "final_line_price": product["price"], "url_to_remove": "cart"} for product in products[:2]]
    total = sum(line["final_line_price"] for line in lines)
    name = design["name"]
    world = {
        "settings": look, "shop": {"name": name, "url": "index", "policies": [{"title": title, "url": "faq"} for title in _POLICIES], "enabled_payment_types": []},
        "request": {"locale": {"iso_code": "en"}}, "page_title": name, "canonical_url": "", "content_for_header": "",
        "routes": {"root_url": "index", "all_products_collection_url": "collection", "search_url": "collection", "cart_url": "cart", "product_recommendations_url": ""},
        "collections": collections, "collection": collections["all"], "pages": made, "page": made.get(screen, made["faq"]), "product": products[0],
        "cart": {"item_count": len(lines) if screen == "cart" else 0, "items": lines, "total_price": total},
        "recommendations": {"performed": True, "products_count": 4, "products": products[1:5]},
        "no_form": {"posted_successfully?": False, "errors": None}, "no_pages": {"next": None}}

    def section(kind: str, given: dict) -> str:
        shown = {key: pictures.get(value, value) if key.endswith("_file") else value for key, value in given.get("settings", {}).items()}
        blocks = [given["blocks"][key] for key in given.get("block_order", [])]
        return _template(f"sections/{kind}.liquid").render({**world, "section": {"id": kind, "settings": shown, "blocks": blocks}})

    def group(document: dict) -> str:
        return "".join(section(document["sections"][key]["type"], document["sections"][key]) for key in document["order"])

    template = {"faq": "templates/page.json", "contact": "templates/page.contact.json"}.get(screen, f"templates/{screen}.json")
    document = parts.get(template) or json.loads((FILES / template).read_text(encoding="utf-8"))
    html = _template("layout/theme.liquid").render({**world, "content_for_layout": group(document), "header_group": group(parts["sections/header-group.json"]),
                                                    "footer_group": group(parts["sections/footer-group.json"])})
    fonts = "&".join("family=" + quote(font["name"]) + ":wght@" + weights for font, weights in (
        (look["heading_font"], str(look["heading_font"]["weight"])), (look["body_font"], "400;600;700")))
    style = f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?{fonts}&display=swap"><style>{(FILES / "assets/theme.css").read_text(encoding="utf-8")}</style>'
    script = f'<script>{(FILES / "assets/theme.js").read_text(encoding="utf-8")}</script>'
    html = re.sub(r'<script src="theme\.js".*?</script>', "", html)
    return html.replace("</head>", style + "</head>").replace("</body>", script + "</body>")
