"""Excel files in and out: supplier price lists, order sheets, invoices and mall upload tables."""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from pathlib import Path

COURIERS = {"CJGLS": "CJ대한통운", "HANJIN": "한진택배", "HYUNDAI": "롯데택배", "KGB": "로젠택배", "EPOST": "우체국택배",
            "KDEXP": "경동택배", "ILYANG": "일양로지스", "DAESIN": "대신택배"}
_COURIER_WORDS = {"CJ": "CJGLS", "대한통운": "CJGLS", "한진": "HANJIN", "롯데": "HYUNDAI", "로젠": "KGB", "우체국": "EPOST",
                  "경동": "KDEXP", "일양": "ILYANG", "대신": "DAESIN"}
# Heading words are compared without spaces, so '공급가 (원)' and '공급가' are the same.
GOODS_HEADINGS = {
    "name": ("상품명", "상품이름", "제품명", "품명", "이름"), "cost": ("공급가", "도매가", "사오는가격", "매입가", "원가", "공급단가"),
    "ship_cost": ("배송비", "택배비"), "stock": ("재고", "재고수량"), "supplier": ("공급처", "공급사", "도매처", "거래처"),
    "supplier_code": ("공급처상품코드", "상품코드", "상품번호", "품번", "관리코드"), "price": ("내판매가",),
    "description": ("상품설명", "설명", "상세설명"), "images": ("사진주소", "대표이미지", "이미지", "이미지url", "사진"),
    "origin": ("원산지",), "maker": ("제조사", "제조원", "생산자", "생산자제조사"), "capacity": ("용량", "중량", "규격", "용량중량"),
    "expiry": ("소비기한", "유통기한"), "storage": ("보관방법",), "keywords": ("검색어", "키워드")}
ORDER_HEADINGS = {
    "line_id": ("주문상세번호", "상품주문번호", "주문번호", "ordersn", "orderid"), "order_no": ("주문번호", "ordersn", "orderid"),
    "product_name": ("상품명", "품명", "productname"), "option_name": ("옵션", "옵션명", "옵션정보", "variationname"),
    "quantity": ("수량", "주문수량", "quantity"), "amount": ("결제금액", "주문금액", "판매금액", "금액"), "seller_code": ("판매자상품코드", "내상품번호", "skureferenceno", "parentskureferenceno"),
    "buyer": ("주문자", "구매자", "구매자명", "입금자"), "receiver": ("받는분", "수취인", "수취인명", "수령인", "receivername"),
    "phone": ("전화", "전화번호", "연락처", "수취인연락처", "수취인연락처1", "수취인전화번호", "휴대폰", "phonenumber"), "zipcode": ("우편번호", "zipcode"),
    "address": ("주소", "배송지", "수취인주소", "통합배송지", "배송주소", "deliveryaddress"), "request_note": ("배송메시지", "배송메세지", "요청사항", "배송요청")}
INVOICE_HEADINGS = {"key": ("주문키", "고객주문번호", "관리번호"), "order_no": ("주문번호", "상품주문번호"), "courier": ("택배사", "배송사", "택배회사"),
                    "invoice": ("송장번호", "운송장번호", "운송장", "송장", "등기번호"),
                    "receiver": ("받는분", "수취인", "수취인명", "수령인", "받는분성명", "받는사람", "수하인명"),
                    "phone": ("전화", "전화번호", "연락처", "받는분전화번호", "수취인연락처", "수취인전화번호", "수하인전화번호", "휴대폰")}
MAX_ROWS = 20000


def courier_code(value: str) -> str:
    text = str(value or "").strip()
    if text.upper() in COURIERS:
        return text.upper()
    for word, code in _COURIER_WORDS.items():
        if word in text.upper():
            return code
    raise ValueError(f"택배사 이름을 알 수 없습니다: {text[:20] or '비어 있음'}")


def clean_invoice(value) -> str:
    number = re.sub(r"[\s-]", "", _text(value))
    if not re.fullmatch(r"[0-9A-Za-z]{8,20}", number):
        raise ValueError(f"송장번호가 알맞지 않습니다: {number[:20] or '비어 있음'}")
    return number


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # Excel turns long numbers into 1234567890.0
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    return str(value).strip()


