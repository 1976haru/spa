"""Coupang open API (official documents: https://developers.coupang.com).

New products are stored as a draft (``requested: false``); asking Coupang for approval is a
separate step the operator confirms.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from . import http
from .detail import SEE_PAGE, facts, page_html
from .http import MallError, NeedsInput
from .store import BEAUTY, CANCELLED, CONFIRMED, FARM, HOLD, LIVE, NEW, SHIPPED, WAITING, goods_code, sellable

HOST = "https://api-gateway.coupang.com"
SELLER = "/v2/providers/seller_api/apis/api/v1/marketplace"
OPEN = "/v2/providers/openapi/apis/api"
KST = timezone(timedelta(hours=9))
STATUS = {"ACCEPT": NEW, "INSTRUCT": CONFIRMED, "DEPARTURE": SHIPPED, "DELIVERING": SHIPPED, "FINAL_DELIVERY": SHIPPED, "NONE_TRACKING": SHIPPED}
LOOK_BACK_DAYS = 21
HELP = {401: "키가 맞지 않거나 기간이 끝났습니다. 쿠팡 WING에서 키를 다시 확인해 주세요.",
        403: "쿠팡이 접속을 막았습니다. WING의 OPEN API 화면에 이 컴퓨터의 인터넷 주소를 등록했는지 확인해 주세요."}


def _message(reply: dict) -> str:
    items = reply.get("errorItems") or []
    return " ".join([str(reply.get("message") or "")] + [str(item.get("message") or item) if isinstance(item, dict) else str(item)
                                                         for item in items]).strip()[:600]


def _units(value) -> int:
    if isinstance(value, dict):
        value = value.get("units")
    return int(float(value or 0))


class Coupang:
    key, label = "coupang", "쿠팡"
    batch = 50

    def __init__(self, keys: dict, settings: dict, transport=None, clock=time.time):
        self.keys, self.settings = keys, settings
        self.transport, self.clock = transport or http.send, clock
        self.vendor = str(settings.get("vendor_id") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9]{3,20}", self.vendor):
            raise MallError("쿠팡 업체코드를 넣어 주세요. WING의 OPEN API 화면에 있는 A로 시작하는 번호입니다.")

    # ---- transport -------------------------------------------------------------------------------

    def _call(self, method: str, path: str, query: list | None = None, body=None, *, creates: bool = False) -> dict:
        text = urlencode(query or [], quote_via=quote)
        signed = datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%y%m%dT%H%M%SZ")
        signature = hmac.new(self.keys["secret"].encode(), f"{signed}{method}{path}{text}".encode(), hashlib.sha256).hexdigest()
        headers = {"Content-Type": "application/json;charset=UTF-8", "X-Requested-By": self.vendor, "User-Agent": "python",
                   "Authorization": f"CEA algorithm=HmacSHA256, access-key={self.keys['access']}, signed-date={signed}, signature={signature}"}
        try:
            status, raw = self.transport(method, HOST + path + (f"?{text}" if text else ""), headers,
                                         json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None)
            reply = http.decode(status, raw, method)
        except MallError as exc:
            if exc.status in HELP:
                raise MallError(f"{HELP[exc.status]} (쿠팡의 말: {exc})", exc.code, exc.status) from None
            exc.unsure = exc.unsure and creates  # only making a product twice would do harm
            raise
        code = str(reply.get("code", "200"))
        if code not in {"200", "SUCCESS", "0"}:
            raise MallError(_message(reply) or "쿠팡이 요청을 받지 않았습니다.", code, status)
        return reply

    # ---- connection --------------------------------------------------------------------------------

    def check(self) -> dict:
        """Prove the key works and learn where parcels leave from and return to."""
        out = self._call("GET", "/v2/providers/marketplace_openapi/apis/api/v2/vendor/shipping-place/outbound", [("pageSize", 50), ("pageNum", 1)])
        places = [place for place in (out.get("content") or (out.get("data") or {}).get("content") or []) if place.get("usable", True)]
        back = self._call("GET", f"{OPEN}/v5/vendors/{self.vendor}/returnShippingCenters", [("pageNum", 1), ("pageSize", 50)])
        centers = [center for center in ((back.get("data") or {}).get("content") or []) if center.get("usable", True)]
        if not places or not centers:
            raise MallError("연결은 되었지만 쿠팡 WING에 출고지와 반품지가 등록되어 있지 않습니다. WING에서 먼저 등록해 주세요.")
        address = (centers[0].get("placeAddresses") or [{}])[0]
        return {"outbound": str(places[0]["outboundShippingPlaceCode"]),
                "return": {"code": str(centers[0]["returnCenterCode"]), "name": centers[0].get("shippingPlaceName") or "반품지",
                           "phone": address.get("companyContactNumber") or "", "zip": address.get("returnZipCode") or "",
                           "address": address.get("returnAddress") or "", "detail": address.get("returnAddressDetail") or ""},
                "note": f"출고지 {len(places)}곳, 반품지 {len(centers)}곳을 확인했습니다."}

    def room(self) -> str:
        data = self._call("GET", f"{SELLER}/seller-products/inflow-status").get("data") or {}
        if data.get("restricted"):
            return "지금은 쿠팡이 새 상품 등록을 막아 둔 상태입니다."
        limit = data.get("permittedCount")
        return f"등록한 상품 {data.get('registeredCount', 0)}개" + (f", 한도 {limit}개" if limit is not None else "")

    # ---- products -------------------------------------------------------------------------------------

    def _category(self, goods: dict) -> int:
        body = {"productName": goods["name"], "brand": goods["extra"].get("maker") or "", "sellerSkuCode": goods_code(goods)}
        data = self._call("POST", f"{OPEN}/v1/categorization/predict", body=body).get("data") or {}
        if str(data.get("autoCategorizationPredictionResultType") or data.get("resultType") or "") != "SUCCESS" or not data.get("predictedCategoryId"):
            raise MallError("쿠팡이 알맞은 분류를 찾지 못했습니다. 상품 이름을 더 자세히 써 주세요. (예: 국내산 제주 감귤 5kg)")
        return int(data["predictedCategoryId"])

    def _attributes(self, goods: dict, meta: dict) -> list[dict]:
        given = goods["extra"].get("coupang_attributes") or {}

        def value_for(item: dict) -> str:
            name = item["attributeTypeName"]
            if given.get(name):
                return str(given[name])
            units = item.get("usableUnits") or []
            if "수량" in name:
                return "1개" if not units or "개" in units else ""
            if re.search("용량|중량|무게", name):
                size = re.fullmatch(r"\s*([\d.]+)\s*([A-Za-z]+)\s*", str(goods["extra"].get("capacity") or ""))
                unit = next((unit for unit in units if size and unit.lower() == size[2].lower()), "")
                return size[1] + unit if unit else ""
            return ""

        chosen, missing, groups = [], [], {}
        for item in meta.get("attributes") or []:
            if item.get("required") != "MANDATORY":
                continue
            group = str(item.get("groupNumber") or "NONE")
            if group != "NONE":
                groups.setdefault(group, []).append(item)
                continue
            groups[f"only:{item['attributeTypeName']}"] = [item]
        for items in groups.values():  # one answer per group is enough
            answer = next(((item, value_for(item)) for item in items if value_for(item)), None)
            if answer:
                item, value = answer
                chosen.append({"attributeTypeName": item["attributeTypeName"], "attributeValueName": value, "exposed": item.get("exposed") or "NONE"})
            else:
                missing.append({"name": items[0]["attributeTypeName"], "units": items[0].get("usableUnits") or [],
                                "choices": [str(entry.get("attributeValueName") if isinstance(entry, dict) else entry)
                                            for entry in items[0].get("inputValues") or []][:200]})
        if missing:
            raise NeedsInput(missing)
        return chosen

    def _notices(self, goods: dict, meta: dict) -> list[dict]:
        categories = meta.get("noticeCategories") or []
        if not categories:
            return []
        wanted = {FARM: "농", BEAUTY: "화장품"}.get(goods["kind"], "식품")
        category = next((item for item in categories if goods["kind"] != "GENERAL" and wanted in item["noticeCategoryName"]),
                        categories[0] if goods["kind"] != "GENERAL" else
                        next((item for item in categories if "기타" in item["noticeCategoryName"]), categories[0]))
        known = dict(facts(goods, self.settings.get("phone", "")))
        words = (("원산지", "원산지"), ("제조국", "원산지"), ("소비기한", "소비기한"), ("유통기한", "소비기한"), ("용량", "용량·중량"), ("중량", "용량·중량"),
                 ("생산자", "생산자·제조사"), ("제조자", "생산자·제조사"), ("제조업", "생산자·제조사"), ("원재료", "원재료"), ("원료명", "원재료"), ("성분", "전성분"), ("사용기한", "사용기한"), ("책임판매", "화장품책임판매업자"),
                 ("보관", "보관 방법"), ("취급", "보관 방법"), ("상담", "고객 상담"), ("A/S", "고객 상담"), ("품명", "상품명"), ("제품명", "상품명"))
        return [{"noticeCategoryName": category["noticeCategoryName"], "noticeCategoryDetailName": detail["noticeCategoryDetailName"],
                 "content": next((known[label] for word, label in words if word in detail["noticeCategoryDetailName"] and known.get(label)), SEE_PAGE)}
                for detail in category.get("noticeCategoryDetailNames") or []]

    def create(self, goods: dict, price: int) -> dict:
        place, back = self.settings.get("outbound"), self.settings.get("return") or {}
        if not place or not back.get("code"):
            raise MallError("먼저 쿠팡 연결을 확인해 주세요.")
        if price % 10:
            raise MallError("쿠팡 판매가는 10원 단위여야 합니다.")
        category = self._category(goods)
        meta = self._call("GET", f"{SELLER}/meta/category-related-metas/display-category-codes/{category}").get("data") or {}
        extra, phone = goods["extra"], self.settings.get("phone") or back.get("phone") or ""
        size = extra.get("capacity") or "1개"
        # Coupang fetches these addresses itself; nothing is uploaded from this computer.
        images = [{"imageOrder": index, "imageType": "REPRESENTATION" if index == 0 else "DETAIL", "vendorPath": url}
                  for index, url in enumerate(goods["images"][:10])]
        item = {"itemName": size[:150], "originalPrice": price, "salePrice": price, "maximumBuyCount": min(99999, sellable(goods)),
                "maximumBuyForPerson": 0, "maximumBuyForPersonPeriod": 1, "outboundShippingTimeDay": int(self.settings.get("ship_days") or 2),
                "unitCount": 1, "adultOnly": "EVERYONE", "taxType": "FREE" if extra.get("tax_free") else "TAX",
                "parallelImported": "NOT_PARALLEL_IMPORTED", "overseasPurchased": "NOT_OVERSEAS_PURCHASED", "pccNeeded": "false",
                "externalVendorSku": goods_code(goods), "barcode": "", "emptyBarcode": True, "emptyBarcodeReason": "공급처 상품에 바코드 없음",
                "modelNo": "", "certifications": [{"certificationType": "NOT_REQUIRED", "certificationCode": ""}],
                "searchTags": [word.strip()[:20] for word in re.split(r"[,\n]", str(extra.get("keywords") or "")) if word.strip()][:20],
                "images": images, "notices": self._notices(goods, meta), "attributes": self._attributes(goods, meta),
                "contents": [{"contentsType": "HTML", "contentDetails": [{"content": page_html(goods, phone, goods["images"]), "detailType": "TEXT"}]}],
                "offerCondition": "NEW"}
        fee = int(self.settings.get("return_fee") or 0)
        body = {"displayCategoryCode": category, "sellerProductName": goods["name"][:100], "vendorId": self.vendor,
                "saleStartedAt": datetime.fromtimestamp(self.clock(), KST).strftime("%Y-%m-%dT%H:%M:%S"), "saleEndedAt": "2099-01-01T23:59:59",
                "displayProductName": goods["name"][:100], "brand": "", "generalProductName": goods["name"][:100], "productGroup": "",
                "deliveryMethod": "COLD_FRESH" if extra.get("fresh") else "SEQUENCIAL",
                "deliveryCompanyCode": self.settings.get("courier") or "CJGLS", "deliveryChargeType": "FREE", "deliveryCharge": 0,
                "freeShipOverAmount": 0, "deliveryChargeOnReturn": fee, "remoteAreaDeliverable": "N", "unionDeliveryType": "NOT_UNION_DELIVERY",
                "returnCenterCode": back["code"], "returnChargeName": back["name"], "companyContactNumber": phone, "returnZipCode": back["zip"],
                "returnAddress": back["address"], "returnAddressDetail": back["detail"], "returnCharge": fee, "outboundShippingPlaceCode": place,
                "vendorUserId": self.settings.get("vendor_user_id") or "", "requested": False, "items": [item]}
        if not body["vendorUserId"]:
            raise MallError("쿠팡 WING 로그인 아이디를 연결 정보에 넣어 주세요. (비밀번호는 필요 없습니다)")
        reply = self._call("POST", f"{SELLER}/seller-products", body=body, creates=True)
        data = reply.get("data")
        remote = data.get("data") if isinstance(data, dict) else data
        if not remote:
            raise MallError(_message(data if isinstance(data, dict) else reply) or "쿠팡이 상품 번호를 알려 주지 않았습니다.", unsure=True)
        papers = [str(entry.get("templateName") if isinstance(entry, dict) else entry) for entry in meta.get("requiredDocumentNames") or []
                  if not isinstance(entry, dict) or "MANDATORY" == entry.get("required")]
        note = _message({"errorItems": reply.get("errorItems")}) or "쿠팡에 임시저장했습니다. WING에서 확인한 뒤 판매 승인을 요청하세요."
        return {"remote_id": str(remote), "item_id": "", "status": WAITING, "message": note + (f" 필요한 서류: {', '.join(papers)}" if papers else "")}

    def publish(self, listing: dict) -> str:
        self._call("PUT", f"{SELLER}/seller-products/{int(listing['remote_id'])}/approvals")
        return "쿠팡에 판매 승인을 요청했습니다. 심사가 끝나면 팔리기 시작합니다."

    def look(self, listing: dict) -> dict:
        """After approval Coupang gives the product the number that stock and price changes need."""
        data = self._call("GET", f"{SELLER}/seller-products/{int(listing['remote_id'])}").get("data") or {}
        item = next((str(item["vendorItemId"]) for item in data.get("items") or [] if item.get("vendorItemId")), "")
        state = str(data.get("statusName") or "")
        return {"item_id": item, "status": LIVE if item else WAITING, "message": f"쿠팡 상태: {state}" if state else ""}

    def set_stock(self, listing: dict, quantity: int) -> None:
        self._call("PUT", f"{SELLER}/vendor-items/{int(listing['item_id'])}/quantities/{int(quantity)}")

    def set_price(self, listing: dict, price: int) -> None:
        self._call("PUT", f"{SELLER}/vendor-items/{int(listing['item_id'])}/prices/{int(price)}")

    # ---- orders ----------------------------------------------------------------------------------------

    def _lines(self, box: dict) -> list[dict]:
        person, lines = box.get("receiver") or {}, []
        for item in box.get("orderItems") or []:
            cancelled, held = int(item.get("cancelCount") or 0), int(item.get("holdCountForCancel") or 0)
            left = int(item.get("shippingCount") or 0) - cancelled - held
            status, alert = STATUS.get(str(box.get("status")), HOLD), ""
            if status != SHIPPED:
                if item.get("canceled") or (left <= 0 and not held):
                    status = CANCELLED
                elif held:
                    status, alert = HOLD, "손님이 취소를 요청했습니다. 쿠팡 WING에서 먼저 처리해 주세요."
            lines.append({"line_id": f"{box['shipmentBoxId']}:{item['vendorItemId']}", "order_no": str(box.get("orderId") or ""),
                          "shipment_id": str(box["shipmentBoxId"]), "item_id": str(item["vendorItemId"]),
                          "seller_code": item.get("externalVendorSkuCode") or "", "product_name": item.get("sellerProductName") or item.get("vendorItemName") or "",
                          "option_name": item.get("sellerProductItemName") or "", "quantity": max(left, 0) or max(1, held), "amount": _units(item.get("orderPrice")),
                          "status": status, "alert": alert, "buyer": (box.get("orderer") or {}).get("name") or "", "receiver": person.get("name") or "",
                          "phone": person.get("safeNumber") or person.get("receiverNumber") or "", "zipcode": person.get("postCode") or "",
                          "address": " ".join(part for part in (person.get("addr1"), person.get("addr2")) if part),
                          "request_note": box.get("parcelPrintMessage") or "", "ordered_at": str(box.get("orderedAt") or "")})
        return lines

    def collect(self, cursor: str | None) -> tuple[list[dict], str]:
        today = datetime.fromtimestamp(self.clock(), KST)
        days = [("createdAtFrom", (today - timedelta(days=LOOK_BACK_DAYS)).strftime("%Y-%m-%d+09:00")), ("createdAtTo", today.strftime("%Y-%m-%d+09:00"))]
        lines = []
        for status in ("ACCEPT", "INSTRUCT"):
            token = ""
            for _page in range(200):
                query = [*days, ("maxPerPage", 50), ("status", status)] + ([("nextToken", token)] if token else [])
                reply = self._call("GET", f"{OPEN}/v5/vendors/{self.vendor}/ordersheets", query)
                for box in reply.get("data") or []:
                    lines += self._lines(box)
                token = str(reply.get("nextToken") or "")
                if not token:
                    break
        return lines, today.isoformat()

    def refresh(self, orders: list[dict]) -> list[dict]:
        """Read these orders again right before acting on them."""
        lines = []
        for box in dict.fromkeys(order["shipment_id"] for order in orders):
            try:
                data = self._call("GET", f"{OPEN}/v5/vendors/{self.vendor}/ordersheets/{int(box)}").get("data") or {}
            except MallError as exc:
                if exc.status not in (400, 404) and exc.code not in ("400", "404"):
                    raise
                # Coupang stops showing an order sheet once it is cancelled or returned.
                lines += [{**{key: order[key] for key in ("line_id", "quantity", "amount")}, "status": HOLD,
                           "alert": f"쿠팡에서 이 주문을 더 볼 수 없습니다. WING에서 취소되었는지 확인해 주세요. ({str(exc)[:120]})"}
                          for order in orders if order["shipment_id"] == box]
                continue
            for sheet in data if isinstance(data, list) else [data]:
                lines += self._lines(sheet)
        return lines

    @staticmethod
    def _failures(reply: dict) -> dict[str, str]:
        data = reply.get("data") or {}
        return {str(row.get("shipmentBoxId")): str(row.get("resultMessage") or "쿠팡이 처리하지 못했습니다.")
                for row in data.get("responseList") or [] if not row.get("succeed")}

    def confirm(self, orders: list[dict]) -> dict[str, str]:
        boxes = list(dict.fromkeys(int(order["shipment_id"]) for order in orders))
        failed = self._failures(self._call("PATCH", f"{OPEN}/v4/vendors/{self.vendor}/ordersheets/acknowledgement",
                                           body={"vendorId": self.vendor, "shipmentBoxIds": boxes}))
        return {order["line_id"]: failed.get(order["shipment_id"], "") for order in orders}

    def ship(self, orders: list[dict]) -> dict[str, str]:
        rows = [{"shipmentBoxId": int(order["shipment_id"]), "orderId": int(order["order_no"]), "vendorItemId": int(order["item_id"]),
                 "deliveryCompanyCode": order["courier"], "invoiceNumber": order["invoice"], "splitShipping": False, "preSplitShipped": False,
                 "estimatedShippingDate": ""} for order in orders]
        failed = self._failures(self._call("POST", f"{OPEN}/v4/vendors/{self.vendor}/orders/invoices",
                                           body={"vendorId": self.vendor, "orderSheetInvoiceApplyDtos": rows}))
        return {order["line_id"]: failed.get(order["shipment_id"], "") for order in orders}
