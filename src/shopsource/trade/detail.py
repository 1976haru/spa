"""The product page text every Korean mall gets, including the information table customers must see."""
from __future__ import annotations

from html import escape

from .rules import FUNCTIONAL
from .store import BEAUTY, HEALTH

SEE_PAGE = "상세페이지 참조"


def facts(goods: dict, phone: str = "") -> list[tuple[str, str]]:
    extra, beauty = goods["extra"], goods["kind"] == BEAUTY
    rows = [("상품명", goods["name"]), ("생산자·제조사", extra.get("maker")), ("원산지", extra.get("origin")),
            ("용량·중량", extra.get("capacity")), ("화장품책임판매업자", extra.get("cosmetic_seller")),
            ("사용기한" if beauty else "소비기한", extra.get("expiry")), ("보관 방법", extra.get("storage")),
            ("전성분" if beauty else "원재료", extra.get("ingredients")), ("품목제조신고번호", extra.get("report_no")),
            ("광고 자율심의번호", extra.get("review_no")), ("고객 상담", phone)]
    return [(label, str(value)) for label, value in rows if value]


def page_html(goods: dict, phone: str = "", image_urls: list[str] | None = None) -> str:
    parts = [f'<p style="text-align:center"><img src="{escape(url, quote=True)}" style="max-width:100%"></p>' for url in image_urls or []]
    parts += [f"<p>{escape(line)}</p>" for line in goods["description"].splitlines() if line.strip()]
    if goods["kind"] == HEALTH:
        parts.append("<p><b>이 제품은 질병의 예방 및 치료를 위한 의약품이 아닙니다.</b></p>"
                     if goods["extra"].get("food_kind") == FUNCTIONAL else "<p><b>이 제품은 건강기능식품이 아닌 일반 식품입니다.</b></p>")
    cells = "".join(f'<tr><th style="text-align:left;padding:8px;border:1px solid #ddd">{escape(label)}</th>'
                    f'<td style="padding:8px;border:1px solid #ddd">{escape(value)}</td></tr>' for label, value in facts(goods, phone))
    parts.append(f'<h3>상품 정보</h3><table style="border-collapse:collapse;width:100%">{cells}</table>')
    return "\n".join(parts)
