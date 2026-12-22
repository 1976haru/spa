"""Naver SmartStore through the official Commerce API.

Written against the maintainers' public answers at https://github.com/commerce-api-naver/commerce-api.
New products are stored with their display suspended, so customers do not see them.
A token request that breaks the published format gets the whole shop limited to one call an
hour, so ``_token`` sends exactly that format and is never retried automatically.
"""
from __future__ import annotations

import base64
import io
import json
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

from . import http
from .detail import SEE_PAGE, page_html
from .http import MallError
from .rules import FUNCTIONAL
from .store import CANCELLED, CONFIRMED, FARM, HEALTH, HOLD, NEW, SHIPPED, WAITING, goods_code, sellable

HOST = "https://api.commerce.naver.com/external"
KST = timezone(timedelta(hours=9))
ORDERS = "/v1/pay-order/seller/product-orders"
FIRST_LOOK_DAYS = 7
ASKING_CANCEL = {"CANCEL_REQUEST", "CANCELING", "ADMIN_CANCELING"}
HELP = {"GW.IP_NOT_ALLOWED": "네이버가 이 컴퓨터의 인터넷 주소를 모릅니다. 커머스API센터 > 내 스토어 애플리케이션 > 수정에서 API 호출 IP에 넣어 주세요.",
        "GW.QUOTA_LIMIT": "네이버가 요청 수를 줄여 둔 상태입니다. 자동으로 다시 시도하지 않습니다. 내일 다시 확인해 주세요.",
        "GW.RATE_LIMIT": "요청이 너무 빨랐습니다. 잠시 뒤 다시 눌러 주세요."}
UNIT_SIZE = {"g": 100, "ml": 100, "kg": 1, "l": 1}


def _stamp(moment: datetime) -> str:
    return moment.astimezone(KST).strftime("%Y-%m-%dT%H:%M:%S.000+09:00")


def sign(client_id: str, secret: str, timestamp: int) -> str:
    try:
        import bcrypt
    except ImportError as exc:
        raise MallError("네이버 연결에 필요한 기능이 없습니다. 프로그램을 껐다가 START_SHOPSOURCE.bat로 다시 켜 주세요.") from exc
    try:
        return base64.b64encode(bcrypt.hashpw(f"{client_id}_{timestamp}".encode(), secret.encode())).decode()
    except ValueError as exc:
        raise MallError("애플리케이션 시크릿이 올바르지 않습니다. $2a$로 시작하는 값을 그대로 복사했는지 확인해 주세요.") from exc