def _heading(value) -> str:
    return re.sub(r"원$", "", re.sub(r"[\s()\[\]/_.*·:-]", "", _text(value)).lower())


def read_table(data: bytes, filename: str) -> list[list]:
    if filename.lower().endswith((".xlsx", ".xlsm")):
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise ValueError("엑셀 읽기 기능이 설치되지 않았습니다. 프로그램을 껐다가 START_SHOPSOURCE.bat로 다시 켜 주세요.") from exc
        try:
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001 - damaged, locked or renamed files fail in many ways
            raise ValueError("엑셀 파일을 열지 못했습니다. 비밀번호가 걸려 있다면 풀고 다시 저장해 주세요.") from exc
        rows = [list(row) for _, row in zip(range(MAX_ROWS + 1), book.active.iter_rows(values_only=True))]
        book.close()
    elif filename.lower().endswith(".csv"):
        for encoding in ("utf-8-sig", "cp949"):
            try:
                text = data.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("파일의 글자를 읽지 못했습니다. 엑셀에서 .xlsx로 저장해 주세요.")
        rows = [row for _, row in zip(range(MAX_ROWS + 1), csv.reader(io.StringIO(text)))]
    else:
        raise ValueError("엑셀(.xlsx) 또는 CSV 파일만 읽을 수 있습니다. 예전 .xls 파일은 .xlsx로 저장해 주세요.")
    if len(rows) > MAX_ROWS:
        raise ValueError(f"한 번에 {MAX_ROWS:,}줄까지 읽을 수 있습니다. 파일을 나눠 주세요.")
    return rows


def read_rows(data: bytes, filename: str, headings: dict, required: tuple[str, ...]) -> list[dict]:
    """Find the heading row among the first ten and return one dict per filled row."""
    table = read_table(data, filename)
    best: dict[str, int] = {}
    start = 0
    for number, row in enumerate(table[:10]):
        cells = [_heading(cell) for cell in row]
        found = {}
        for field, words in headings.items():
            position = next((cells.index(word) for word in words if word in cells), None)
            if position is not None:
                found[field] = position
        if len(found) > len(best):
            best, start = found, number + 1
    missing = [headings[field][0] for field in required if field not in best]
    if missing:
        raise ValueError(f"표에서 이 제목을 찾지 못했습니다: {', '.join(missing)}")
    rows = []
    for row in table[start:]:
        values = {field: _text(row[position]) if position < len(row) else "" for field, position in best.items()}
        if any(values.values()):
            rows.append(values)
    return rows


def read_goods(data: bytes, filename: str) -> list[dict]:
    rows = []
    for row in read_rows(data, filename, GOODS_HEADINGS, ("name", "cost")):
        extra = {key: row.pop(key) for key in ("origin", "maker", "capacity", "expiry", "storage", "keywords") if row.get(key)}
        images = [part for part in re.split(r"[\s,;|]+", row.pop("images", "")) if part.startswith("http")]
        rows.append({**{key: value for key, value in row.items() if value}, "images": images, "extra": extra})
    return rows


def read_orders(data: bytes, filename: str) -> list[dict]:
    rows = read_rows(data, filename, ORDER_HEADINGS, ("line_id", "product_name", "quantity"))
    result, seen = [], {}
    for number, row in enumerate(rows, 1):
        if not row["line_id"]:
            raise ValueError(f"{number}번째 주문에 주문번호가 없습니다.")
        digits = re.sub(r"[^\d.]", "", row["quantity"])
        if not digits or float(digits) < 1:
            raise ValueError(f"{number}번째 주문의 수량이 알맞지 않습니다.")
        # One order number can cover several products; the product and option tell them apart.
        same = (row["line_id"], row["product_name"], row.get("option_name", ""))
        seen[same] = seen.get(same, 0) + 1
        amount = re.sub(r"[^\d.]", "", row.get("amount", ""))
        result.append({**row, "line_id": "|".join(same) + (f"|{seen[same]}" if seen[same] > 1 else ""),
                       "order_no": row.get("order_no") or row["line_id"],
                       "quantity": int(float(digits)), "amount": int(float(amount)) if amount else 0, "exact_amount": float(amount) if amount else 0.0, "status": "NEW", "from_file": True})
    return result


