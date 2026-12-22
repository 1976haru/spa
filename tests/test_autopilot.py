from __future__ import annotations

import csv
import json
import uuid
from pathlib import Path

import pytest

from shopsource import autopilot as autopilot_module
from shopsource import paths
from shopsource.autopilot import (COLLECTING, DONE, EMPTY, FAILED, NEEDS_USER, QUEUED, SHOPIFY_DRAFT,
                                  UPLOAD_NEEDED, Autopilot)
from shopsource.capture.batch import BatchSourcingService
from shopsource.capture.campaign import CampaignService
from shopsource.capture.service import CaptureService
from shopsource.db import connect, init_db, upsert_store
from shopsource.niche_templates import NICHES, angle_keys, build_profile, create_shops
from shopsource.pricing import save_policy


@pytest.fixture
def tmp_path():
    path = Path.cwd() / "exports" / ".test_scratch" / uuid.uuid4().hex
    path.mkdir(parents=True, exist_ok=False)
    return path


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "auto.sqlite3"
    init_db(db)
    monkeypatch.setattr(paths, "STORE_DIR", tmp_path / "stores")
    monkeypatch.setattr("shopsource.brand_automation.EXPORT_DIR", tmp_path / "exports")
    return db, Autopilot(db, package_root=tmp_path / "packages", datasets_root=tmp_path / "spark")


def asin_of(number: int) -> str:
    return f"B{number:09d}"


def product(number: int, title: str, price: float = 40.0) -> dict:
    asin = asin_of(number)
    return {"asin": asin, "title": title, "url": f"https://www.amazon.com/dp/{asin}", "price": price,
            "currency": "USD", "brand": "Maker", "images": ["https://m.media-amazon.com/a.jpg"],
            "rating": 4.5, "reviewCount": 200, "about": ["Sturdy"], "category": "Home"}


def add_product(db, number: int, title: str, price: float = 40.0) -> None:
    raw = json.dumps(product(number, title, price))
    with connect(db) as con:
        con.execute("""INSERT INTO products(asin,source,source_kind,title,brand,price,raw_json,first_seen_at,last_seen_at)
            VALUES(?,?,?,?,?,?,?,?,?)""", (asin_of(number), "amazon", "SPARK_STORAGE", title, "Maker", price, raw, "now", "now"))


def shop_with_products(db, store_id: str, niche: str, first: int, count: int, angle: int = 0) -> str:
    profile = build_profile(niche, angle, store_id)
    upsert_store(profile, db)
    keyword = profile["sourcing"]["recipes"][0]["keyword"]
    for number in range(first, first + count):
        add_product(db, number, f"Acme {keyword} number {number}")
    return store_id


def drain(pilot: Autopilot, limit: int = 2000) -> int:
    steps = 0
    while pilot.tick():
        steps += 1
        assert steps < limit
    return steps


def shops(pilot, run_id):
    return {row["store_id"]: row for row in pilot.summary(run_id)["shops"]}


def test_spark_route_builds_packages_and_waits_for_the_operator(world, tmp_path):
    db, pilot = world
    save_policy(db=db)
    (tmp_path / "spark").mkdir()
    shop_with_products(db, "101", "car", 1, 6)
    run = pilot.start(["101"], products_per_shop=5, copy_to_spark=True)
    drain(pilot)
    row = shops(pilot, run["run_id"])["101"]
    assert row["status"] == UPLOAD_NEEDED and row["product_count"] == 5
    folder = Path(row["folder"])
    assert len(list(folder.glob("*.json"))) == 5 and len(list(folder.iterdir())) == 5
    assert len(list((tmp_path / "spark" / row["dataset_id"]).glob("*.json"))) == 5
    guide = next(folder.parent.parent.rglob("*.prices.csv"))
    lines = list(csv.reader(guide.open(encoding="utf-8-sig")))
    assert len(lines) == 6 and float(lines[1][3]) > 40 and float(lines[1][4]) >= 5
    assert pilot.summary(run["run_id"])["status"] == "FINISHED"
    assert pilot.mark_uploaded(run["run_id"]) == 1
    assert shops(pilot, run["run_id"])["101"]["status"] == DONE


def test_missing_spark_program_still_leaves_a_usable_folder(world):
    db, pilot = world
    shop_with_products(db, "101", "car", 1, 3)
    run = pilot.start(["101"], products_per_shop=3, copy_to_spark=True)
    drain(pilot)
    row = shops(pilot, run["run_id"])["101"]
    assert row["status"] == UPLOAD_NEEDED and not row["dataset_id"] and Path(row["folder"]).is_dir()


