from __future__ import annotations

import io
import json
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest

pytest.importorskip("openpyxl")
from openpyxl import Workbook  # noqa: E402

from shopsource.trade import broker, growth, starter  # noqa: E402
from shopsource.trade.broker import COMPANY, GENERAL_TAX, INFLUENCER, MINE, PERSON, SIMPLE_TAX, STOP, THEIRS  # noqa: E402
from shopsource.trade.guides import GUIDES, in_order  # noqa: E402
from shopsource.ui.hub import next_step  # noqa: E402

TODAY = date.today()


@pytest.fixture
def db():
    root = Path.cwd() / "exports" / ".test_scratch" / uuid.uuid4().hex
    root.mkdir(parents=True)
    broker.install(root / "broker.sqlite3")
    return root / "broker.sqlite3"


def day(offset):
    return (TODAY + timedelta(days=offset)).isoformat()


def setup(db, tax=PERSON, **terms):
    company = broker.save_partner({"role": COMPANY, "name": "포근상사", "category": "육아"}, db=db)
    person = broker.save_partner({"role": INFLUENCER, "name": "하늘맘", "link": "https://www.instagram.com/sky_mom/?hl=ko", "category": "육아",
                                  "followers": "1.2만", "reactions": 360, "tax_type": tax}, db=db)
    offer = broker.save_offer({"company_id": company, "name": "아기 담요", "category": "육아", "mode": THEIRS, "normal_price": 40000, "price": 30000,
                               "commission_percent": 30, "influencer_percent": 20, "points": "순면 100%\n- 세탁기 사용", **terms}, db=db)
    return company, person, offer


def agreed(db, start=-5, end=-1, **values):
    company, person, offer = setup(db, **values)
    deal = broker.start_deal(offer, person, db)
    broker.save_deal(deal, {"start_on": day(start), "end_on": day(end), "checks": list(broker.CHECKS)}, db)
    broker.agree(deal, db, today=TODAY + timedelta(days=min(start, 0)))
    return company, person, offer, deal


def table(headings, *rows):
    book, data = Workbook(), io.BytesIO()
    for row in (headings, *rows):
        book.active.append(row)
    book.save(data)
    return data.getvalue()


def test_same_account_is_kept_once_and_a_refusal_is_respected(db):
    company, person, offer = setup(db)
    assert broker.get_partner(person, db)["followers"] == 12000
    with pytest.raises(ValueError, match="이미 있는"):
        broker.save_partner({"role": INFLUENCER, "name": "다른 이름", "link": "@Sky_Mom"}, db=db)
    broker.set_refused(person, db=db)
    assert broker.suggest(offer, db) == []
    for act in (lambda: broker.influencer_message(offer, person, db=db), lambda: broker.start_deal(offer, person, db),
                lambda: broker.add_log(person, broker.SENT, db=db)):
        with pytest.raises(ValueError, match="원하지"):
            act()
    broker.hide_partner(person, db)
    with pytest.raises(ValueError, match="연락을 원하지 않는 곳"):  # hiding does not make them contactable again
        broker.save_partner({"role": INFLUENCER, "name": "새로", "link": "instagram.com/sky_mom"}, db=db)


def test_import_reads_people_once(db):
    data = table(["계정", "주소", "분야", "팔로워"], ["가", "instagram.com/a", "육아", "3,400"], ["나", "instagram.com/b", "주방", "2만"], ["다", "", "", "많음"])
    first = broker.import_partners(INFLUENCER, data, "a.xlsx", db)
    assert (first["added"], first["skipped"]) == (2, 1) and "팔로워" in first["problems"][0]
    assert broker.import_partners(INFLUENCER, data, "a.xlsx", db)["added"] == 0
    assert {item["category"] for item in broker.list_partners(INFLUENCER, db)} == {"육아", "주방·살림"}


