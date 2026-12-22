"""One-button runner that takes many shops from Amazon collection to upload hand-off.

Every shop moves on its own.  A shop that fails is retried and then set aside while the
others continue.  All progress lives in SQLite, so closing the program loses nothing.

The runner never opens Amazon itself: the browser extension asks ``next_dispatch`` which
campaign to continue, one campaign at a time, and an Amazon confirmation page stops
collection until the operator has handled it in the browser.  How products reach a mall is
decided by the routes in ``channels``; nothing here is specific to one mall.
"""
from __future__ import annotations

import json
import logging
import math
import secrets
import threading
from datetime import datetime, timedelta, timezone

from .channels import CHANNELS, DeliveryContext, channel_of, find_route, route_labels
from .classifier import classify_store
from .db import connect, get_store, init_db, utc_now
from .pricing import get_policy, resolve_price
from .security import redact_text

logger = logging.getLogger(__name__)

SPARK = "SPARK"
SHOPIFY_DRAFT = "SHOPIFY_DRAFT"
ROUTES = route_labels()

QUEUED, COLLECTING, NEEDS_USER, UPLOAD_NEEDED, DONE, EMPTY, FAILED = (
    "QUEUED", "COLLECTING", "NEEDS_USER", "UPLOAD_NEEDED", "DONE", "EMPTY", "FAILED")
STATUS_KO = {QUEUED: "순서 대기", COLLECTING: "아마존에서 모으는 중", NEEDS_USER: "확인 필요",
             UPLOAD_NEEDED: "스파크에 올려 주세요", DONE: "완료", EMPTY: "올릴 상품 없음", FAILED: "실패"}
ACTIVE = (QUEUED, COLLECTING, NEEDS_USER)
MAX_ATTEMPTS = 3
DISPATCH_IDLE_SECONDS = 90
DEAD_KEYWORD_FAILURES = 3
EXTENSION_SILENT_SECONDS = 180
SECONDS_PER_PRODUCT = 10
MAX_PER_SHOP = 200

# One lock per process: the background loop and a button press must not work on the same shop.
_LOCK = threading.RLock()


def _seconds_since(value: str | None) -> float:
    if not value:
        return math.inf
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (datetime.now(timezone.utc) - moment).total_seconds()