def test_products_are_not_sent_twice_or_shared_between_shops(world):
    db, pilot = world
    shop_with_products(db, "101", "car", 1, 4)
    upsert_store(build_profile("car", 0, "102"), db)
    run = pilot.start(["101", "102"], products_per_shop=2)
    drain(pilot)
    with connect(db) as con:
        rows = con.execute("SELECT store_id,asin FROM autopilot_shipments").fetchall()
    assert len(rows) == 4 and len({row["asin"] for row in rows}) == 4
    pilot.discard_package(run["run_id"], "101")
    with connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM autopilot_shipments").fetchone()[0] == 2


def test_one_broken_shop_does_not_stop_the_others(world, monkeypatch):
    db, pilot = world
    for index, niche in enumerate(("car", "garage", "bathroom")):
        shop_with_products(db, f"10{index}", niche, 1 + index * 10, 2)
    original = autopilot_module.classify_store
    monkeypatch.setattr(autopilot_module, "classify_store",
                        lambda store_id, db: (_ for _ in ()).throw(ValueError("bad profile")) if store_id == "101" else original(store_id, db))
    run = pilot.start(["100", "101", "102"], products_per_shop=2)
    drain(pilot)
    states = {key: row["status"] for key, row in shops(pilot, run["run_id"]).items()}
    assert states == {"100": UPLOAD_NEEDED, "101": FAILED, "102": UPLOAD_NEEDED}
    monkeypatch.setattr(autopilot_module, "classify_store", original)
    pilot.retry(run["run_id"], "101")
    drain(pilot)
    assert shops(pilot, run["run_id"])["101"]["status"] == UPLOAD_NEEDED


def test_temporary_error_is_retried_later_and_then_given_up(world, monkeypatch):
    db, pilot = world
    shop_with_products(db, "101", "car", 1, 2)
    monkeypatch.setattr(autopilot_module, "classify_store", lambda *_: (_ for _ in ()).throw(RuntimeError("timeout")))
    run = pilot.start(["101"], products_per_shop=2)
    assert pilot.tick() is True
    assert shops(pilot, run["run_id"])["101"]["status"] == QUEUED
    assert pilot.tick() is False  # waits instead of hammering
    for _ in range(2):
        with connect(db) as con:
            con.execute("UPDATE autopilot_shops SET retry_after=NULL")
        pilot.tick()
    assert shops(pilot, run["run_id"])["101"]["status"] == FAILED


def test_hundred_and_twenty_shops_finish_and_survive_a_restart(world, tmp_path, monkeypatch):
    db, pilot = world
    monkeypatch.setattr(Autopilot, "_prepare_design", lambda *_: None)  # covered by the other tests, slow here
    created = create_shops(120, db=db)
    assert len({row["store_id"] for row in created}) == 120 == len({row["store_name"] for row in created})
    with pytest.raises(ValueError):
        create_shops(1, db=db)
    for index, profile in enumerate(created):
        # Each angle keeps its own words, so another shop of the same niche does not take them.
        for offset in range(2):
            add_product(db, index * 2 + offset + 1, f"Acme {profile['sourcing']['recipes'][offset]['keyword']} pro")
    run = pilot.start([row["store_id"] for row in created], products_per_shop=1)
    for _ in range(40):
        pilot.tick()
    restarted = Autopilot(db, package_root=tmp_path / "packages")
    assert 0 < restarted.summary(run["run_id"])["progress"] < 1
    drain(restarted)
    result = restarted.summary(run["run_id"])
    assert result["counts"] == {UPLOAD_NEEDED: 120} and result["products"] == 120