def test_best_fit_comes_first_with_reasons(db):
    _, person, offer = setup(db)
    broker.save_partner({"role": INFLUENCER, "name": "큰 계정", "category": "패션", "followers": 500000, "reactions": 500}, db=db)
    found = broker.suggest(offer, db)
    assert found[0]["partner_id"] == person and "분야가 같습니다" in found[0]["reasons"] and "3.0%" in " ".join(found[0]["reasons"])
    broker.start_deal(offer, person, db)
    assert [item["name"] for item in broker.suggest(offer, db)] == ["큰 계정"]
    with pytest.raises(ValueError, match="이미 함께"):
        broker.start_deal(offer, person, db)


def terms(**values):
    return {"mode": THEIRS, "price": 11000, "commission_percent": 30, "influencer_percent": 20, "supply_price": 0, "ship_cost": 0, "fee_percent": 0,
            "vat_added": 0, "tax_free": 0, **values}


def test_commission_sums():
    person = broker.money(terms(), 100, 1_100_000, 90, rate=3)
    assert (person["company_total"], person["company_base"], person["company_vat"]) == (330000, 300000, 30000)
    assert (person["influencer_base"], person["withheld"], person["influencer_pay"]) == (220000, 7260, 212740)
    assert person["profit"] == 300000 - 220000
    business = broker.money(terms(), 100, 1_100_000, 90, influencer_tax=GENERAL_TAX)
    assert (business["influencer_base"], business["influencer_vat"], business["influencer_pay"], business["profit"]) == (200000, 20000, 220000, 100000)
    added = broker.money(terms(vat_added=1), 100, 1_100_000, 90, influencer_tax=GENERAL_TAX)
    assert (added["company_total"], added["influencer_pay"], added["profit"]) == (363000, 242000, 110000)
    small = broker.money(terms(), 100, 1_100_000, 90, influencer_tax=SIMPLE_TAX, my_tax="NONE")
    assert (small["company_vat"], small["withheld"], small["influencer_pay"], small["profit"]) == (0, 0, 220000, 110000)


def test_own_shop_sums():
    mine = terms(mode=MINE, commission_percent=0, supply_price=5500, ship_cost=3300, fee_percent=5)
    sums = broker.money(mine, 100, 1_100_000, 50, influencer_tax=GENERAL_TAX, extra_cost=10000)
    assert sums["company_total"] == 550000 + 165000
    assert sums["profit"] == 1_000_000 - 500_000 - 150_000 - 50_000 - 200_000 - 10_000
    free = broker.money({**mine, "tax_free": 1}, 100, 1_100_000, 50, influencer_tax=GENERAL_TAX)
    assert free["profit"] == 1_100_000 - 550_000 - 165_000 - 55_000 - 220_000


def test_withholding_follows_the_day_of_payment():
    assert broker.national_rate(date(2026, 12, 31)) == 3 and broker.national_rate(date(2027, 1, 1)) == 2
    assert broker.withholding(500_000, 3) == 16_500 and broker.withholding(500_000, 2) == 11_000
    assert broker.withholding(123_456, 3) == 3700 + 370
    assert broker.tax_due("2026-12-30") == date(2027, 1, 10) and broker.tax_due("2027-01-31") == date(2027, 2, 10)


def test_nothing_starts_before_everything_is_agreed(db):
    _, person, offer = setup(db)
    deal = broker.start_deal(offer, person, db)
    with pytest.raises(ValueError, match="날짜"):
        broker.agree(deal, db)
    broker.save_deal(deal, {"start_on": day(2), "end_on": day(5), "checks": [key for key in broker.CHECKS if key != "company_written"]}, db)
    with pytest.raises(ValueError, match="업체와 합의서"):
        broker.agree(deal, db)
    broker.save_deal(deal, {"checks": list(broker.CHECKS)}, db)
    broker.agree(deal, db)
    with pytest.raises(ValueError, match="조건 다시"):
        broker.save_deal(deal, {"price": 1}, db)
    broker.save_offer({"price": 99000}, offer, db)
    assert broker.get_deal(deal, db)["price"] == 30000  # what was agreed stays
    broker.reopen(deal, db)
    assert not any(key.endswith("_written") for key in broker.get_deal(deal, db)["checks"])


