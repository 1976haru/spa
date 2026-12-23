from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from shopsource.channels import CHANNELS, add_mall
from shopsource.pricing import channel_scope, save_policy
from shopsource.trade import course, store, workshop
from shopsource.trade.detail import facts
from shopsource.trade.rules import STOP, blocked, goods_findings


@pytest.fixture
def db():
    root = Path.cwd() / "exports" / ".test_scratch" / uuid.uuid4().hex
    root.mkdir(parents=True)
    course.install(root / "course.sqlite3")
    return root / "course.sqlite3"


def test_every_mall_has_a_course_or_the_brokerage_road_and_every_tool_exists(db):
    for key, channel in CHANNELS.items():
        assert course.weeks(key) or channel.desk == "BROKER"
        steps = [step for week in course.weeks(key) for step in week.steps]
        assert len({step.key for step in steps}) == len(steps)
        assert all(not step.tool or step.tool in workshop.TOOLS for step in steps)
        assert channel.on_street is False or key == "qoo10" or course.SEEN[key]
    assert course.weeks(add_mall(name="새 강의몰", db=db)["key"]) [0].steps[0].key == "make"
    assert set(course.BROKER_TOOLS) <= set(workshop.TOOLS)


def test_steps_tick_themselves_and_the_operator_has_the_last_word(db):
    before = course.progress("smartstore", db)
    assert before["done"] == 0 and before["now"].key == "make"
    store.cache_set("settings:seller", {"mail_order_no": "제2026-1호"}, db)
    save_policy({"currency": "KRW"}, store_id=channel_scope("smartstore"), db=db)
    state = course.progress("smartstore", db)
    assert state["done"] == 2 and state["now"].key == "make"
    course.mark("smartstore", "price", False, db)
    course.mark("smartstore", "connect", True, db)
    course.mark("smartstore", "connect", True, db)
    state = course.progress("smartstore", db)
    assert state["done"] == 2 and state["now"].key == "make"
    assert course.progress("coupang", db)["done"] == 1  # the papers are shared, the ticks are not
    with pytest.raises(ValueError):
        course.mark("smartstore", "nope", True, db)


def test_words_are_read_from_a_naver_table_or_typed_lines():
    split = [["연관키워드", "월간검색수", "", "경쟁정도"], ["", "PC", "모바일", ""], ["항균 도마", "1,900", "2,300", "중간"], ["쪽 도마", "< 10", "90", "낮음"]]
    words = workshop.read_words(split)
    assert [(item.word, item.volume) for item in words] == [("항균 도마", 4200), ("쪽 도마", 95)]
    typed = workshop.words_from_text("항균 도마, 4,100, 12000\n도마, 45000, 900000\n항균도마, 1, 1")
    assert [(item.word, item.volume, item.rivals) for item in typed] == [("항균 도마", 4100, 12000), ("도마", 45000, 900000)]
    with pytest.raises(ValueError):
        workshop.words_from_text(" \n")


def test_good_words_come_first_and_risky_ones_are_kept_with_the_reason():
    words = [workshop.Word("도마", 45_000), workshop.Word("이유식 도마", 2_000, 8_000), workshop.Word("큰회사 도마", 3_000), workshop.Word("쪽도마", 90)]
    rows = workshop.judge_words(words, leave_out="큰회사")
    assert rows[0]["word"] == "이유식 도마" and rows[0]["ok"]
    assert rows[-1]["word"] == "큰회사 도마" and "빼기로 한" in rows[-1]["verdict"] and len(rows) == 4
    health = workshop.judge_words([workshop.Word("당뇨에 좋은 홍삼", 5_000), workshop.Word("홍삼 스틱", 5_000)], store.HEALTH)
    assert [row["ok"] for row in health] == [True, False]


@pytest.mark.parametrize("mall", list(workshop.NAME_RULES))
def test_names_fit_the_mall_repeat_nothing_and_drop_sales_talk(mall):
    words = ["항균 도마", "이유식 도마", "칼집 안나는 도마", "아주 긴 설명이 붙은 주방 도마 세트 추천 상품"]
    names = workshop.make_names(mall, brand="예시상표", words=words, details="무료배송 특가★ 양면 식기세척기", capacity="3종 세트")
    assert names and len(names) == len(set(names))
    for name in names:
        assert len(name) <= workshop.NAME_RULES[mall]["most"] and name.endswith("3종 세트") and "특가" not in name and "★" not in name
        assert not workshop.name_findings(mall, name)
    assert len(workshop.make_tags(mall, [f"도마 {number}" for number in range(40)])) == workshop.NAME_RULES[mall]["tags"]
    with pytest.raises(ValueError):
        workshop.make_names(mall, words=["★"])