def collect_everything(db, pilot, run_id, pages: int = 1, found: int = 60):
    """Play the browser extension: search pages first, then one product page at a time."""
    capture, campaigns, batches = CaptureService(db), CampaignService(db), BatchSourcingService(db)
    campaign_id = pilot.next_dispatch()["campaign_id"]
    assert campaign_id and pilot.next_dispatch()["campaign_id"] is None  # not handed out twice in a row
    campaign = campaigns.action(campaign_id, "RESUME")
    serial = int(uuid.uuid4().int % 10**6) * 100
    for page in range(pages):
        step = campaigns.next_search(campaign_id)
        if not step:
            break
        phrase = step["keyword"]
        items = [{"asin": asin_of(serial + page * found + i), "title": f"Acme {step['keyword']} {i}", "price": 42, "images": []}
                 for i in range(found)]
        run = capture.capture_search({"store_id": campaign["store_id"], "keyword": step["keyword"],
                                      "search_url": step["url"], "products": items, "page_number": 1})
        campaign = campaigns.record_search_capture(campaign_id, run["run_id"], None, True)
    batch_id = campaign["batch_run_id"]
    while item := batches.next_item(batch_id):
        number = int(item["asin"][1:])
        capture.capture_detail({"store_id": campaign["store_id"], "batch_run_id": batch_id,
                                "product": product(number, f"Acme {phrase} {number}", 42)})
        with connect(db) as con:  # skip the real four second pause
            con.execute("UPDATE browser_batch_runs SET checkpoint_json='{}' WHERE run_id=?", (batch_id,))
    return campaign_id


def test_collection_moves_from_shop_to_shop_by_itself(world):
    db, pilot = world
    for store_id, niche in (("101", "car"), ("102", "kitchen")):
        upsert_store(build_profile(niche, 0, store_id), db)
    run = pilot.start(["101", "102"], products_per_shop=5)
    seen = []
    for _ in range(2):
        drain(pilot)
        states = [row["status"] for row in shops(pilot, run["run_id"]).values()]
        assert states.count(COLLECTING) == 1  # one shop reads Amazon at a time
        assert pilot.summary(run["run_id"])["estimated_minutes"] > 0
        seen.append(collect_everything(db, pilot, run["run_id"]))
    drain(pilot)
    assert len(set(seen)) == 2
    assert {row["status"] for row in shops(pilot, run["run_id"]).values()} == {UPLOAD_NEEDED}
    assert pilot.next_dispatch() == {"campaign_id": None}


def test_fewer_results_than_hoped_still_finishes(world):
    db, pilot = world
    upsert_store(build_profile("car", 0, "101"), db)
    run = pilot.start(["101"], products_per_shop=30)
    drain(pilot)
    collect_everything(db, pilot, run["run_id"], pages=50, found=1)
    drain(pilot)
    row = shops(pilot, run["run_id"])["101"]
    assert row["status"] == UPLOAD_NEEDED and 0 < row["product_count"] < 30
    with connect(db) as con:  # only the shop's own search phrases go to Amazon
        used = {item[0] for item in con.execute("SELECT keyword FROM sourcing_campaign_keywords")}
    assert used == set(NICHES["car"][4][0][2].split("|"))


def test_amazon_confirmation_page_waits_for_a_person(world):
    db, pilot = world
    upsert_store(build_profile("car", 0, "101"), db)
    shop_with_products(db, "102", "kitchen", 1, 3)
    run = pilot.start(["101", "102"], products_per_shop=3)
    pilot.tick()
    campaign_id = pilot.next_dispatch()["campaign_id"]
    CampaignService(db).record_extension_event(campaign_id, "SEARCH_CAPTCHA", {})
    drain(pilot)
    rows = shops(pilot, run["run_id"])
    assert rows["101"]["status"] == NEEDS_USER and rows["102"]["status"] == UPLOAD_NEEDED
    assert pilot.next_dispatch() == {"campaign_id": None}
    pilot.amazon_check_done(run["run_id"])
    assert pilot.next_dispatch() == {"campaign_id": campaign_id}


def test_search_phrase_without_results_is_skipped(world):
    db, pilot = world
    upsert_store(build_profile("car", 0, "101"), db)
    run = pilot.start(["101"], products_per_shop=3)
    pilot.tick()
    campaign_id = pilot.next_dispatch()["campaign_id"]
    service = CampaignService(db)
    first = service.next_search(campaign_id)["keyword"]
    for _ in range(3):
        service.record_extension_event(campaign_id, "SEARCH_RESULTS_NOT_READY", {})
    assert pilot.tick() is True
    assert service.next_search(campaign_id)["keyword"] != first
    while shops(pilot, run["run_id"])["101"]["status"] == COLLECTING:
        for _ in range(3):
            service.record_extension_event(campaign_id, "SEARCH_RESULTS_NOT_READY", {})
        pilot.tick()
    drain(pilot)
    assert shops(pilot, run["run_id"])["101"]["status"] == EMPTY


