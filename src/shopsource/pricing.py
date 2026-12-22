"""Store selling-price policy: turns a source cost into a retail price.

A price is only computed after the operator has confirmed a policy.  An explicit
``shopify_selling_price``/``store_selling_price`` on the product always wins, and the
raw source price is never modified.
"""
from __future__ import annotations

import json
from decimal import ROUND_CEILING, Decimal

from .db import connect, init_db, utc_now

GLOBAL_SCOPE = "*"
# Fee figures are editable planning assumptions, not quoted rates of any provider.
DEFAULT_POLICY = {
    "margin_percent": 20.0,          # profit kept, as % of the selling price
    "min_profit": 5.0,               # never earn less than this per item (USD)
    "payment_fee_percent": 5.0,      # card/PayPal style percentage fee
    "payment_fee_fixed": 0.5,        # card/PayPal style per-order fee (USD)
    "platform_fee_percent": 2.0,     # Shopify fee when another payment provider is used
    "refund_buffer_percent": 3.0,    # money set aside for refunds and lost parcels
    "extra_cost": 0.0,               # shipping or packing cost per item (USD)
    "ending": 0.99,                  # 0.99 / 0.95 / 0.0
}
# Won prices end in 900 / 500 / 000.  The Korean fee figures are assumptions as well.
DEFAULT_POLICIES = {"USD": DEFAULT_POLICY, "KRW": {
    "margin_percent": 20.0, "min_profit": 3000.0, "payment_fee_percent": 4.0, "payment_fee_fixed": 0.0,
    "platform_fee_percent": 8.0, "refund_buffer_percent": 3.0, "extra_cost": 0.0, "ending": 900.0}}
# The ending repeats every dollar or every thousand won.
PRICE_STEP = {"USD": Decimal(1), "KRW": Decimal(1000)}
LABELS = {
    "margin_percent": "남길 이익 (판매가의 %)", "min_profit": "상품 1개당 최소 이익 ($)",
    "payment_fee_percent": "결제 수수료 (%)", "payment_fee_fixed": "주문당 결제 수수료 ($)",
    "platform_fee_percent": "쇼피파이 외부결제 수수료 (%)", "refund_buffer_percent": "환불 대비 (%)",
    "extra_cost": "추가 비용 ($)", "ending": "가격 끝자리",
}
LIMITS = {
    "margin_percent": (0, 80), "min_profit": (0, 1000), "payment_fee_percent": (0, 20),
    "payment_fee_fixed": (0, 10), "platform_fee_percent": (0, 20),
    "refund_buffer_percent": (0, 50), "extra_cost": (0, 1000), "ending": (0, 0.99),
}
LABELS_KRW = {**LABELS, "min_profit": "상품 1개당 최소 이익 (원)", "payment_fee_fixed": "주문당 결제 수수료 (원)",
              "platform_fee_percent": "쇼핑몰 수수료 (%)", "extra_cost": "추가 비용 (원)"}
LIMITS_KRW = {**LIMITS, "min_profit": (0, 1_000_000), "payment_fee_fixed": (0, 10_000),
              "extra_cost": (0, 1_000_000), "ending": (0, 990)}

SCHEMA = """CREATE TABLE IF NOT EXISTS store_pricing_policies (
    scope TEXT PRIMARY KEY,
    policy_json TEXT NOT NULL,
    confirmed_at TEXT NOT NULL
);"""


def _install(db=None) -> None:
    init_db(db)
    with connect(db) as con:
        con.executescript(SCHEMA)


def validate_policy(values: dict | None) -> dict:
    values = dict(values or {})
    currency = str(values.pop("currency", "USD")).upper()  # rules saved before won prices have no currency
    if currency not in DEFAULT_POLICIES:
        raise ValueError(f"지원하지 않는 돈 단위입니다: {currency}")
    labels, limits = (LABELS_KRW, LIMITS_KRW) if currency == "KRW" else (LABELS, LIMITS)
    policy = dict(DEFAULT_POLICIES[currency])
    for key, value in values.items():
        if key not in policy:
            raise ValueError(f"알 수 없는 가격 설정입니다: {key}")
        policy[key] = value
    for key, (low, high) in limits.items():
        try:
            number = float(policy[key])
        except (TypeError, ValueError):
            raise ValueError(f"숫자를 입력하세요: {labels[key]}") from None
        if not low <= number <= high:
            raise ValueError(f"{labels[key]} 값은 {low}~{high} 사이여야 합니다.")
        policy[key] = number
    if _percent_total(policy) > 90:
        raise ValueError("마진과 수수료 비율의 합이 90%를 넘을 수 없습니다.")
    return {**policy, "currency": currency}


