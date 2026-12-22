"""Shop design: the theme files, the preview, and sending them with a stand-in for Shopify."""
import io
import json
import re
import zipfile

import pytest

from shopsource import paths
from shopsource.db import init_db
from shopsource.niche_templates import NICHES, available_angles, create_shop
from shopsource.shop_design import cli, content, preview, service, theme
from shopsource.shopify_collections import get_connection, get_shopify_token


@pytest.fixture
def shop(tmp_path, monkeypatch):
    db = tmp_path / "design.sqlite3"
    init_db(db)
    monkeypatch.setattr(paths, "STORE_DIR", tmp_path / "stores")
    monkeypatch.setattr(service, "_folder", lambda: tmp_path / "out")
    profile = create_shop("kitchen", 0, name="Calm Kitchen", db=db)
    return db, profile["store_id"]


def test_one_chosen_shop_is_made_once(shop):
    db, store_id = shop
    assert ("kitchen", 0) not in available_angles(db=db)
    with pytest.raises(ValueError, match="이미"):
        create_shop("kitchen", 0, db=db)
    with pytest.raises(ValueError):
        create_shop("kitchen", 99, db=db)
    assert service.load(store_id, db)["design"]["name"] == "Calm Kitchen"


@pytest.mark.parametrize("niche", list(NICHES))
def test_every_field_draws_every_screen(niche, tmp_path, monkeypatch):
    db = tmp_path / "all.sqlite3"
    init_db(db)
    monkeypatch.setattr(paths, "STORE_DIR", tmp_path / "stores")
    store_id = create_shop(niche, 1, db=db)["store_id"]
    for screen in preview.SCREENS:
        html = service.show(store_id, screen, db)
        assert "<main" in html and "Liquid error" not in html and "{{" not in html and "{%" not in html


def test_changes_are_kept_shown_and_checked(shop):
    db, store_id = shop
    service.save(store_id, {"hero_title": "Cook & <b>relax</b>", "free_over": 0, "returns": 14,
                            "categories": [{"title": "Pan Racks", "phrase": "pan rack"}]}, db)
    html = service.show(store_id, "index", db)
    assert "Cook &amp; brelax" in html and "<b>relax" not in html and "Pan Racks" in html
    design = service.load(store_id, db)["design"]
    assert design["categories"][0]["handle"] == "pan-racks" and design["returns"] == 14
    assert "14" in next(page["body"] for page in content.pages(design) if page["handle"] == "returns")
    service.save(store_id, {"colors": {**design["colors"], "accent": "red;}"}}, db)
    assert service.load(store_id, db)["design"]["colors"] == design["colors"]
    for wrong in ({"delivery": "soon"}, {"email": "nobody"}):
        with pytest.raises(ValueError):
            service.save(store_id, wrong, db)
    service.reset(store_id, db)
    assert service.load(store_id, db)["design"]["returns"] == 30


def test_zip_is_a_whole_theme(shop):
    db, store_id = shop
    data = zipfile.ZipFile(io.BytesIO(service.make_zip(store_id, db).read_bytes()))
    names = set(data.namelist())
    assert {"layout/theme.liquid", "config/settings_schema.json", "templates/index.json", "templates/product.json",
            "templates/collection.json", "templates/cart.json", "templates/404.json", "locales/en.default.json"} <= names
    for name in names:
        if name.endswith(".json"):
            json.loads(data.read(name))
    for name in names:
        if name.startswith("templates/") and name.endswith(".json"):
            for section in json.loads(data.read(name))["sections"].values():
                assert f"sections/{section['type']}.liquid" in names


def test_pictures_must_be_pictures(shop):
    db, store_id = shop
    with pytest.raises(ValueError):
        service.save_picture(store_id, "logo", b"<svg onload=alert(1)>", "logo.svg", db)