def test_pause_resume_and_cancel(world):
    db, pilot = world
    upsert_store(build_profile("car", 0, "101"), db)
    run_id = pilot.start(["101"], products_per_shop=3)["run_id"]
    pilot.tick()
    assert pilot.pause(run_id)["status"] == "PAUSED"
    assert pilot.tick() is False and pilot.next_dispatch() == {"campaign_id": None}
    with pytest.raises(ValueError):
        pilot.start(["101"])
    pilot.resume(run_id)
    assert pilot.next_dispatch()["campaign_id"]
    assert pilot.cancel(run_id)["status"] == "CANCELLED"
    assert pilot.start(["101"])["status"] == "RUNNING"


class FakePublisher:
    calls: list = []

    def __init__(self, db=None):
        self.db = db

    def preview(self, store_id, *, publish_status, master_product_ids):
        self.calls.append((store_id, publish_status, tuple(master_product_ids)))
        with connect(self.db) as con:
            con.execute("""INSERT INTO shopify_product_sync_runs(run_id,store_id,status,checkpoint,input_hash,counts_json,created_at,updated_at)
                VALUES('PSR_x',?,'PREVIEW',0,'h','{}','now','now')""", (store_id,))
            for index, product_id in enumerate(master_product_ids):
                con.execute("""INSERT INTO shopify_product_sync_items(run_id,master_product_id,source_id,action,status,payload_json,error)
                    VALUES('PSR_x',?,'x','CREATE',?,'{}','')""", (product_id, "FAILED" if index == 0 else "SYNCED"))
        return {"run_id": "PSR_x", "input_hash": "h"}

    def sync(self, run_id, *, confirmed, expected_input_hash):
        assert confirmed and expected_input_hash == "h"
        return {"status": "COMPLETE_WITH_WARNINGS"}


def test_shopify_route_needs_consent_and_a_price_rule_and_only_drafts(world):
    from shopsource.shopify_products import _install_schema
    db, _pilot = world
    _install_schema(db)
    pilot = Autopilot(db, publisher_factory=FakePublisher)
    shop_with_products(db, "101", "car", 1, 3)
    with pytest.raises(PermissionError):
        pilot.start(["101"], route=SHOPIFY_DRAFT)
    with pytest.raises(ValueError):
        pilot.start(["101"], route=SHOPIFY_DRAFT, upload_confirmed=True)
    save_policy(db=db)
    run = pilot.start(["101"], route=SHOPIFY_DRAFT, upload_confirmed=True, products_per_shop=3)
    drain(pilot)
    row = shops(pilot, run["run_id"])["101"]
    assert row["status"] == DONE and row["product_count"] == 2 and "1개는 올리지 못했습니다" in row["message"]
    assert FakePublisher.calls[-1][1] == "DRAFT"


def test_bridge_files_captures_under_the_shop_that_queued_them(world, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from shopsource.capture.bridge import install_capture_routes
    db, pilot = world
    upsert_store(build_profile("car", 0, "101"), db)
    upsert_store(build_profile("kitchen", 0, "102"), db)
    service = CaptureService(db)
    headers = {"x-shopsource-pairing": service.create_pairing_code()}
    app = FastAPI()
    install_capture_routes(app, service)
    client = TestClient(app)
    assert client.get("/api/capture/autopilot/next").status_code == 401
    pilot.start(["102"], products_per_shop=3)
    pilot.tick()
    campaign_id = client.get("/api/capture/autopilot/next", headers=headers).json()["campaign_id"]
    step = CampaignService(db).next_search(campaign_id)
    answer = client.post("/api/capture/search-results", headers=headers, json={
        "store_id": "101", "campaign_id": campaign_id, "keyword": step["keyword"], "search_url": step["url"],
        "products": [{"asin": asin_of(7), "title": "Acme pantry organizer", "images": []}], "exhausted": True})
    assert answer.status_code == 200, answer.text
    with connect(db) as con:
        assert con.execute("SELECT store_id FROM browser_capture_runs").fetchone()[0] == "102"


def test_niche_catalogue_is_complete():
    assert len(angle_keys()) == 120 and len({name for row in NICHES.values() for name, _, _ in row[4]}) == 120
    assert all(len(words.split("|")) == 5 for row in NICHES.values() for _, _, words in row[4])


def test_new_shops_never_take_the_number_of_an_existing_profile_file(world):
    db, _pilot = world
    paths.STORE_DIR.mkdir(parents=True, exist_ok=True)
    (paths.STORE_DIR / "001_reference.json").write_text('{"store_id": "001"}', encoding="utf-8")
    assert [row["store_id"] for row in create_shops(2, db=db)] == ["002", "003"]