def test_losing_terms_and_clashing_dates_are_told(db):
    company, person, offer = setup(db)
    assert any(item.level == STOP for item in broker.terms_findings(terms(influencer_percent=30)))
    other = broker.save_offer({"company_id": company, "name": "턱받이", "mode": THEIRS, "price": 9000, "commission_percent": 30, "influencer_percent": 15}, db=db)
    first, second = broker.start_deal(offer, person, db), broker.start_deal(other, person, db)
    for deal in (first, second):
        broker.save_deal(deal, {"start_on": day(1), "end_on": day(4)}, db)
    assert any("같은 기간" in item.text for item in broker.deal_findings(second, db))


def test_sales_file_counts_once_and_keeps_no_customer_details(db):
    *_, deal = agreed(db)
    head = ["주문번호", "상품명", "수량", "결제금액", "주문상태", "수취인명", "주소"]
    rows = broker.read_sales(table(head, ["A1", "담요", 1, 30000, "배송완료", "김손님", "서울"], ["A2", "담요", 2, 60000, "배송중", "이손님", "부산"],
                                   ["A3", "담요", 1, 30000, "반품철회", "박손님", "대구"]), "s.xlsx")
    assert "손님" not in json.dumps(rows, ensure_ascii=False)
    assert broker.add_sales(deal, rows, db) == {"new": 3, "again": 0}
    newer = broker.read_sales(table(head, ["A1", "담요", 1, 30000, "취소완료", "김손님", "서울"], ["A2", "담요", 2, 60000, "구매확정", "이손님", "부산"]), "s.xlsx")
    assert broker.add_sales(deal, newer, db) == {"new": 0, "again": 2}
    total = broker.sales_total(broker.get_deal(deal, db), db)
    assert (total["count"], total["sales"], total["orders"], total["refunds"]) == (3, 90000, 2, 1)
    broker.set_counts(deal, 10, 2, db)
    broker.add_sales(deal, rows, db)
    assert broker.sales_total(broker.get_deal(deal, db), db)["sales"] == 240000  # typed numbers win
    broker.set_counts(deal, None, db=db)
    assert broker.sales_total(broker.get_deal(deal, db), db)["count"] == 4


def test_settlement_from_end_to_end(db):
    company, person, _, deal = agreed(db)
    with pytest.raises(ValueError, match="판매 기록"):
        broker.settle(deal, db)
    broker.set_counts(deal, 110, 10, db)
    broker.settle(deal, db, extra_cost="30,000")
    sums = broker.settlement(deal, db)
    assert sums["sales"] == 3_000_000 and sums["company_total"] == 900_000 and sums["influencer_base"] == 600_000
    assert sums["profit"] == round(900_000 / 1.1) - 600_000 - 30_000
    with pytest.raises(ValueError):
        broker.set_counts(deal, 1, 0, db)
    broker.save_partner({"tax_type": GENERAL_TAX}, person, db)
    assert broker.settlement(deal, db)["withheld"]  # a later change does not touch settled books

    to_person, to_company = (json.dumps(broker.statement(deal, side, db), ensure_ascii=False) for side in (INFLUENCER, COMPANY))
    assert "30%" not in to_person and "포근상사" not in to_person and "20%" not in to_company and "하늘맘" not in to_company

    with pytest.raises(ValueError, match="앞으로"):
        broker.record_payment(deal, COMPANY, day(1), db)
    broker.record_payment(deal, COMPANY, day(0), db)
    broker.record_payment(deal, INFLUENCER, day(0), db)
    with pytest.raises(ValueError, match="이미"):
        broker.record_payment(deal, INFLUENCER, day(0), db)
    with pytest.raises(ValueError, match="되돌릴"):
        broker.reopen(deal, db)
    assert broker.get_deal(deal, db)["stage"] == broker.SETTLING  # the withheld tax is still to be reported
    assert "세금" in broker.todo(db)[0]["text"]
    broker.report_tax(deal, db)
    assert broker.get_deal(deal, db)["stage"] == broker.DONE and broker.todo(db) == []