class SmartStore:
    key, label = "smartstore", "스마트스토어"
    batch = 30
    _tokens: dict[str, tuple[str, float]] = {}
    _gate = threading.Lock()
    _last_call = 0.0

    def __init__(self, keys: dict, settings: dict, transport=None, clock=time.time, pause=time.sleep):
        self.keys, self.settings = keys, settings
        self.transport, self.clock, self.pause = transport or http.send, clock, pause

    # ---- transport -------------------------------------------------------------------------------

    def _wait(self) -> None:
        """Naver allows a personal application two calls a second."""
        with self._gate:
            gap = SmartStore._last_call + 0.55 - self.clock()
            if 0 < gap < 1:
                self.pause(gap)
            SmartStore._last_call = self.clock()

    def _token(self) -> str:
        cached = self._tokens.get(self.keys["access"])
        if cached and cached[1] > self.clock() + 60:
            return cached[0]
        timestamp = int(self.clock() * 1000)
        body = urlencode({"client_id": self.keys["access"], "timestamp": timestamp, "grant_type": "client_credentials",
                          "client_secret_sign": sign(self.keys["access"], self.keys["secret"], timestamp), "type": "SELF"})
        try:
            reply = self._decode(*self._raw("POST", "/v1/oauth2/token", {"Content-Type": "application/x-www-form-urlencoded"}, body.encode()), "POST")
        except MallError as exc:
            exc.unsure = False
            raise
        if not reply.get("access_token"):
            raise MallError("네이버가 연결 허가를 주지 않았습니다.")
        self._tokens[self.keys["access"]] = (reply["access_token"], self.clock() + float(reply.get("expires_in") or 0))
        return reply["access_token"]

    def _raw(self, method, path, headers, body):
        self._wait()
        return self.transport(method, HOST + path, {"User-Agent": "python", "Accept": "application/json", **headers}, body)

    @staticmethod
    def _decode(status, raw, method):
        try:
            return http.decode(status, raw, method)
        except MallError as exc:
            if exc.code in HELP:
                raise MallError(HELP[exc.code], exc.code, status) from None
            raise

    def _call(self, method: str, path: str, query: dict | None = None, body=None, *, raw_body: bytes | None = None,
              content_type="application/json", creates: bool = False):
        headers = {"Authorization": f"Bearer {self._token()}"}
        if body is not None or raw_body is not None:
            headers["Content-Type"] = content_type
        target = path + (f"?{urlencode(query, quote_via=quote)}" if query else "")
        payload = raw_body if raw_body is not None else json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        try:
            status, raw = self._raw(method, target, headers, payload)
            if status == 401:
                self._tokens.pop(self.keys["access"], None)  # the next press asks for a new permission
            return self._decode(status, raw, method)
        except MallError as exc:
            exc.unsure = exc.unsure and creates  # only making a product twice would do harm
            raise

    # ---- connection --------------------------------------------------------------------------------

    def check(self) -> dict:
        self._tokens.pop(self.keys["access"], None)
        self._token()
        return {"note": "네이버와 연결했습니다."}

    def room(self) -> str:
        return ""

    def categories(self) -> list[dict]:
        reply = self._call("GET", "/v1/categories", {"last": "true"})
        return [{"id": str(row["id"]), "name": row.get("wholeCategoryName") or row.get("name")} for row in reply.get("data") or [] if row.get("last", True)]

    # ---- products -------------------------------------------------------------------------------------

    def _pictures(self, sources: list[str]) -> list[str]:
        """Naver only accepts pictures stored with Naver, one upload at a time."""
        files = [picture_bytes(source, self.transport) for source in sources[:10]]
        if sum(len(data) for data, _type in files) >= 10_000_000:
            raise MallError("사진 크기를 모두 합쳐 10MB보다 작아야 합니다.")
        mark, buffer = uuid.uuid4().hex, io.BytesIO()
        for number, (data, kind) in enumerate(files, 1):
            buffer.write(f'--{mark}\r\nContent-Disposition: form-data; name="imageFiles"; filename="{number}.{kind}"\r\n'
                         f"Content-Type: image/{kind}\r\n\r\n".encode() + data + b"\r\n")
        buffer.write(f"--{mark}--\r\n".encode())
        reply = self._call("POST", "/v1/product-images/upload", raw_body=buffer.getvalue(), content_type=f"multipart/form-data; boundary={mark}")
        urls = [row["url"] for row in reply.get("images") or [] if row.get("url")]
        if len(urls) != len(files):
            raise MallError("네이버에 사진을 모두 올리지 못했습니다.")
        return urls

    def _notice(self, goods: dict, phone: str) -> dict:
        extra = goods["extra"]
        common = {key: SEE_PAGE for key in ("returnCostReason", "noRefundReason", "qualityAssuranceStandard", "compensationProcedure", "troubleShootingContents")}
        text = lambda key: str(extra.get(key) or SEE_PAGE)
        if goods["kind"] == HEALTH and extra.get("food_kind") == FUNCTIONAL:
            return {"productInfoProvidedNoticeType": "DIET_FOOD", "dietFood": {
                **common, "productName": goods["name"], "producer": text("maker"), "location": text("origin"), "consumptionDateText": text("expiry"),
                "storageMethod": text("storage"), "weight": text("capacity"), "amount": text("capacity"), "ingredients": text("ingredients"),
                "nutritionFacts": SEE_PAGE, "specification": SEE_PAGE, "cautionAndSideEffect": SEE_PAGE,
                "nonMedicinalUsesMessage": "질병의 예방 및 치료를 위한 의약품이 아닙니다.",
                "geneticallyModified": "해당" if extra.get("gmo") else "해당 없음", "importDeclarationCheck": bool(extra.get("imported")),
                "consumerSafetyCaution": SEE_PAGE, "customerServicePhoneNumber": phone}}
        if goods["kind"] == FARM and extra.get("fresh"):
            return {"productInfoProvidedNoticeType": "FOOD", "food": {
                **common, "foodItem": goods["name"], "weight": text("capacity"), "amount": text("capacity"), "size": SEE_PAGE, "packDateText": SEE_PAGE,
                "consumptionDateText": text("expiry"), "producer": text("maker"), "relevantLawContent": SEE_PAGE, "productComposition": goods["name"],
                "keep": text("storage"), "adCaution": SEE_PAGE, "customerServicePhoneNumber": phone}}
        if goods["kind"] in (HEALTH, FARM):
            return {"productInfoProvidedNoticeType": "GENERAL_FOOD", "generalFood": {
                **common, "productName": goods["name"], "foodType": SEE_PAGE, "producer": text("maker"), "location": text("origin"), "packDateText": SEE_PAGE,
                "consumptionDateText": text("expiry"), "weight": text("capacity"), "amount": text("capacity"), "ingredients": text("ingredients"),
                "nutritionFacts": SEE_PAGE, "geneticallyModified": bool(extra.get("gmo")), "consumerSafetyCaution": SEE_PAGE,
                "importDeclarationCheck": bool(extra.get("imported")), "customerServicePhoneNumber": phone}}
        return {"productInfoProvidedNoticeType": "ETC", "etc": {
            **common, "itemName": goods["name"], "modelName": goods["name"], "certificateDetails": SEE_PAGE, "manufacturer": text("maker"),
            "customerServicePhoneNumber": phone}}

    def create(self, goods: dict, price: int) -> dict:
        extra, phone = goods["extra"], str(self.settings.get("phone") or "")
        if not extra.get("smartstore_category"):
            raise MallError("네이버 상품 분류를 골라 주세요.")
        if not phone:
            raise MallError("고객 상담 전화번호를 연결 정보에 넣어 주세요.")
        details = {"afterServiceInfo": {"afterServiceTelephoneNumber": phone, "afterServiceGuideContent": self.settings.get("service_text") or "평일에 전화로 문의해 주세요."},
                   "originAreaInfo": {"originAreaCode": "04", "content": extra["origin"], "plural": False},
                   "sellerCodeInfo": {"sellerManagementCode": goods_code(goods)}, "minorPurchasable": True,
                   "taxType": "DUTYFREE" if extra.get("tax_free") else "TAX", "productInfoProvidedNotice": self._notice(goods, phone)}
        if extra.get("unit_price"):
            details["unitCapacity"] = unit_capacity(str(extra.get("capacity") or ""))
        pictures = self._pictures(goods["images"])
        fee = int(self.settings.get("return_fee") or 0)
        body = {"originProduct": {
                    "statusType": "SALE", "saleType": "NEW", "leafCategoryId": extra["smartstore_category"], "name": goods["name"],
                    "detailContent": page_html(goods, phone, pictures), "images": {"representativeImage": {"url": pictures[0]},
                                                                                  "optionalImages": [{"url": url} for url in pictures[1:]]},
                    "salePrice": price, "stockQuantity": sellable(goods),
                    "deliveryInfo": {"deliveryType": "DELIVERY", "deliveryAttributeType": "NORMAL", "deliveryCompany": self.settings.get("courier") or "CJGLS",
                                     "deliveryFee": {"deliveryFeeType": "FREE"},
                                     "claimDeliveryInfo": {"returnDeliveryFee": fee, "exchangeDeliveryFee": int(self.settings.get("exchange_fee") or fee * 2)}},
                    "detailAttribute": details},
                "smartstoreChannelProduct": {"naverShoppingRegistration": False, "channelProductDisplayStatusType": "SUSPENSION"}}
        reply = self._call("POST", "/v2/products", body=body, creates=True)
        if not reply.get("originProductNo"):
            raise MallError("네이버가 상품 번호를 알려 주지 않았습니다.", unsure=True)
        return {"remote_id": str(reply["originProductNo"]), "item_id": str(reply.get("smartstoreChannelProductNo") or ""), "status": WAITING,
                "message": "전시 중지 상태로 올렸습니다. 스마트스토어센터에서 확인하고 전시를 시작하세요."}

    def look(self, listing: dict) -> dict:
        product = self._call("GET", f"/v2/products/origin-products/{int(listing['remote_id'])}")
        state = str((product.get("originProduct") or {}).get("statusType") or "")
        return {"item_id": listing["item_id"], "status": listing["status"], "message": f"네이버 상태: {state}" if state else ""}

    def _update(self, listing: dict, kind: str, **value) -> None:
        self._call("PATCH", "/v1/products/origin-products/multi-update", body={"multiProductUpdateRequestVos": [
            {"originProductNo": int(listing["remote_id"]), "multiUpdateTypes": [kind], **value}]})

    def set_stock(self, listing: dict, quantity: int) -> None:
        self._update(listing, "STOCK", stockQuantity=int(quantity))

    def set_price(self, listing: dict, price: int) -> None:
        self._update(listing, "SALE_PRICE", salePrice=int(price))

    # ---- orders ----------------------------------------------------------------------------------------

    @staticmethod
    def _line(row: dict) -> dict | None:
        item, order = row.get("productOrder") or {}, row.get("order") or {}
        state, claim, claim_type = (str(item.get(key) or "") for key in ("productOrderStatus", "claimStatus", "claimType"))
        if not item.get("productOrderId") or state == "PAYMENT_WAITING":
            return None
        left = item.get("remainQuantity")
        quantity = int(left if left is not None else item.get("quantity") or 0)
        person = item.get("shippingAddress") or {}
        address = " ".join(str(person.get(key)).strip() for key in ("baseAddress", "detailedAddress") if person.get(key))
        alert = ""
        if state in ("CANCELED", "CANCELED_BY_NOPAYMENT") or (state == "PAYED" and claim == "CANCEL_DONE" and quantity <= 0):
            status = CANCELLED
        elif state == "PAYED" and claim in ASKING_CANCEL:
            status, alert = HOLD, "손님이 취소를 요청했습니다. 스마트스토어센터에서 먼저 처리해 주세요."
        elif state == "PAYED" and not address:
            status, alert = HOLD, "받는 분 주소가 아직 없습니다. 선물 주문이면 상대가 받기를 눌러야 합니다."
        elif state == "PAYED":
            status = CONFIRMED if item.get("placeOrderStatus") == "OK" else NEW
        elif state in ("DELIVERING", "DELIVERED", "PURCHASE_DECIDED", "RETURNED", "EXCHANGED"):
            status = SHIPPED
        else:
            status, alert = HOLD, f"모르는 주문 상태입니다 ({state} {claim_type}). 스마트스토어센터에서 확인해 주세요."
        return {"line_id": str(item["productOrderId"]), "order_no": str(order.get("orderId") or ""), "shipment_id": "",
                "item_id": str(item.get("originalProductId") or item.get("productId") or ""), "seller_code": item.get("sellerProductCode") or "",
                "product_name": item.get("productName") or "", "option_name": item.get("productOption") or "", "quantity": max(1, quantity),
                "amount": int(item.get("totalPaymentAmount") or 0), "status": status, "alert": alert, "buyer": order.get("ordererName") or "",
                "receiver": person.get("name") or "", "phone": person.get("tel1") or "", "zipcode": person.get("zipCode") or "", "address": address,
                "request_note": item.get("shippingMemo") or "", "ordered_at": str(order.get("paymentDate") or order.get("orderDate") or "")}

    def _details(self, ids: list[str]) -> list[dict]:
        lines = []
        for start in range(0, len(ids), 300):
            reply = self._call("POST", f"{ORDERS}/query", body={"productOrderIds": ids[start:start + 300]})
            lines += [line for line in map(self._line, reply.get("data") or []) if line]
        return lines

    def collect(self, cursor: str | None) -> tuple[list[dict], str]:
        """Windows touch each other and stop five seconds before now, as Naver advises, so nothing slips through."""
        end = datetime.fromtimestamp(int(self.clock()) - 5, KST)
        begin = datetime.fromisoformat(cursor) if cursor else end - timedelta(days=FIRST_LOOK_DAYS)
        begin = max(begin, end - timedelta(days=60))
        ids: dict[str, None] = {}
        while begin < end:
            until = min(begin + timedelta(hours=24), end)
            query = {"lastChangedFrom": _stamp(begin), "lastChangedTo": _stamp(until)}
            for _page in range(200):
                data = self._call("GET", f"{ORDERS}/last-changed-statuses", query).get("data") or {}
                ids.update(dict.fromkeys(str(row["productOrderId"]) for row in data.get("lastChangeStatuses") or []))
                more = data.get("more") or {}
                if not more.get("moreSequence"):
                    break
                query = {"lastChangedFrom": more["moreFrom"], "lastChangedTo": _stamp(until), "moreSequence": more["moreSequence"]}
            begin = until
        return self._details(list(ids)), end.isoformat()

    def refresh(self, orders: list[dict]) -> list[dict]:
        return self._details([order["line_id"] for order in orders])

    @staticmethod
    def _results(orders: list[dict], reply: dict, done_keys: tuple[str, ...]) -> dict[str, str]:
        data = reply.get("data") or {}
        failed = {str(row.get("productOrderId")): str(row.get("message") or "네이버가 처리하지 못했습니다.") for row in data.get("failProductOrderInfos") or []}
        done = {str(row.get("productOrderId") if isinstance(row, dict) else row) for key in done_keys for row in data.get(key) or []}
        return {order["line_id"]: "" if order["line_id"] in done else failed.get(order["line_id"], "네이버의 처리 결과를 확인하지 못했습니다.") for order in orders}

    def confirm(self, orders: list[dict]) -> dict[str, str]:
        reply = self._call("POST", f"{ORDERS}/confirm", body={"productOrderIds": [order["line_id"] for order in orders]})
        return self._results(orders, reply, ("successProductOrderInfos", "successProductOrderIds"))

    def ship(self, orders: list[dict]) -> dict[str, str]:
        now = _stamp(datetime.fromtimestamp(self.clock(), KST))
        reply = self._call("POST", f"{ORDERS}/dispatch", body={"dispatchProductOrders": [
            {"productOrderId": order["line_id"], "deliveryMethod": "DELIVERY", "deliveryCompanyCode": order["courier"],
             "trackingNumber": order["invoice"], "dispatchDate": now} for order in orders]})
        return self._results(orders, reply, ("successProductOrderIds", "successProductOrderInfos"))