class Autopilot:
    def __init__(self, db=None, *, publisher_factory=None, package_root=None, datasets_root=None):
        self.db, self.package_root, self.datasets_root = db, package_root, datasets_root
        self.publisher_factory = publisher_factory
        init_db(db)

    # ---- starting and controlling a run -------------------------------------------------

    def start(self, store_ids: list[str], *, route: str = SPARK, products_per_shop: int = 30,
              copy_to_spark: bool = False, unique_products: bool = True, upload_confirmed: bool = False,
              collect: bool = True) -> dict:
        stores = list(dict.fromkeys(str(value) for value in store_ids))
        if not stores:
            raise ValueError("실행할 샵을 1개 이상 고르세요.")
        channel, target = find_route(route)
        limit = int(products_per_shop)
        if not 1 <= limit <= MAX_PER_SHOP:
            raise ValueError(f"샵마다 올릴 상품 수는 1~{MAX_PER_SHOP}개로 정하세요.")
        for store_id in stores:
            if channel_of(get_store(store_id, self.db)) != channel.key:
                raise ValueError(f"{store_id} 샵은 {channel.label} 샵이 아닙니다.")
        if target.live:
            if not upload_confirmed:
                raise PermissionError(f"{channel.label}에 실제로 올리려면 확인이 필요합니다.")
            missing = [store_id for store_id in stores
                       if get_policy(store_id, currency=channel.currency, channel=channel.key, db=self.db) is None]
            if missing:
                raise ValueError("먼저 판매가 규칙을 저장하세요.")
        options = {"route": route, "products_per_shop": limit, "copy_to_spark": bool(copy_to_spark),
                   "unique_products": bool(unique_products), "upload_confirmed": bool(upload_confirmed), "collect": bool(collect)}
        run_id, now = "AP_" + secrets.token_hex(8), utc_now()
        with _LOCK, connect(self.db) as con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT 1 FROM autopilot_runs WHERE status IN ('RUNNING','PAUSED')").fetchone():
                raise ValueError("이미 진행 중인 작업이 있습니다. 이어서 하거나 끝낸 뒤 새로 시작하세요.")
            con.execute("INSERT INTO autopilot_runs(run_id,status,options_json,created_at,updated_at) VALUES(?,?,?,?,?)",
                        (run_id, "RUNNING", json.dumps(options), now, now))
            con.executemany("""INSERT INTO autopilot_shops(run_id,store_id,position,status,message,updated_at)
                VALUES(?,?,?,?,?,?)""", [(run_id, store_id, index, QUEUED, "차례를 기다리고 있습니다.", now)
                                         for index, store_id in enumerate(stores)])
        return self.summary(run_id)

    def latest(self) -> dict | None:
        with connect(self.db) as con:
            row = con.execute("SELECT run_id FROM autopilot_runs ORDER BY rowid DESC LIMIT 1").fetchone()
        return self.summary(row["run_id"]) if row else None

    def pause(self, run_id: str) -> dict:
        return self._set_run(run_id, "PAUSED", from_statuses=("RUNNING",))

    def resume(self, run_id: str) -> dict:
        return self._set_run(run_id, "RUNNING", from_statuses=("PAUSED",))

    def cancel(self, run_id: str) -> dict:
        """Stop the run.  Collected products and finished packages are kept."""
        return self._set_run(run_id, "CANCELLED", from_statuses=("RUNNING", "PAUSED"))

    def _set_run(self, run_id: str, status: str, *, from_statuses: tuple[str, ...]) -> dict:
        from .capture.campaign import CampaignService
        with _LOCK:
            with connect(self.db) as con:
                marks = ",".join("?" for _ in from_statuses)
                changed = con.execute(
                    f"UPDATE autopilot_runs SET status=?,updated_at=? WHERE run_id=? AND status IN ({marks})",
                    (status, utc_now(), run_id, *from_statuses)).rowcount
                shop = con.execute("SELECT * FROM autopilot_shops WHERE run_id=? AND status=?",
                                   (run_id, COLLECTING)).fetchone()
            if changed and shop and shop["campaign_id"]:
                if status == "RUNNING":
                    self._update(shop, dispatch_now=1)
                else:
                    CampaignService(self.db).action(shop["campaign_id"], "PAUSE")
        return self.summary(run_id)

    def retry(self, run_id: str, store_id: str | None = None) -> dict:
        """Put failed or empty shops (or one of them) back in the queue."""
        with _LOCK, connect(self.db) as con:
            changed = con.execute("""UPDATE autopilot_shops SET status=?,attempts=0,retry_after=NULL,campaign_id=NULL,
                message='다시 시도합니다.',updated_at=? WHERE run_id=? AND status IN (?,?) AND (? IS NULL OR store_id=?)""",
                (QUEUED, utc_now(), run_id, FAILED, EMPTY, store_id, store_id)).rowcount
            if changed:
                con.execute("UPDATE autopilot_runs SET status='RUNNING',updated_at=? WHERE run_id=? AND status!='CANCELLED'",
                            (utc_now(), run_id))
        return self.summary(run_id)

    def amazon_check_done(self, run_id: str) -> dict:
        """The operator handled the Amazon confirmation page; continue that shop."""
        from .capture.campaign import CampaignService
        with _LOCK:
            with connect(self.db) as con:
                rows = con.execute("SELECT * FROM autopilot_shops WHERE run_id=? AND status=?",
                                   (run_id, NEEDS_USER)).fetchall()
            for row in rows:
                CampaignService(self.db).action(row["campaign_id"], "RESUME")
                self._update(row, status=COLLECTING, dispatch_now=1, message="아마존 수집을 이어서 합니다.")
        return self.summary(run_id)

    # ---- upload bookkeeping ---------------------------------------------------------------

    def mark_uploaded(self, run_id: str, store_ids: list[str] | None = None) -> int:
        """Record that the operator uploaded the packages of these shops in Spark."""
        from .connectors.spark_center_package import mark_package
        with _LOCK:
            rows = self._upload_rows(run_id, store_ids)
            for row in rows:
                mark_package(row["package_id"], "UPLOADED", db=self.db)
                self._update(row, status=DONE, message="업로드 완료로 표시했습니다.")
        return len(rows)

    def discard_package(self, run_id: str, store_id: str) -> None:
        """Give up one package so that its products can be used again."""
        from .connectors.spark_center_package import mark_package
        with _LOCK:
            for row in self._upload_rows(run_id, [store_id]):
                mark_package(row["package_id"], "ARCHIVED", db=self.db)
                with connect(self.db) as con:
                    con.execute("DELETE FROM autopilot_shipments WHERE package_id=?", (row["package_id"],))
                self._update(row, status=EMPTY, message="묶음을 취소했습니다. 다시 시도하면 새로 만듭니다.")

    def _upload_rows(self, run_id, store_ids):
        with connect(self.db) as con:
            rows = con.execute("SELECT * FROM autopilot_shops WHERE run_id=? AND status=? ORDER BY position",
                               (run_id, UPLOAD_NEEDED)).fetchall()
        wanted = set(store_ids) if store_ids is not None else None
        return [row for row in rows if wanted is None or row["store_id"] in wanted]

    # ---- the engine --------------------------------------------------------------------------

    def tick(self) -> bool:
        """Advance the active run by one step.  Returns True when something moved."""
        with _LOCK:
            with connect(self.db) as con:
                run = con.execute("SELECT * FROM autopilot_runs WHERE status='RUNNING' LIMIT 1").fetchone()
                if not run:
                    return False
                rows = con.execute("SELECT * FROM autopilot_shops WHERE run_id=? AND status IN (?,?,?) ORDER BY position",
                                   (run["run_id"], *ACTIVE)).fetchall()
            if not rows:
                with connect(self.db) as con:
                    con.execute("UPDATE autopilot_runs SET status='FINISHED',updated_at=? WHERE run_id=?",
                                (utc_now(), run["run_id"]))
                return True
            options = json.loads(run["options_json"])
            busy = next((row for row in rows if row["status"] != QUEUED), None)
            if busy is not None and self._guard(busy, self._check_collection, options):
                return True
            now = utc_now()
            for row in rows:
                if row["status"] != QUEUED or (row["retry_after"] and row["retry_after"] > now):
                    continue
                if row["needs_collection"] and busy is not None:
                    continue  # Amazon is read by one shop at a time.
                return self._guard(row, self._advance, options, busy is None)
            return False

    def _guard(self, row, step, *args) -> bool:
        """Run one shop step; a failure only ever affects that shop."""
        try:
            return step(row, *args)
        except Exception as exc:  # noqa: BLE001 - isolation between shops is the point
            logger.warning("Autopilot step failed for store %s: %s", row["store_id"], redact_text(exc, limit=300))
            attempts = int(row["attempts"]) + 1
            permanent = isinstance(exc, (ValueError, KeyError, PermissionError)) or attempts >= MAX_ATTEMPTS
            wait = datetime.now(timezone.utc) + timedelta(seconds=30 * 2 ** attempts)
            self._update(row, status=FAILED if permanent else QUEUED, attempts=attempts,
                         retry_after=None if permanent else wait.isoformat(timespec="seconds"),
                         message=("실패했습니다: " if permanent else "잠시 뒤 다시 시도합니다: ") + redact_text(exc, limit=300))
            return True

    def _advance(self, row, options: dict, may_collect: bool) -> bool:
        store_id = row["store_id"]
        classify_store(store_id, self.db)
        products, reasons = self._sellable(store_id, options)
        wanted = options["products_per_shop"]
        if len(products) < wanted and not row["collected"] and options.get("collect", True):
            if not may_collect:
                self._update(row, needs_collection=1, message="아마존 수집 차례를 기다리고 있습니다.")
                return True
            return self._begin_collection(row, wanted)
        if not products:
            self._update(row, status=EMPTY, message="조건에 맞는 상품이 없습니다. " + self._explain(reasons))
            return True
        self._prepare_design(store_id)
        self._deliver(row, products[:wanted], options)
        return True

    @staticmethod
    def _explain(reasons: dict[str, int]) -> str:
        return ", ".join(f"{label} {count}개" for label, count in reasons.items() if count) or "모은 상품이 없습니다."

    # ---- collection ----------------------------------------------------------------------------

    def _begin_collection(self, row, wanted: int) -> bool:
        from .capture.campaign import CampaignService
        from .sourcing.planner import CategoryPlanner
        # Some candidates fall out on price, risk or fit, so more are read than needed.
        target = max(10, math.ceil(wanted * 1.5))
        plan = CategoryPlanner(self.db).create_plan(row["store_id"], target, mode="fast", own_keywords_only=True, advanced={
            "max_active_keywords_per_category": 10, "max_pages_per_keyword": 5, "stale_pages": 5})
        service = CampaignService(self.db)
        campaign = service.create_auto_store(plan["plan_id"])
        service.action(campaign["campaign_id"], "START")
        self._update(row, status=COLLECTING, campaign_id=campaign["campaign_id"], needs_collection=1, dispatch_now=1,
                     message=f"아마존에서 상품 {target}개를 모읍니다.")
        return True

    def _check_collection(self, row, _options: dict) -> bool:
        from .capture.campaign import CampaignService
        campaign = CampaignService(self.db).get(row["campaign_id"])
        batch = None
        if campaign["batch_run_id"]:
            with connect(self.db) as con:
                batch = con.execute("SELECT status,detail_pending,master_imported,failed_count FROM browser_batch_runs WHERE run_id=?",
                                    (campaign["batch_run_id"],)).fetchone()
        # A batch that ran out of candidates is also reported as paused; nothing is left to read then.
        exhausted = bool(campaign["search_complete"]) and (
            not campaign["unique_candidates"] or (batch is not None and not batch["detail_pending"]))
        finished = exhausted or campaign["status"] in {"READY_FOR_SPARK", "DONE", "CANCELLED"} or (
            batch is not None and batch["status"] in {"DONE", "DONE_WITH_ERRORS"})
        if finished:
            self._update(row, status=QUEUED, collected=1, needs_collection=0,
                         message=f"아마존에서 {campaign['master_imported']}개를 모았습니다.")
            return True
        if campaign["status"] == "PAUSED_NEEDS_USER" or (batch and batch["status"] == "PAUSED_NEEDS_USER"):
            if row["status"] != NEEDS_USER:
                self._update(row, status=NEEDS_USER,
                             message="아마존이 사람인지 묻고 있습니다. 크롬의 아마존 탭에서 직접 확인해 주세요.")
                return True
            return False
        if batch is None and self._skip_dead_keyword(campaign):
            return True
        read = campaign["master_imported"] or 0
        message = (f"상품 정보를 읽는 중입니다 ({read}/{campaign['unique_candidates']})." if batch
                   else f"검색하는 중입니다 ({campaign['unique_candidates']}/{campaign['candidate_target']}).")
        if message != row["message"]:
            self._update(row, message=message)
        return False

    def _skip_dead_keyword(self, campaign: dict) -> bool:
        """Give up a search phrase whose result page failed to load several times in a row."""
        from .capture.campaign import CampaignService
        failures = 0
        for event in campaign["events"]:  # newest first
            if event["event_type"] in {"SEARCH_PAGE_CAPTURED", "KEYWORD_SKIPPED", "CAMPAIGN_CREATED"}:
                break
            failures += event["event_type"] in {"SEARCH_RESULTS_NOT_READY", "SEARCH_CAPTURE_ERROR"}
        service, campaign_id = CampaignService(self.db), campaign["campaign_id"]
        instruction = service.next_search(campaign_id) if failures >= DEAD_KEYWORD_FAILURES else None
        if instruction is None:
            return False
        with connect(self.db) as con:
            con.execute("""UPDATE sourcing_campaign_keywords SET exhausted=1,exhaustion_reason='NO_RESULTS',updated_at=?
                WHERE campaign_id=? AND keyword=?""", (utc_now(), campaign_id, instruction["keyword"]))
            service._event(con, campaign_id, "KEYWORD_SKIPPED", {"keyword": instruction["keyword"]})
            left = con.execute("SELECT 1 FROM sourcing_campaign_keywords WHERE campaign_id=? AND exhausted=0 LIMIT 1",
                               (campaign_id,)).fetchone()
            if not left:
                con.execute("UPDATE sourcing_campaigns SET search_complete=1 WHERE campaign_id=?", (campaign_id,))
            con.execute("UPDATE autopilot_shops SET dispatch_now=1 WHERE campaign_id=? AND status=?",
                        (campaign_id, COLLECTING))
        if not left and campaign["unique_candidates"]:
            service.action(campaign_id, "RESUME")  # moves on to the detail pages of what was found
        return True

    def next_dispatch(self) -> dict:
        """Tell the browser extension which campaign to (re)start, if any."""
        with _LOCK:
            now = utc_now()
            with connect(self.db) as con:
                con.execute("""INSERT INTO app_settings(setting_key,setting_value,updated_at) VALUES('extension_seen_at',?,?)
                    ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value,updated_at=excluded.updated_at""",
                    (now, now))
                row = con.execute("""SELECT s.* FROM autopilot_shops s JOIN autopilot_runs r ON r.run_id=s.run_id
                    WHERE r.status='RUNNING' AND s.status=? LIMIT 1""", (COLLECTING,)).fetchone()
                if row is None:
                    return {"campaign_id": None}
                last = con.execute("""SELECT MAX(moment) FROM (
                    SELECT MAX(created_at) moment FROM sourcing_campaign_events WHERE campaign_id=? UNION ALL
                    SELECT MAX(e.created_at) FROM browser_batch_events e JOIN sourcing_campaigns c
                      ON c.batch_run_id=e.batch_run_id WHERE c.campaign_id=?)""",
                    (row["campaign_id"], row["campaign_id"])).fetchone()[0]
            quiet = min(_seconds_since(last), _seconds_since(row["dispatched_at"]))
            if not row["dispatch_now"] and quiet < DISPATCH_IDLE_SECONDS:
                return {"campaign_id": None}
            self._update(row, dispatch_now=0, dispatched_at=now)
            return {"campaign_id": row["campaign_id"]}

    # ---- choosing products ------------------------------------------------------------------------

    def _sellable(self, store_id: str, options: dict) -> tuple[list[dict], dict[str, int]]:
        channel = CHANNELS[channel_of(get_store(store_id, self.db))]
        currency = channel.currency
        policy = get_policy(store_id, currency=currency, channel=channel.key, db=self.db)
        with connect(self.db) as con:
            rows = con.execute("""SELECT p.id,p.asin,p.title,p.price,p.currency,p.raw_json,d.final_status,d.fit_score,
                p.rating,p.review_count FROM products p JOIN store_product_decisions d ON d.product_id=p.id AND d.store_id=?
                WHERE p.archived=0 ORDER BY d.fit_score DESC,p.review_count DESC,p.id""", (store_id,)).fetchall()
            taken_rows = con.execute("SELECT store_id,asin FROM autopilot_shipments").fetchall()
        mine = {row["asin"] for row in taken_rows if row["store_id"] == store_id}
        others = {row["asin"] for row in taken_rows} - mine if options["unique_products"] else set()
        chosen: list[dict] = []
        reasons = {"이미 올린 상품": 0, "다른 샵에서 쓰는 상품": 0, "가격이 범위 밖": 0,
                   "분야가 다르거나 확인 필요": 0, "판매 제한": 0, "가격 정보 없음": 0}
        for row in rows:
            status = row["final_status"]
            if status == "RESTRICTED":
                reasons["판매 제한"] += 1
            elif status == "REVIEW":
                reasons["분야가 다르거나 확인 필요"] += 1
            elif status != "PRIMARY":
                reasons["가격이 범위 밖"] += 1
            elif row["asin"] in mine:
                reasons["이미 올린 상품"] += 1
            elif row["asin"] in others:
                reasons["다른 샵에서 쓰는 상품"] += 1
            elif not row["price"] or str(row["currency"]).upper() != currency:
                reasons["가격 정보 없음"] += 1
            else:
                item = {key: row[key] for key in ("id", "asin", "title", "price")}
                item["selling_price"] = resolve_price(json.loads(row["raw_json"] or "{}"), row["price"], policy, row["currency"])
                chosen.append(item)
        return chosen, reasons

    # ---- design and delivery ---------------------------------------------------------------------------

    def _prepare_design(self, store_id: str) -> None:
        """Create a first brand profile and collection plan; never replaces existing ones."""
        from .brand_automation import brand_profile_from_store, get_brand_profile
        from .collection_planner import CollectionPlanner
        try:
            if get_brand_profile(store_id, db=self.db) is None:
                brand_profile_from_store(store_id, db=self.db)
            planner = CollectionPlanner(self.db)
            if planner._latest_plan(store_id) is None:
                planner.create_plan(store_id)
        except Exception as exc:  # noqa: BLE001 - a missing draft design must not hold products back
            logger.warning("Design draft skipped for store %s: %s", store_id, redact_text(exc, limit=300))

    def _deliver(self, row, products: list[dict], options: dict) -> None:
        """Hand the products to the chosen route; everything mall-specific happens there."""
        _channel, route = find_route(options["route"])
        context = DeliveryContext(self.db, self.package_root, self.datasets_root, self.publisher_factory)
        done = route.deliver(context, row["store_id"], products, options)
        self._record_shipments(row, done.shipped, done.reference)
        self._update(row, status=UPLOAD_NEEDED if done.needs_upload else DONE,
                     package_id=done.reference if done.needs_upload else row["package_id"],
                     product_count=len(done.shipped), result_json=json.dumps(done.result, ensure_ascii=False),
                     message=done.message)

    def _record_shipments(self, row, products: list[dict], package_id: str) -> None:
        now = utc_now()
        with connect(self.db) as con:
            con.executemany("""INSERT OR IGNORE INTO autopilot_shipments(store_id,asin,package_id,run_id,created_at)
                VALUES(?,?,?,?,?)""", [(row["store_id"], item["asin"], package_id, row["run_id"], now) for item in products])

    # ---- reporting ---------------------------------------------------------------------------------------

    def _update(self, row, **values) -> None:
        values["updated_at"] = utc_now()
        columns = ",".join(f"{key}=?" for key in values)
        with connect(self.db) as con:
            con.execute(f"UPDATE autopilot_shops SET {columns} WHERE run_id=? AND store_id=?",
                        (*values.values(), row["run_id"], row["store_id"]))

    def extension_seen(self) -> bool:
        with connect(self.db) as con:
            row = con.execute("SELECT setting_value FROM app_settings WHERE setting_key='extension_seen_at'").fetchone()
        return bool(row) and _seconds_since(row["setting_value"]) < EXTENSION_SILENT_SECONDS

    def summary(self, run_id: str) -> dict:
        with connect(self.db) as con:
            run = con.execute("SELECT * FROM autopilot_runs WHERE run_id=?", (run_id,)).fetchone()
            if not run:
                raise KeyError(run_id)
            rows = con.execute("""SELECT a.*,s.store_name,s.profile_json FROM autopilot_shops a
                JOIN stores s ON s.store_id=a.store_id WHERE a.run_id=? ORDER BY a.position""", (run_id,)).fetchall()
        options, shops, counts = json.loads(run["options_json"]), [], {}
        for row in rows:
            shop = dict(row)
            profile, result = json.loads(shop.pop("profile_json")), json.loads(shop.pop("result_json"))
            shop.update(status_ko=STATUS_KO[row["status"]], niche=profile.get("niche_label_ko", ""),
                        folder=result.get("folder", ""), dataset_id=result.get("dataset_id", ""))
            shops.append(shop)
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        remaining = sum(counts.get(status, 0) for status in ACTIVE)
        to_collect = sum(1 for shop in shops if shop["status"] in ACTIVE and not shop["collected"])
        per_shop = max(10, math.ceil(options["products_per_shop"] * 1.5)) * SECONDS_PER_PRODUCT
        return {"run_id": run_id, "status": run["status"], "options": options, "shops": shops, "counts": counts,
                "total": len(shops), "remaining": remaining, "progress": (len(shops) - remaining) / max(1, len(shops)),
                "products": sum(int(shop["product_count"]) for shop in shops),
                "estimated_minutes": math.ceil(to_collect * per_shop / 60),
                "extension_needed": run["status"] == "RUNNING" and counts.get(COLLECTING, 0) > 0
                                    and not self.extension_seen()}


class AutopilotLoop:
    """Background thread that keeps the active run moving while the program is open."""

    def __init__(self, autopilot: Autopilot | None = None, interval: float = 3.0):
        self.autopilot, self.interval = autopilot or Autopilot(), interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="shopsource-autopilot", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                moved = self.autopilot.tick()
            except Exception as exc:  # noqa: BLE001 - e.g. a briefly locked database
                logger.warning("Autopilot loop error: %s", redact_text(exc, limit=300))
                moved = False
            self._stop.wait(0.05 if moved else self.interval)