def test_agreements_hide_the_other_side_and_disclosure_comes_first(db):
    *_, deal = agreed(db)
    assert "30%" not in broker.agreement(deal, INFLUENCER, db=db) and "20%" not in broker.agreement(deal, COMPANY, db=db)
    text = broker.notice(deal, db)
    assert text.startswith("광고") and not [item for item in broker.notice_findings(text, False) if item.level == STOP]
    late = "정말 좋은 담요예요\n매일 써요\n포근해요\n광고"
    assert any(item.level == STOP for item in broker.notice_findings(late, False))
    assert any("내돈내산" in item.text for item in broker.notice_findings("광고\n내돈내산 후기", False))


def test_texts_never_carry_private_details_to_an_ai(db):
    company, person, offer = setup(db)
    assert "하늘맘" in broker.influencer_message(offer, person, {"name": "이음"}, db) and "25% 할인" in broker.influencer_message(offer, person, db=db)
    assert "포근상사" not in broker.ai_request(offer, db) and "하늘맘" not in broker.ai_request(offer, db)
    assert "이음" in broker.company_message(company, {"name": "이음"}, db)


def test_todo_asks_twice_at_most(db):
    _, person, offer = setup(db)
    deal = broker.start_deal(offer, person, db)
    assert "제안 보내기" in broker.todo(db)[0]["text"]
    broker.add_log(person, broker.SENT, "", deal, db, on=TODAY - timedelta(days=4))
    assert "한 번 더" in broker.todo(db)[0]["text"]
    broker.add_log(person, broker.SENT, "", deal, db, on=TODAY)
    assert broker.todo(db) == [] and "정리" in broker.todo(db, TODAY + timedelta(days=3))[0]["text"]


def test_road_and_first_screen(db):
    steps = broker.road(broker.glance(db), False)
    assert [step["key"] for step in steps if step["now"]] == ["me"]
    agreed(db, start=0, end=3)
    numbers = broker.glance(db)
    assert numbers["selling"] == 1 and [step["key"] for step in broker.road(numbers, True) if step["now"]] == ["settled"]  # an agreement finishes the search
    assert numbers["urgent"] is None  # a running sale does not hide other work
    trade = {"alerts": 0, "orders": {}, "broker": broker.glance(db, TODAY + timedelta(days=4))}
    assert next_step(None, {"price": False, "chrome": False}, 0, trade).path == "/mall/ai_group"


def test_road_shares_the_work_over_the_days():
    numbers = {"asked": 4, "offers": 0, "influencers": 0, "sent": 0, "agreed": 0, "settled": 0, "day": 5}
    asked = broker.road(numbers, True)[1]
    assert asked["now"] and asked["count"] == "4/10" and asked["today"] == 2  # six left, days 5 to 7
    assert broker.road({**numbers, "day": 30}, True)[1]["today"] == 6


def test_older_database_gets_the_new_columns(db):
    from shopsource.db import connect
    company, person, offer = setup(db)
    with connect(db) as con:
        for table, column, _ in broker.ADDED:
            con.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    broker.install(db)
    assert broker.get_partner(person, db)["last_buy_on"] == "" and broker.get_offer(offer, db)["market_price"] == 0


