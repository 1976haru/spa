"""Keeps each shop's design and sends it to Shopify."""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from ..db import connect, get_store, init_db, utc_now
from ..paths import EXPORT_DIR
from ..pricing import get_policy, resolve_price
from . import cli, content, preview, theme

SCHEMA = """
CREATE TABLE IF NOT EXISTS shop_designs (
    store_id TEXT PRIMARY KEY,
    design_json TEXT NOT NULL,
    logo_path TEXT NOT NULL DEFAULT '',
    hero_path TEXT NOT NULL DEFAULT '',
    theme_id TEXT NOT NULL DEFAULT '',
    theme_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
"""
PICTURES = {"logo": "logo_path", "hero": "hero_path"}
MAX_PICTURE = 10 * 1024 * 1024


def _folder() -> Path:
    return EXPORT_DIR / "shop_design"


def _row(store_id: str, db=None) -> dict:
    init_db(db)
    with connect(db) as con:
        con.executescript(SCHEMA)
        row = con.execute("SELECT * FROM shop_designs WHERE store_id=?", (store_id,)).fetchone()
    return dict(row) if row else {}


def _write(store_id: str, db=None, **values) -> None:
    current = {"design_json": "{}", "logo_path": "", "hero_path": "", "theme_id": "", "theme_json": "{}", **_row(store_id, db), **values,
               "store_id": store_id, "updated_at": utc_now()}
    with connect(db) as con:
        con.execute("""INSERT INTO shop_designs(store_id,design_json,logo_path,hero_path,theme_id,theme_json,updated_at)
            VALUES(:store_id,:design_json,:logo_path,:hero_path,:theme_id,:theme_json,:updated_at)
            ON CONFLICT(store_id) DO UPDATE SET design_json=excluded.design_json,logo_path=excluded.logo_path,hero_path=excluded.hero_path,
            theme_id=excluded.theme_id,theme_json=excluded.theme_json,updated_at=excluded.updated_at""", current)


def load(store_id: str, db=None) -> dict:
    """The saved design, or a complete first draft from the shop's field."""
    base, row = content.draft(get_store(store_id, db)), _row(store_id, db)
    return {"design": content.clean(json.loads(row.get("design_json") or "{}"), base), "saved": bool(row.get("design_json", "{}") != "{}"),
            "logo": row.get("logo_path", ""), "hero": row.get("hero_path", ""), "theme": json.loads(row.get("theme_json") or "{}")}


def save(store_id: str, values: dict, db=None) -> dict:
    state = load(store_id, db)
    design = content.clean({**state["design"], **values}, content.draft(get_store(store_id, db)))
    _write(store_id, db, design_json=json.dumps(design, ensure_ascii=False))
    return design


def reset(store_id: str, db=None) -> None:
    """Back to the first draft; pictures and the uploaded theme stay."""
    _write(store_id, db, design_json="{}")