def test_the_request_holds_only_known_facts_and_the_answer_is_checked():
    goods = {"name": "수분 크림", "kind": store.BEAUTY, "description": "", "extra": {"capacity": "50ml"}}
    text = workshop.ask_ai("page", goods, "smartstore", worries="- 끈적여요")
    assert "50ml" in text and "끈적여요" in text and "원산지:" not in text and "지어내지" in text and "아토피" in text
    assert "영어" in workshop.ask_ai("video", {**goods, "kind": store.GENERAL}, "shopee")
    assert any(item.level == STOP for item in workshop.answer_findings("피부 재생을 돕습니다", store.BEAUTY))
    assert workshop.answer_findings("미백에 도움", store.BEAUTY) and not workshop.answer_findings("미백에 도움", store.BEAUTY, True)
    assert not workshop.answer_findings("촉촉하게 발립니다.", store.BEAUTY)
    with pytest.raises(ValueError):
        workshop.ask_ai("poem", goods)


def test_rivals_adverts_and_results_give_one_clear_answer():
    rows = [{"price": 10_000, "reviews": 50, "worry": "냄새"}, {"price": 12_000, "reviews": 3_000}, {"price": 20_000, "reviews": 10}, {"price": None}]
    result = workshop.compare(30_000, rows)
    assert result["middle"] == 12_000 and "많이 비쌉니다" in result["lines"][1] and result["worries"] == "- 냄새"
    with pytest.raises(ValueError):
        workshop.compare(1, rows[:2])
    plan = workshop.ad_plan(20_000, 5_000, 100, 4, 50_000)
    assert (plan["per_sale"], plan["left_after"], plan["most_click"], plan["needed_return"], plan["result"]) == (2_500, 2_500, 200, 400, 50_000)
    with pytest.raises(ValueError):
        workshop.ad_plan(20_000, 0, 100, 4, 50_000)
    places = [workshop.diagnose(*numbers)["place"] for numbers in ((10, 1, 0), (5_000, 10, 0), (5_000, 90, 0), (5_000, 200, 1), (5_000, 500, 20, 5), (5_000, 500, 20))]
    assert len(set(places)) == 6 and places[-1] == "잘 가고 있습니다"
    assert all(tool in {"", *workshop.TOOLS} for _, tool in workshop.diagnose(5_000, 200, 1)["todo"])
    with pytest.raises(ValueError):
        workshop.diagnose(10, 20, 1)


def test_letters_and_calendar():
    for kind in workshop.ASK_KINDS:
        assert "1. " in workshop.supplier_letter(kind, {"name": "예시상점"}, "상품") and "[" not in workshop.supplier_letter(kind, {"name": "예시상점"}, "상품")
    assert "무른" in workshop.replies("farm", store.FARM)[0][0] and workshop.replies("shopify")[0][1].startswith("Hi")
    assert [row["month"] for row in workshop.season(12)] == [12, 1, 2]


def test_cosmetics_need_their_label_and_stay_out_of_unverified_uploads(db):
    save_policy({"currency": "KRW"}, store_id=channel_scope("coupang"), db=db)
    save_policy({"currency": "KRW"}, store_id=channel_scope("smartstore"), db=db)
    extra = {"origin": "국내산", "maker": "제조사", "capacity": "50ml", "expiry": "제조일부터 24개월", "ingredients": "정제수", "cosmetic_seller": "판매회사"}
    goods = store.get_goods(store.save_goods({"name": "수분 크림", "kind": store.BEAUTY, "cost": 9_000, "stock": 5, "images": ["https://img.test/1.jpg"], "extra": extra}, db=db), db)
    assert not blocked(goods_findings(goods, "coupang", {"mail_order_no": "1"}, db))
    assert "직접 올려" in blocked(goods_findings(goods, "smartstore", {}, db))
    assert "책임판매업자" in blocked(goods_findings({**goods, "extra": {**extra, "cosmetic_seller": ""}}, "coupang", {}, db))
    labels = dict(facts(goods))
    assert labels["전성분"] == "정제수" and labels["화장품책임판매업자"] == "판매회사" and "사용기한" in labels
    assert course.progress("beauty", db)["weeks"][0]["steps"][0]["done"]
