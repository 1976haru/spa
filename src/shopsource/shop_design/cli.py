"""The official Shopify CLI as the bridge to a shop.

The operator signs in once in a browser window that Shopify opens.  Sign-in data stays with the CLI;
this program never sees or stores a password or token.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from ..security import redact_text

SCOPES = ("read_products", "write_products", "read_publications", "write_publications", "write_content", "write_files", "write_inventory")
LOGIN_NEEDED = "쇼피파이 로그인이 필요합니다. [쇼피파이 로그인]을 눌러 주세요."
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_NEW_WINDOW = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)


class LoginNeeded(RuntimeError):
    def __init__(self, message: str = LOGIN_NEEDED):
        super().__init__(message)


def shop_domain(text: str) -> str:
    """Accept what people copy: the admin address, the shop address or just the name."""
    value = str(text or "").strip().lower()
    admin = re.search(r"admin\.shopify\.com/store/([a-z0-9][a-z0-9-]*)", value)
    name = admin.group(1) if admin else re.sub(r"^https?://", "", value).split("/")[0].removesuffix(".myshopify.com")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", name):
        raise ValueError("샵 주소를 다시 확인해 주세요. 쇼피파이 관리자 화면의 인터넷 주소를 그대로 붙여 넣으면 됩니다.")
    return name + ".myshopify.com"


def installed() -> str:
    return shutil.which("shopify") or ""


def _run(args: list[str], timeout: int = 60) -> str:
    program = installed()
    if not program:
        raise RuntimeError("쇼피파이 공식 연결 프로그램이 없습니다. [디자인 파일 받기]로도 올릴 수 있습니다.")
    try:
        done = subprocess.run([program, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW, env={**os.environ, "CI": "1", "NO_COLOR": "1"})
    except subprocess.TimeoutExpired:
        raise RuntimeError("쇼피파이가 오래 대답하지 않습니다. 잠시 뒤에 다시 눌러 주세요.") from None
    if done.returncode:
        text = f"{done.stdout}\n{done.stderr}"
        said = [str(row["error"].get("message")) for row in _documents(text) if isinstance(row, dict) and isinstance(row.get("error"), dict)]
        text = " ".join((said[0] if said else re.sub(r"[│╭╮╰╯─]+", " ", text)).split())
        if re.search(r"log ?in|authenticat|authoriz|stored auth|store auth|expired|no.input", text, re.I):
            raise LoginNeeded()
        raise RuntimeError("쇼피파이가 거절했습니다. " + redact_text(text, limit=300))
    return done.stdout


def _documents(text: str) -> list:
    """JSON values in the output, without the progress lines the CLI mixes in."""
    found, place, decoder = [], 0, json.JSONDecoder()
    while place < len(text):
        if text[place] in "{[":
            try:
                value, place = decoder.raw_decode(text, place)
            except ValueError:
                place += 1
                continue
            if not (isinstance(value, dict) and value.get("type") in {"progress", "diagnostic"}):
                found.append(value)
        else:
            place += 1
    return found


def _json(text: str):
    found = _documents(text)
    if not found:
        raise RuntimeError("쇼피파이의 대답을 읽지 못했습니다.")
    return found[0]


def sessions() -> dict[str, bool]:
    """Shops signed in on this computer, and whether each sign-in still works."""
    if not installed():
        return {}
    result = {}
    for row in _json(_run(["store", "auth", "list", "--json"], 30)).get("sessions") or []:
        until = max((str(row.get(key) or "") for key in ("expiresAt", "refreshTokenExpiresAt")), default="")
        try:
            alive = not until or datetime.fromisoformat(until.replace("Z", "+00:00")) > datetime.now(timezone.utc)
        except ValueError:
            alive = False
        if row.get("store"):
            result[row["store"]] = alive and set(SCOPES) <= _with_reads(row.get("scopes") or [])
    return result


def _with_reads(scopes) -> set[str]:
    """Shopify lists only the write scope; it includes reading."""
    return set(scopes) | {scope.replace("write_", "read_", 1) for scope in scopes}


def open_login(domain: str) -> None:
    """Open a window where Shopify itself asks the operator to sign in and approve."""
    domain, program = shop_domain(domain), installed()
    if not program:
        raise RuntimeError("쇼피파이 공식 연결 프로그램이 없습니다.")
    lines = ["@echo off", "chcp 65001 >nul", "title 쇼피파이 로그인",
             "echo 인터넷 창이 열리면 쇼피파이에 로그인하고 [설치] 또는 [승인]을 눌러 주세요.", "echo.",
             f'call "{program}" store auth --store {domain} --scopes {",".join(SCOPES)}',
             "echo.", "echo 한 번 더 확인합니다. 화면에 나온 안내대로 아무 키나 누르고 로그인해 주세요.", "echo.",
             f'call "{program}" theme list --store {domain}',
             "echo.", "echo 끝났습니다. 이 창을 닫고 통합쇼핑몰 화면으로 돌아가세요.", "pause"]
    script = Path(tempfile.mkdtemp(prefix="shopsource-login-")) / "login.cmd"
    script.write_text("\r\n".join(lines), encoding="utf-8")
    subprocess.Popen(["cmd.exe", "/c", str(script)], creationflags=_NEW_WINDOW)


def themes(domain: str) -> list[dict]:
    return _json(_run(["theme", "list", "--store", shop_domain(domain), "--json", "--no-input"], 60))


def push_theme(domain: str, folder: Path, name: str) -> dict:
    """Upload as a theme visitors cannot see.  The theme they see now is never touched."""
    domain = shop_domain(domain)
    label = re.sub(r"[^A-Za-z0-9 -]", "", name).strip()[:36] or "My shop"
    label = f"{label} {datetime.now():%m%d-%H%M}"
    reply = _json(_run(["theme", "push", "--unpublished", "--theme", label, "--store", domain, "--path", str(folder), "--json", "--no-input"], 300))
    theme = reply.get("theme") or {}
    if not theme.get("id"):
        raise RuntimeError("디자인을 올렸는지 확인하지 못했습니다. 쇼피파이의 [온라인 스토어 > 테마]를 봐 주세요.")
    if theme.get("errors"):
        raise RuntimeError("디자인 파일 일부를 쇼피파이가 받지 않았습니다. " + redact_text(theme["errors"], limit=300))
    store = domain.removesuffix(".myshopify.com")
    return {"id": str(theme["id"]), "name": label, "preview": f"https://{domain}/?preview_theme_id={theme['id']}",
            "editor": f"https://admin.shopify.com/store/{store}/themes/{theme['id']}/editor"}


def publish_theme(domain: str, theme_id: str) -> None:
    if not re.fullmatch(r"\d+", str(theme_id)):
        raise ValueError("디자인 번호가 올바르지 않습니다.")
    _run(["theme", "publish", "--theme", str(theme_id), "--store", shop_domain(domain), "--force", "--no-input"], 90)


def execute(domain: str, query: str, variables: dict | None = None, version: str = "") -> dict:
    """One Admin API request through the CLI's own sign-in."""
    with tempfile.TemporaryDirectory(prefix="shopsource-") as folder:
        question, values, answer = (Path(folder) / name for name in ("query.graphql", "values.json", "answer.json"))
        question.write_text(query, encoding="utf-8")
        values.write_text(json.dumps(variables or {}), encoding="utf-8")
        args = ["store", "execute", "--store", shop_domain(domain), "--query-file", str(question), "--variable-file", str(values),
                "--output-file", str(answer), "--json", "--no-input"]
        if version:
            args += ["--version", version]
        if re.match(r"\s*mutation\b", query):
            args.append("--allow-mutations")
        for attempt in range(3):
            try:
                output = _run(args, 90)
                break
            except LoginNeeded:
                raise
            except RuntimeError as exc:
                # A change that failed half way may have happened; only a refused one is safe to repeat.
                again = r"throttl" if "--allow-mutations" in args else r"throttl|\b50[0234]\b"
                if attempt == 2 or not re.search(again, str(exc), re.I):
                    raise
                time.sleep(2 * (attempt + 1))
        reply = json.loads(answer.read_text(encoding="utf-8")) if answer.is_file() else _json(output)
    return reply.get("data", reply) or {}


class CliToken(str):
    """Stands where a token is expected and sends the request through the CLI instead."""
    def __new__(cls):
        return super().__new__(cls, "shopify-cli")

    @staticmethod
    def run(domain: str, query: str, variables: dict | None, version: str) -> dict:
        return execute(domain, query, variables, version)