def read_invoices(data: bytes, filename: str) -> list[dict]:
    """Our own sheet, or the list a courier's program gives after booking."""
    rows = read_rows(data, filename, INVOICE_HEADINGS, ("invoice",))
    if rows and not {"key", "order_no", "receiver"} & set(rows[0]):
        raise ValueError("어느 주문의 송장인지 알 수 있는 칸이 없습니다. 주문키, 주문번호, 받는 분 가운데 하나가 있어야 합니다.")
    return rows


def write_xlsx(path: Path, headings: list[str], rows: list[list], *, title: str = "표", notes: list[str] | None = None) -> Path:
    """Every text cell is stored as text: no lost zeros, and no customer text can become a formula."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError as exc:
        raise ValueError("엑셀 만들기 기능이 설치되지 않았습니다. 프로그램을 껐다가 START_SHOPSOURCE.bat로 다시 켜 주세요.") from exc
    book = Workbook()
    sheet = book.active
    sheet.title = re.sub(r"[\\/*?:\[\]]", " ", title)[:31] or "표"
    sheet.append(headings)
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="E4EAF1")
    for row_number, row in enumerate(rows, 2):
        for column, value in enumerate(row, 1):
            cell = sheet.cell(row=row_number, column=column)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cell.value = value
            else:
                text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value if value is not None else ""))
                cell.value = text
                cell.data_type, cell.number_format = "s", "@"
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    for column, heading in enumerate(headings, 1):
        widest = max([len(heading) * 2, *(len(str(row[column - 1] or "")) for row in rows[:200])], default=10)
        sheet.column_dimensions[sheet.cell(row=1, column=column).column_letter].width = min(48, max(10, widest * 1.3))
    sheet.freeze_panes = "A2"
    if notes:
        guide = book.create_sheet("설명")
        for note in notes:
            guide.append([note])
        guide.column_dimensions["A"].width = 100
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    return path


def supplier_sheet(path: Path, orders: list[dict], supplier: str) -> Path:
    headings = ["주문키", "받는 분", "전화", "우편번호", "주소", "배송메시지", "상품명", "옵션", "수량", "공급처 상품코드", "택배사", "송장번호"]
    rows = [[f"A{order['order_id']}", order["receiver"], order["phone"], order["zipcode"], order["address"], order["request_note"],
             order["goods_name"] or order["product_name"], order["option_name"], order["quantity"] * order["units"], order["supplier_code"] or "", "", ""]
            for order in orders]
    return write_xlsx(path, headings, rows, title=supplier or "주문서", notes=[
        "택배사와 송장번호 칸을 채워 그대로 돌려주세요. 주문키는 바꾸지 마세요.",
        "이 파일에는 손님의 개인정보가 들어 있습니다. 배송에만 쓰고 끝나면 지워 주세요."])


def goods_template(path: Path) -> Path:
    return write_xlsx(path, ["상품명", "공급가", "배송비", "재고", "공급처", "공급처 상품코드", "원산지", "제조사", "용량", "소비기한",
                             "보관방법", "사진 주소", "설명", "검색어"],
                      [["예시) 제주 감귤 5kg", 15000, 3500, 50, "제주농장", "JJ-01", "제주특별자치도 서귀포시", "제주농장", "5kg",
                        "받은 뒤 7일 안에 드세요", "서늘한 곳", "https://example.com/photo.jpg", "산지에서 바로 보냅니다.", "감귤, 제주귤"]],
                      title="상품 목록", notes=["첫 줄 제목은 그대로 두고, 예시 줄은 지운 뒤 채워 주세요.", "상품명과 공급가만 있어도 됩니다.",
                                             "같은 공급처의 같은 상품코드를 다시 넣으면 공급가, 배송비, 재고만 새로 바뀝니다."])
