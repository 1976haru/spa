"""Handing products to Spark Desktop and reading what Spark collected."""
import csv
import json

import pytest

from shopsource import paths
from shopsource.autopilot import EMPTY, UPLOAD_NEEDED, Autopilot
from shopsource.connectors import spark_link
from shopsource.db import connect, init_db
from shopsource.niche_templates import build_profile
from shopsource.db import upsert_store
from shopsource.pricing import DEFAULT_POLICIES, compute_price, estimate_profit, save_policy
from shopsource.sourcing.mapping import keepa_to_canonical, spark_quantity


@pytest.fixture
def world(tmp_path, monkeypatch):
    db, root = tmp_path / "spark.sqlite3", tmp_path / "spark"
    init_db(db)
    root.mkdir()
    monkeypatch.setattr(paths, "STORE_DIR", tmp_path / "stores")
    monkeypatch.setattr(spark_link, "EXPORT_DIR", tmp_path / "exports")
    monkeypatch.setattr("shopsource.brand_automation.EXPORT_DIR", tmp_path / "exports")
    profile = build_profile("car", 0, "101")
    upsert_store(profile, db)
    return db, root, profile, Autopilot(db, package_root=tmp_path / "packages", datasets_root=root)


def spark_folder(root, name, profile, count, quantity=5):
    folder = root / name
    folder.mkdir()
    (folder / "__metadata__.json").write_text("{}", encoding="utf-8")
    word = profile["sourcing"]["recipes"][0]["keyword"]
    for number in range(1, count + 1):
        item = {"asin": f"B{number:09d}", "title": f"{word} number {number}", "brand": "Maker", "price": 40.0, "quantity": quantity,
                "url": f"https://www.amazon.com/dp/B{number:09d}", "images": [{"hiRes": "https://m.media-amazon.com/a.jpg"}],
                "category": "Home", "tags": [], "overview": [], "aboutThis": [], "options": {}, "rating": 4.6, "reviewCount": 300,
                "_sourceUrl": "", "_listPage": 1, "_collectedAt": 1797000000000}
        (folder / f"{number:09d}.json").write_text(json.dumps(item), encoding="utf-8")
    return folder


def drain(pilot):
    for _ in range(50):
        if not pilot.tick():
            break


def test_round_trip_without_the_browser_extension(world):
    db, root, profile, pilot = world
    folder = spark_folder(root, "spark-made-1", profile, 4)
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    assert [(row["name"], row["count"], row["ours"]) for row in spark_link.spark_folders(root, db)] == [("spark-made-1", 4, False)]
    assert spark_link.bring_in("spark-made-1", "101", datasets_root=root, db=db) == {"read": 4, "fit": 4, "again": False}
    assert spark_link.bring_in("spark-made-1", "101", datasets_root=root, db=db)["again"] is True
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    save_policy(db=db)
    run = pilot.start(["101"], products_per_shop=30, copy_to_spark=True, collect=False)
    drain(pilot)
    row = pilot.summary(run["run_id"])["shops"][0]
    assert row["status"] == UPLOAD_NEEDED and row["product_count"] == 4 and "재고" not in row["message"]
    assert row["dataset_id"].endswith("_4") and profile["store_name"].split()[0] in row["dataset_id"]
    assert len(list((root / row["dataset_id"]).iterdir())) == 4
    assert {item["name"]: item["ours"] for item in spark_link.spark_folders(root, db)} == {"spark-made-1": False, row["dataset_id"]: True}


def test_missing_stock_is_told(world):
    db, root, profile, pilot = world
    spark_link.bring_in(spark_folder(root, "s", profile, 2, None).name, "101", datasets_root=root, db=db)
    run = pilot.start(["101"], products_per_shop=5, copy_to_spark=True, collect=False)
    drain(pilot)
    assert "2개는 재고를 확인하지 못해" in pilot.summary(run["run_id"])["shops"][0]["message"]


def test_nothing_collected_ends_instead_of_waiting(world):
    _db, _root, _profile, pilot = world
    run = pilot.start(["101"], products_per_shop=5, collect=False)
    drain(pilot)
    assert pilot.summary(run["run_id"])["shops"][0]["status"] == EMPTY


@pytest.mark.parametrize("name", ["..", "../x", "missing", ""])
def test_only_folders_inside_spark_are_read(world, name):
    db, root, _profile, _pilot = world
    with pytest.raises(ValueError):
        spark_link.bring_in(name, "101", datasets_root=root, db=db)


def test_sourcing_list_is_what_spark_reads(world):
    db, _root, profile, _pilot = world
    path = spark_link.sourcing_list("101", 15, db)
    text = path.read_text(encoding="utf-8")
    rows = list(csv.reader(text.splitlines()))
    assert rows[0] == ["category", "link", "max"] and len(rows) == 1 + len(profile["sourcing"]["recipes"])
    assert '"' not in text and all(len(row) == 3 and row[1].startswith("https://www.amazon.com/s?k=") and row[2] == "15" for row in rows[1:])
    with pytest.raises(ValueError):
        spark_link.sourcing_list("101", 0, db)


@pytest.mark.parametrize("cheapest", [0, 15])
@pytest.mark.parametrize("change", [{}, {"margin_percent": 35}, {"min_profit": 0, "extra_cost": 3}])
def test_spark_numbers_never_earn_less(change, cheapest):
    policy = {**DEFAULT_POLICIES["USD"], **change}
    row = spark_link.spark_price_numbers(policy, cheapest)
    for cost in (value for value in (5, 12.5, 30, 80, 250) if value >= cheapest):
        price = cost * (1 + row["percent"] / 100) + row["flat"]
        assert estimate_profit(cost, price, policy) >= policy["min_profit"] - 0.01
        assert price >= compute_price(cost, policy) - 1


def test_quantity_needs_evidence():
    assert spark_quantity({"quantity": None}) is None
    assert spark_quantity({"quantity": None, "sourceAvailability": "IN_STOCK"}) == 1
    assert spark_quantity({"quantity": 7, "sourceAvailability": "OUT_OF_STOCK"}) == 0
    base = {"asin": "B000000001", "title": "x", "packageQuantity": 12}
    assert keepa_to_canonical(base)["quantity"] == 0
    assert keepa_to_canonical({**base, "stats": {"current": [1999] * 20}})["quantity"] == 1