class FakeShop:
    """Answers like the Shopify CLI wrapper."""
    def __init__(self):
        self.pages, self.collections, self.pushed, self.live = {"contact": "old"}, {}, [], None

    def push_theme(self, domain, folder, name):
        assert (folder / "layout" / "theme.liquid").is_file()
        self.pushed.append(name)
        return {"id": "42", "name": name, "preview": "https://x.myshopify.com/?preview_theme_id=42", "editor": "https://admin.shopify.com/store/x/themes/42/editor"}

    def execute(self, domain, query, variables=None, version=""):
        variables = variables or {}
        handle = str(variables.get("q", "")).removeprefix("handle:")
        if "pages(" in query:
            return {"pages": {"nodes": [{"id": "p", "handle": handle}] if handle in self.pages else []}}
        if "pageCreate" in query:
            page = variables["page"]
            if page["handle"] == "faq":
                return {"pageCreate": {"page": None, "userErrors": [{"message": "refused"}]}}
            self.pages[page["handle"]] = page["body"]
            return {"pageCreate": {"page": {"id": "p"}, "userErrors": []}}
        if "collections(" in query:
            return {"collections": {"nodes": [{"id": "c", "handle": handle}] if handle in self.collections else []}}
        if "collectionCreate" in query:
            self.collections[variables["collection"]["handle"]] = variables["collection"]
            return {"collectionCreate": {"collection": {"id": "c"}, "userErrors": []}}
        if "publications" in query:
            return {"publications": {"nodes": [{"id": "o", "name": "Online Store"}]}}
        return {"publishablePublish": {"userErrors": []}}


def test_sending_keeps_what_is_there_and_reports_refusals(shop, monkeypatch):
    db, store_id = shop
    fake = FakeShop()
    monkeypatch.setattr(cli, "sessions", lambda: {"x.myshopify.com": True, "old.myshopify.com": False})
    monkeypatch.setattr(cli, "themes", lambda domain: [])
    monkeypatch.setattr(cli, "push_theme", fake.push_theme)
    monkeypatch.setattr(cli, "execute", fake.execute)
    monkeypatch.setattr(cli, "publish_theme", lambda domain, theme_id: setattr(fake, "live", (domain, theme_id)))
    with pytest.raises(cli.LoginNeeded):
        service.send(store_id, db=db)
    assert service.connect_shop(store_id, "old", db) is False and get_connection(store_id, db=db) is None
    assert service.connect_shop(store_id, "https://admin.shopify.com/store/x/products", db) is True
    assert isinstance(get_shopify_token(store_id, db=db)[0], cli.CliToken)
    done = service.send(store_id, db=db)
    assert fake.pages["contact"] == "old" and done["pages"] == len(fake.pages) - 1
    assert len(done["notes"]) == 1 and "refused" in done["notes"][0]
    assert done["categories"] == len(fake.collections) == len(service.load(store_id, db)["design"]["categories"])
    assert service.send(store_id, db=db)["categories"] == 0 and len(fake.pushed) == 2
    service.publish(store_id, db)
    assert fake.live == ("x.myshopify.com", "42") and service.load(store_id, db)["theme"]["live_at"]


def test_cli_answers_are_read_between_progress_lines():
    text = '{"type":"progress","n":1}\nhello {"theme":{"id":5}}\n'
    assert cli._json(text) == {"theme": {"id": 5}}


@pytest.mark.parametrize("text", ["my-shop", "my-shop.myshopify.com", "https://my-shop.myshopify.com/admin", "https://admin.shopify.com/store/my-shop/themes"])
def test_shop_addresses(text):
    assert cli.shop_domain(text) == "my-shop.myshopify.com"


@pytest.mark.parametrize("text", ["", "a b & calc", "https://example.com/shop"])
def test_wrong_shop_addresses(text):
    with pytest.raises(ValueError):
        cli.shop_domain(text)


def test_text_stays_readable_on_any_color():
    design = content.draft({"store_name": "X", "niche_key": "kitchen", "niche_angle": 0, "category": "Kitchen"})
    design["colors"] = {"primary": "#FFFFFF", "secondary": "#FFFFFF", "accent": "#FFFF00"}

    def light(color):
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        parts = [p / 12.92 if p <= .03928 else ((p + .055) / 1.055) ** 2.4 for p in parts]
        return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]

    row = {key: value for key, value in theme.settings(design).items() if isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", value)}
    text, ground = row["color_text"], row["color_background"]
    high, low = sorted((light(text), light(ground)), reverse=True)
    assert (high + .05) / (low + .05) >= 4.5