def _percent_total(policy: dict) -> float:
    return sum(policy[key] for key in ("margin_percent", "payment_fee_percent",
                                       "platform_fee_percent", "refund_buffer_percent"))


def _scope(store_id: str | None, currency: str) -> str:
    if store_id:
        return store_id
    return GLOBAL_SCOPE if currency == "USD" else f"{GLOBAL_SCOPE}{currency}"


def channel_scope(channel: str) -> str:
    """Pass this as ``store_id`` to save one rule for a whole mall."""
    return f"@{channel}"


def cost_breakdown(cost, price, policy: dict) -> dict[str, float]:
    """Where every bit of the selling price goes; the parts add up to the price."""
    parts = {"cost": float(cost) + policy["extra_cost"],
             "payment": price * policy["payment_fee_percent"] / 100 + policy["payment_fee_fixed"],
             "platform": price * policy["platform_fee_percent"] / 100,
             "refund": price * policy["refund_buffer_percent"] / 100}
    return {**parts, "profit": price - sum(parts.values())}


def save_policy(values: dict | None = None, *, store_id: str | None = None, db=None) -> dict:
    """Persist an operator-confirmed policy, for one store or for every store."""
    policy = validate_policy(values)
    _install(db)
    with connect(db) as con:
        con.execute("""INSERT INTO store_pricing_policies(scope,policy_json,confirmed_at) VALUES(?,?,?)
            ON CONFLICT(scope) DO UPDATE SET policy_json=excluded.policy_json,confirmed_at=excluded.confirmed_at""",
            (_scope(store_id, policy["currency"]), json.dumps(policy, sort_keys=True), utc_now()))
    return policy


def get_policy(store_id: str | None = None, *, currency: str = "USD", channel: str | None = None, db=None) -> dict | None:
    """Return the rule of the store, else of its mall, else the shared one, else ``None`` (nothing confirmed)."""
    mall = channel_scope(channel) if channel else None
    shared = _scope(None, currency)
    with connect(db) as con:  # read only: callers may hold an open write transaction
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='store_pricing_policies'").fetchone():
            return None
        rows = {row["scope"]: row["policy_json"] for row in con.execute(
            "SELECT scope,policy_json FROM store_pricing_policies WHERE scope IN (?,?,?)",
            (store_id or shared, mall or shared, shared))}
    for scope in (store_id, mall, shared):
        if scope in rows:
            policy = validate_policy(json.loads(rows[scope]))
            if policy["currency"] == currency:
                return policy
    return None


def _positive(value) -> Decimal | None:
    try:
        number = Decimal(str(value))
    except (ArithmeticError, ValueError):
        return None
    return number if number.is_finite() and number > 0 else None


def compute_price(cost, policy: dict, currency: str = "USD") -> float | None:
    """Smallest price with the configured ending that keeps margin and minimum profit."""
    amount = _positive(cost)
    own = policy.get("currency", "USD")
    if amount is None or str(currency or "USD").upper() != own:
        return None  # no exchange rate is ever guessed
    number = {key: Decimal(str(value)) for key, value in policy.items() if key != "currency"}
    base = amount + number["extra_cost"] + number["payment_fee_fixed"]
    fees = (number["payment_fee_percent"] + number["platform_fee_percent"] + number["refund_buffer_percent"]) / 100
    by_margin = base / (1 - fees - number["margin_percent"] / 100)
    by_profit = (base + number["min_profit"]) / (1 - fees)
    needed, ending = max(by_margin, by_profit), number["ending"]
    step = PRICE_STEP[own]
    whole = ((needed - ending) / step).to_integral_value(rounding=ROUND_CEILING) * step
    return float((max(whole, Decimal(0)) + ending).quantize(Decimal("0.01")))


def estimate_profit(cost, price, policy: dict) -> float:
    fees = (policy["payment_fee_percent"] + policy["platform_fee_percent"] + policy["refund_buffer_percent"]) / 100
    return round(float(price) * (1 - fees) - policy["payment_fee_fixed"] - policy["extra_cost"] - float(cost), 2)


def resolve_price(raw: dict, cost, policy: dict | None, currency: str = "USD"):
    """Explicit product price first; otherwise the confirmed policy; otherwise ``None``."""
    dollars = policy is None or policy.get("currency", "USD") == "USD"  # the explicit prices are Shopify's
    explicit = raw.get("shopify_selling_price", raw.get("store_selling_price")) if dollars and isinstance(raw, dict) else None
    if explicit is not None:
        return explicit
    return compute_price(cost, policy, currency) if policy else None