def test_goal_is_counted_backwards():
    plan = growth.plan(300_000, 1_500, 30, 20, 30)
    assert (plan["items"], plan["buys"], plan["proposals"], plan["per_day"], plan["possible"]) == (200, 7, 117, 6, True)
    assert growth.plan(300_000, 1_500, 30, 20, 30, costs=150_000)["items"] == 300
    again = growth.plan(300_000, 1_500, 30, 20, 30, repeat_percent=50)
    assert (again["buys"], again["fresh"]) == (7, 4) and again["proposals"] < plan["proposals"]
    assert not growth.cases(2_000_000, 1_500)[0]["possible"]
    assert all(lever["proposals"] < plan["proposals"] for lever in growth.levers(300_000, 1_500, 30, 20, 30))
    for bad in ((0, 1, 1, 1, 1), (1, 0, 1, 1, 1), (1, 1, 0, 1, 1), (1, 1, 1, 0, 1), (1, 1, 1, 1, 101)):
        with pytest.raises(ValueError):
            growth.plan(*bad)
    assert growth.break_even(30_000, 1_500) == 20 and growth.break_even(1, 0) is None


def test_own_numbers_replace_guesses_only_when_there_are_enough(db):
    company, person, offer, deal = agreed(db)
    broker.add_log(person, broker.SENT, "", deal, db)
    broker.add_log(person, broker.ANSWERED, "", deal, db)
    broker.set_counts(deal, 40, 0, db)
    broker.settle(deal, db)
    numbers = growth.record(db)
    assert (numbers["sent"], numbers["answered"], numbers["agreed"], numbers["sold"]) == (1, 1, 1, 40)
    assert numbers["earned"] == broker.settlement(deal, db)["profit"] and numbers["answer_percent"] is None and numbers["sold_each"] is None
    for index in range(19):
        other = broker.save_partner({"role": INFLUENCER, "name": f"계정{index}"}, db=db)
        broker.add_log(other, broker.SENT, "", broker.start_deal(offer, other, db), db)
    numbers = growth.record(db)
    assert numbers["answer_percent"] == 5 and numbers["agree_percent"] == 100 and "답이 적습니다" in growth.advice(numbers)


def test_product_points_and_a_cheaper_shop_elsewhere(db):
    *_, offer = setup(db, market_price=36000, facts=list(broker.FACTS))
    assert broker.offer_score(broker.get_offer(offer, db)) == {"score": 100, "missing": [], "hold": "", "good": True}
    broker.save_offer({"market_price": 29000}, offer, db)
    rated = broker.offer_score(broker.get_offer(offer, db))
    assert not rated["good"] and "29,000원" in rated["hold"]


def test_accounts_selling_now_come_first(db):
    _, person, offer = setup(db)
    busy = broker.save_partner({"role": INFLUENCER, "name": "요즘 여는 분", "category": "육아", "last_buy_on": day(-7), "buying_questions": True}, db=db)
    found = broker.suggest(offer, db)
    assert found[0]["partner_id"] == busy and "요즘 공동구매를 열고 있습니다" in found[0]["reasons"]


def test_most_that_can_be_given_away(db):
    _, person, offer = setup(db)
    deal = broker.get_deal(broker.start_deal(offer, person, db), db)
    most = growth.most_for_influencer(deal)
    keeps = lambda share: broker.preview({**deal, "influencer_percent": share}, 1000)  # noqa: E731
    assert keeps(most)["profit"] / keeps(most)["sales"] >= 0.05 > keeps(most + 0.5)["profit"] / keeps(most + 0.5)["sales"]
    assert growth.counter(deal, 21)["ok"]
    high = growth.counter(deal, 30)
    assert not high["ok"] and f"{most:g}%" in high["text"] and "30%" in high["company"] and "하늘맘" not in high["company"]
    assert "30%" not in high["text"]  # what the company pays stays unsaid
    assert growth.most_for_influencer({**deal, "commission_percent": 3}) is None