def save_picture(store_id: str, kind: str, data: bytes, name: str, db=None) -> Path:
    from io import BytesIO

    from PIL import Image, UnidentifiedImageError
    if kind not in PICTURES:
        raise ValueError("로고나 큰 사진만 넣을 수 있습니다.")
    suffix = Path(name).suffix.lower()
    if suffix not in theme.PICTURES or len(data) > MAX_PICTURE:
        raise ValueError("10MB보다 작은 PNG, JPG, WEBP 사진을 골라 주세요.")
    try:
        Image.open(BytesIO(data)).verify()
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise ValueError("사진 파일을 열지 못했습니다. 다른 사진을 골라 주세요.") from None
    folder = _folder() / re.sub(r"[^A-Za-z0-9_-]", "_", store_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{kind}_{datetime.now():%Y%m%d%H%M%S%f}{suffix}"
    path.write_bytes(data)
    _write(store_id, db, **{PICTURES[kind]: str(path)})
    return path


def drop_picture(store_id: str, kind: str, db=None) -> None:
    _write(store_id, db, **{PICTURES[kind]: ""})


def goods(store_id: str, limit: int = 8, db=None) -> list[dict]:
    """Products already chosen for this shop, with its own selling prices."""
    init_db(db)
    with connect(db) as con:
        rows = con.execute("""SELECT p.title,p.price,p.currency,p.images_json,p.about_json,p.raw_json FROM products p
            JOIN store_product_decisions d ON d.product_id=p.id AND d.store_id=? WHERE p.archived=0 AND d.final_status='PRIMARY' AND p.price>0
            ORDER BY d.fit_score DESC,p.review_count DESC,p.id LIMIT ?""", (store_id, limit)).fetchall()
    policy, result = get_policy(store_id, db=db), []
    for row in rows:
        images = [image if isinstance(image, str) else next((image[key] for key in ("hiRes", "large", "main", "thumb") if image.get(key)), "")
                  for image in json.loads(row["images_json"] or "[]") if isinstance(image, (str, dict))]
        price = resolve_price(json.loads(row["raw_json"] or "{}"), row["price"], policy, row["currency"])
        result.append({"title": row["title"], "price": price or row["price"], "images": [url for url in images if str(url).startswith("https://")],
                       "about": json.loads(row["about_json"] or "[]")[:6]})
    return result


def show(store_id: str, screen: str = "index", db=None) -> str:
    state = load(store_id, db)
    return preview.render(state["design"], screen, goods(store_id, db=db), state["logo"], state["hero"])


def make_zip(store_id: str, db=None) -> Path:
    """The theme file the operator uploads by hand when not using the sign-in."""
    state = load(store_id, db)
    name = re.sub(r"[^A-Za-z0-9]+", "-", state["design"]["name"]).strip("-").lower() or "shop"
    path = _folder() / f"{name}-theme-{datetime.now():%m%d-%H%M%S}.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(theme.zip_bytes(state["design"], logo=state["logo"], hero=state["hero"]))
    return path


# ---- sending to Shopify ----------------------------------------------------------------------------------------

_FIND_PAGE = "query FindPage($q: String!) { pages(first: 5, query: $q) { nodes { id handle } } }"
_MAKE_PAGE = "mutation MakePage($page: PageCreateInput!) { pageCreate(page: $page) { page { id handle } userErrors { message } } }"
_FIND_COLLECTIONS = "query FindCollections($q: String!) { collections(first: 50, query: $q) { nodes { id handle } } }"
_PUBLICATIONS = "query Channels { publications(first: 50) { nodes { id name } } }"


def connect_shop(store_id: str, address: str, db=None) -> bool:
    """Remember the address and check the sign-in; True when everything can be sent."""
    from ..shopify_collections import SHOPIFY_CLI, save_connection
    domain = cli.shop_domain(address)
    alive = cli.sessions().get(domain, False)
    if alive:
        cli.themes(domain)
        save_connection(store_id, domain, auth_mode=SHOPIFY_CLI, db=db)
    return alive


def send(store_id: str, step=lambda text: None, db=None) -> dict:
    """Theme, needed pages and categories.  Things that already exist in the shop are left as they are."""
    from ..shopify_collections import get_connection
    connection = get_connection(store_id, db=db)
    if not connection:
        raise cli.LoginNeeded()
    domain, state = connection["shop_domain"], load(store_id, db)
    design, notes = state["design"], []
    step("디자인을 올리는 중입니다. 1~2분 걸립니다.")
    folder = theme.write_folder(design, _folder() / re.sub(r"[^A-Za-z0-9_-]", "_", store_id) / "theme", logo=state["logo"], hero=state["hero"])
    try:
        made = cli.push_theme(domain, folder, design["name"])
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    _write(store_id, db, theme_id=made["id"], theme_json=json.dumps({**made, "domain": domain, "sent_at": utc_now()}, ensure_ascii=False))
    from ..shopify_collections import SHOPIFY_API_VERSION
    ask = lambda query, values=None: cli.execute(domain, query, values, SHOPIFY_API_VERSION)
    step("필요한 페이지를 만드는 중입니다.")
    pages = _each(content.pages(design), lambda page: _page(ask, page), notes)
    step("상품 분류를 만드는 중입니다.")
    categories = _each(design["categories"], lambda row: _category(ask, row), notes)
    return {"theme": made, "pages": pages, "categories": categories, "notes": notes}


def _each(rows, function, notes: list[str]) -> int:
    done = 0
    for row in rows:
        try:
            done += bool(function(row))
        except Exception as exc:  # noqa: BLE001 - one refused page must not lose the rest
            notes.append(f"{row['title']}: {exc}")
    return done


def _page(ask, page: dict) -> bool:
    found = ask(_FIND_PAGE, {"q": "handle:" + page["handle"]})["pages"]["nodes"]
    if any(row["handle"] == page["handle"] for row in found):
        return False
    values = {"title": page["title"], "handle": page["handle"], "body": page["body"], "isPublished": True}
    if page["template"]:
        values["templateSuffix"] = page["template"]
    _checked(ask(_MAKE_PAGE, {"page": values})["pageCreate"])
    return True


def _category(ask, row: dict) -> bool:
    from ..shopify_collections import CREATE_MUTATION, PUBLISH_MUTATION, condition_source
    found = ask(_FIND_COLLECTIONS, {"q": "handle:" + row["handle"]})["collections"]["nodes"]
    if any(item["handle"] == row["handle"] for item in found):
        return False
    source = condition_source([{"field": "TITLE", "relation": "CONTAINS", "value": row["phrase"]}])
    made = _checked(ask(CREATE_MUTATION, {"collection": {"title": row["title"], "handle": row["handle"],
                                                       "sources": [{"source": {"title": row["title"], "inclusion": source}}]}})["collectionCreate"])
    shops = [item["id"] for item in ask(_PUBLICATIONS)["publications"]["nodes"] if "online store" in item["name"].lower()]
    if shops:
        _checked(ask(PUBLISH_MUTATION, {"id": made["collection"]["id"], "input": [{"publicationId": shops[0]}]})["publishablePublish"])
    return True


def _checked(reply: dict) -> dict:
    if reply.get("userErrors"):
        raise RuntimeError("; ".join(str(row.get("message")) for row in reply["userErrors"]))
    return reply


def publish(store_id: str, db=None) -> None:
    """Make the uploaded design the one visitors see."""
    made = load(store_id, db)["theme"]
    if not made.get("id"):
        raise ValueError("먼저 디자인을 샵에 보내 주세요.")
    cli.publish_theme(made["domain"], made["id"])
    _write(store_id, db, theme_json=json.dumps({**made, "live_at": utc_now()}, ensure_ascii=False))