def unit_capacity(text: str) -> dict:
    match = re.fullmatch(r"\s*([\d.]+)\s*(kg|g|ml|l)\s*", text, re.I)
    if not match:
        raise MallError("단위가격을 표시하려면 용량을 500g, 1.5L처럼 적어 주세요.")
    unit = match[2].lower()
    return {"unitPriceYn": True, "totalCapacityValue": float(match[1]), "unitCapacity": UNIT_SIZE[unit], "indicationUnit": "L" if unit == "l" else unit}


def picture_bytes(source: str, transport=None) -> tuple[bytes, str]:
    """Read a picture from this computer or an address, and make sure it really is one."""
    from PIL import Image, UnidentifiedImageError
    if source.startswith(("http://", "https://")):
        status, data = (transport or http.send)("GET", source, {"User-Agent": "python"}, None)
        if status != 200:
            raise MallError(f"사진을 받지 못했습니다: {source[:100]}")
    else:
        path = Path(source)
        if not path.is_file():
            raise MallError(f"사진 파일이 없습니다: {path.name}")
        data = path.read_bytes()
    try:
        with Image.open(io.BytesIO(data)) as picture:
            kind = {"JPEG": "jpeg", "PNG": "png", "GIF": "gif", "BMP": "bmp"}.get(picture.format or "")
            if not kind:
                buffer = io.BytesIO()
                picture.convert("RGB").save(buffer, "JPEG", quality=92)
                data, kind = buffer.getvalue(), "jpeg"
    except (UnidentifiedImageError, OSError) as exc:
        raise MallError(f"사진 파일이 아닙니다: {source[:100]}") from exc
    return data, kind