def test_the_same_pair_is_suggested_again_once(db):
    company, person, offer, deal = agreed(db)
    broker.set_counts(deal, 12, 0, db)
    with pytest.raises(ValueError, match="정산을 시작"):
        growth.result_message(deal, COMPANY, db=db)
    broker.settle(deal, db)
    to_company, to_person = growth.result_message(deal, COMPANY, db=db), growth.result_message(deal, INFLUENCER, db=db)
    assert "12개" in to_company and "하늘맘" not in to_company and "포근상사" not in to_person
    for side in (COMPANY, INFLUENCER):
        broker.record_payment(deal, side, day(0), db)
    broker.report_tax(deal, db)
    assert "12개" in growth.last_time(person, db) and growth.last_time(company, db) == ""
    later = TODAY + timedelta(days=35)
    assert broker.todo(db) == [] and "다시 열기" in broker.todo(db, later)[0]["text"] and broker.todo(db, TODAY + timedelta(days=120)) == []
    broker.set_refused(person, db=db)
    assert broker.todo(db, later) == []
    broker.set_refused(person, False, db)
    broker.start_deal(offer, person, db)
    assert not any("다시 열기" in item["text"] for item in broker.todo(db, later))


def test_chosen_makers_are_added_once_and_the_letter_is_ready(db):
    assert len(starter.MAKERS) == 10 and starter.add(db) == 10 and starter.add(db) == 0
    companies = broker.list_partners(COMPANY, db)
    assert [item["name"] for item in companies] == [item["name"] for item in starter.MAKERS] and {item["category"] for item in companies} == {starter.FIELD}
    assert starter.FIELD in broker.CATEGORIES
    text = broker.company_message(companies[0]["partner_id"], {"name": "이음"}, db)
    assert "[" not in text and starter.MAKERS[0]["product"] in text  # nothing left to fill in
    assert not any(item["sent"] for item in companies)
    broker.set_refused(companies[0]["partner_id"], db=db)
    broker.hide_partner(companies[1]["partner_id"], db)
    assert starter.missing(db) == [] and starter.add(db) == 0  # what the operator decided stays
    assert starter.left_per_sale(54_900) == 3993


def test_a_maker_typed_by_hand_is_not_doubled(db):
    broker.save_partner({"role": COMPANY, "name": "내가 적은 이름", "link": "daylock.kr"}, db=db)
    assert starter.add(db) == 9 and "내가 적은 이름" in {item["name"] for item in broker.list_partners(COMPANY, db)}


def test_days_places_and_material_list(db):
    company, _, _, deal = agreed(db, start=0, end=4)
    steps = growth.timeline(broker.get_deal(deal, db))
    assert [when for when, _ in steps] == sorted(when for when, _ in steps) and len(steps) == 9
    assert growth.timeline({"start_on": "", "end_on": ""}) == []
    links = growth.places(INFLUENCER, "육아 & 살림") + growth.places(COMPANY, "나무 도마")
    assert all(address.startswith("https://") and " " not in address for _, address, _ in links) and "/%EC%9C%A1%EC%95%84%EC%82%B4%EB%A6%BC" in links[2][1]
    assert "10." in growth.materials_message(company, db=db)
    broker.set_refused(company, db=db)
    with pytest.raises(ValueError, match="원하지"):
        growth.materials_message(company, db=db)


def test_how_many_must_be_sold_in_any_mall():
    plain = growth.shop_plan(300_000, 20_000, 11_000, 3_000, 10, vat=False)
    assert plain["left"] == 4000 and plain["count"] == 75 and plain["per_day"] == 3
    taxed = growth.shop_plan(300_000, 20_000, 11_000, 3_000, 10, 5, 3, 6_000)
    assert round(taxed["left"], 2) == round((20_000 - 11_000 - 3_000 - 2_000 - 1_000 - 180) / 1.1, 2)
    assert growth.shop_plan(300_000, 10_000, 9_000, 3_000, 10)["count"] is None
    with pytest.raises(ValueError):
        growth.shop_plan(1, 0, 0, 0, 0)


def test_every_mall_has_a_beginner_guide():
    from shopsource.channels import CHANNELS
    assert set(GUIDES) == set(CHANNELS) and in_order(CHANNELS)[0][0] == "ai_group"
