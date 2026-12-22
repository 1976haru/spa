"""Making the first product: every step hands its result to the next, without any account."""
from datetime import date

import pytest

from shopsource.db import init_db
from shopsource.trade import course, maker, store
from shopsource.trade.rules import STOP

MALLS = ("smartstore", "coupang", "shopee", "health", "beauty", "farm", "danggeun")


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "make.sqlite3"
    init_db(path)
    return path


@pytest.mark.parametrize("mall", MALLS)
def test_a_beginner_reaches_a_saved_product_in_every_mall(db, mall):
    assert course.progress(mall, db)["now"].path == f"/make/{mall}"
    idea = maker.ideas(mall)[0]
    maker.pick(mall, idea["name"], idea["words"], db)
    seen = maker.market(mall, [{"price": price, "reviews": 50, "worry": "냄새가 나요"} for price in (15000, 19000, 25000)], db)
    assert seen["state"]["price"] == 19000 and "냄새" in seen["state"]["worries"]
    state = maker.money(mall, 6000, 3000, 19000, 10, False, db=db)
    names = maker.names(mall, {**state, "capacity": "3pcs"})
    maker.keep(mall, db, name=names[0], capacity="3pcs", step="page")
    page = maker.draft_page(mall, maker.load(mall, db))
    assert "3pcs" in page and not any(row.level == STOP for row in maker.page_findings(mall, page))
    if mall != "shopee":
        assert "“냄새가 나요”라는" in page
    maker.keep(mall, db, page=page)
    goods = store.get_goods(maker.finish(mall, db), db)
    assert goods["cost"] == 6000 and goods["description"] == page and goods["kind"] == maker.KIND_OF.get(mall, store.GENERAL)
    assert (goods["extra"]["name_en"] == names[0]) if mall == "shopee" else (goods["name"] == names[0] and goods["price"] == 19000)
    assert course.progress(mall, db)["now"].path != f"/make/{mall}"
    assert maker.missing(mall, maker.load(mall, db), {}, db)  # a photo and stock are still needed


def test_saving_again_keeps_facts_filled_in_later(db):
    maker.pick("farm", "감귤", ["감귤 산지직송"], db)
    maker.money("farm", 9000, 3000, 25000, 10, False, db=db)
    maker.keep("farm", db, name="감귤 5kg", page="글")
    goods_id = maker.finish("farm", db)
    store.save_goods({"stock": 7, "extra": {"origin": "국내산 제주", "maker": "농장"}}, goods_id, db)
    maker.keep("farm", db, name="제주 감귤 5kg")
    assert maker.finish("farm", db) == goods_id
    goods = store.get_goods(goods_id, db)
    assert goods["name"] == "제주 감귤 5kg" and goods["stock"] == 7 and goods["extra"]["origin"] == "국내산 제주" and goods["extra"]["maker"] == "농장"
    maker.again("farm", db)
    assert maker.load("farm", db)["idea"] == "" and len(store.list_goods(db=db)) == 1


def test_practice_numbers_and_losses_are_never_saved(db):
    maker.pick("coupang", "바구니", [], db)
    with pytest.raises(ValueError, match="손해"):
        maker.money("coupang", 9000, 3000, 10000, 10, True, db=db)
    maker.money("coupang", 9000, 3000, 19900, 10, True, True, db)
    maker.keep("coupang", db, name="바구니")
    with pytest.raises(ValueError, match="연습"):
        maker.finish("coupang", db)
    assert not store.list_goods(db=db)


def test_the_suggested_price_leaves_enough():
    state = {"cost": 9000, "ship": 3000, "fee": 11, "vat": True, "price": 14000}
    result = maker.count(state)
    assert result["verdict"] != "good"
    assert maker.count({**state, "price": result["need"]})["share"] >= maker.GOOD_SHARE > maker.count({**state, "price": result["need"] - 1000})["share"]


def test_forbidden_goods_words_are_refused(db):
    with pytest.raises(ValueError):
        maker.pick("health", "당뇨병 치료 즙", [], db)
    with pytest.raises(ValueError):
        maker.pick("beauty", " ", [], db)


@pytest.mark.parametrize("month", range(1, 13))
def test_the_season_always_offers_something(month):
    rows = maker.ideas("farm", date(2027, month, 1))
    assert len(rows) >= 3 and all(row["words"] and "예약" not in row["name"] for row in rows)


def test_every_idea_passes_our_own_checks(db):
    for mall in MALLS:
        for row in maker.ideas(mall):
            maker.pick(mall, row["name"], row["words"], db)


def test_changing_the_product_clears_old_results(db):
    maker.pick("smartstore", "가", ["가"], db)
    maker.money("smartstore", 1000, 0, 9900, 5, True, db=db)
    assert maker.pick("smartstore", "가", ["나"], db)["cost"] == 1000
    assert maker.pick("smartstore", "다", [], db)["cost"] is None


def test_every_screen_has_exactly_one_page():
    """A second registration would silently replace a mall's page with one that knows no mall."""
    from shopsource.ui import v2

    seen = []

    class Pages:
        def page(self, path):
            return lambda function: seen.append((path, function))

    screen = object.__new__(v2.OperatorUI)
    screen.ui = Pages()
    screen._register_pages()
    assert len(seen) == len({path for path, _function in seen}) == len(v2.NAV_ITEMS)
    assert dict(seen)["/mall/{key}"] == screen._mall_page and dict(seen)["/make/{key}"] == screen._make_page


def test_draft_and_goods_list_follow_each_other(db):
    maker.pick("smartstore", "바구니", ["옷 바구니"], db)
    maker.money("smartstore", 6000, 3000, 19000, 6, True, db=db)
    maker.keep("smartstore", db, name="옷 바구니", page=maker.draft_page("smartstore", maker.load("smartstore", db)))
    goods_id = maker.finish("smartstore", db)
    assert any("비어 있는 곳" in line for line in maker.missing("smartstore", maker.load("smartstore", db), {}, db))
    maker.keep("smartstore", db, name="접이식 옷 바구니", step="page")  # a newer step is saved
    assert maker.follow("smartstore", db)["changed"] is False and store.get_goods(goods_id, db)["name"] == "접이식 옷 바구니"
    store.save_goods({"description": "[당일발송] 다 채운 글", "price": 21000}, goods_id, db)  # an edit elsewhere is read back
    state = maker.follow("smartstore", db)
    assert state["page"] == "[당일발송] 다 채운 글" and state["price"] == 21000
    assert not any("비어 있는 곳" in line for line in maker.missing("smartstore", state, {}, db))


def test_every_blank_of_the_draft_is_known_to_the_check(db):
    import re

    from shopsource.trade.rules import PAGE_BLANKS
    for mall in ("smartstore", "farm", "shopee"):
        maker.pick(mall, "가", ["a"], db)
        maker.keep(mall, db, worries="- 작아요")
        assert set(re.findall(r"\[[^\]]+\]", maker.draft_page(mall, maker.load(mall, db)))) <= set(PAGE_BLANKS)


def test_connecting_without_keys_says_what_to_type(db, monkeypatch):
    from shopsource.trade import service
    trade = service.Trade(db)
    monkeypatch.setattr(trade, "_keys", lambda channel: None)
    with pytest.raises(service.MallError, match="빈칸"):
        trade.connect("coupang", "", " ", {})
    assert not trade.settings("coupang").get("connected")
