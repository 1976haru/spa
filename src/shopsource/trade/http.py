"""One small HTTPS client for the mall connections, plus local key storage.

Request bodies and keys are never logged.  ``MallError.unsure`` is True when a request may
have reached the mall although no answer came back, so callers never blindly send it again.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field

KEYRING_SERVICE = "ShopSource Studio Malls"
MAX_REPLY = 30_000_000


class MallError(RuntimeError):
    def __init__(self, message: str, code: str = "", status: int = 0, unsure: bool = False):
        super().__init__(message)
        self.code, self.status, self.unsure = code, status, unsure


@dataclass
class NeedsInput(ValueError):
    """The mall asks for details only the operator can give."""
    fields: list[dict] = field(default_factory=list)      # {"name", "choices", "units"}

    def __str__(self) -> str:
        return "쇼핑몰이 이 정보를 더 물어봅니다: " + ", ".join(item["name"] for item in self.fields)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # keys must not follow a redirect to another host
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def send(method: str, url: str, headers: dict, body: bytes | None, timeout: float = 30) -> tuple[int, bytes]:
    """Real network transport.  Tests hand the connectors a function with the same signature."""
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with _OPENER.open(request, timeout=timeout) as reply:
            return reply.status, reply.read(MAX_REPLY)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(MAX_REPLY)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MallError("쇼핑몰에서 대답이 오지 않았습니다. 인터넷 연결을 확인해 주세요.", "NETWORK", unsure=method != "GET") from exc


def decode(status: int, raw: bytes, method: str = "GET") -> dict:
    try:
        data = json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except (UnicodeDecodeError, ValueError):
        data = {}
        if status < 300:
            raise MallError("쇼핑몰의 대답을 읽지 못했습니다.", "BAD_REPLY", status, unsure=method != "GET") from None
    if status < 300:
        return data if isinstance(data, dict) else {"data": data}
    data = data if isinstance(data, dict) else {}
    details = "; ".join(str(item.get("message") or item.get("name") or "") for item in data.get("invalidInputs") or [] if isinstance(item, dict))
    message = " ".join(part for part in (str(data.get("message") or ""), details) if part)[:600]
    raise MallError(message or f"쇼핑몰이 요청을 받지 않았습니다. (오류 {status})", str(data.get("code") or ""), status,
                    unsure=status >= 500 and method != "GET")


# ---- keys: Windows Credential Manager only --------------------------------------------------------

def _keyring():
    from ..shopify_auth import _keyring as checked
    try:
        return checked()
    except RuntimeError as exc:
        raise MallError("이 컴퓨터의 Windows 자격 증명 관리자를 쓸 수 없어 키를 저장하지 않았습니다.") from exc


def save_keys(channel: str, access: str, secret: str) -> None:
    access, secret = access.strip(), secret.strip()
    if not access or not secret:
        raise MallError("두 칸을 모두 넣어 주세요.")
    _keyring().set_password(KEYRING_SERVICE, channel, json.dumps({"access": access, "secret": secret}))


def load_keys(channel: str) -> dict | None:
    try:
        raw = _keyring().get_password(KEYRING_SERVICE, channel)
        keys = json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001 - a missing backend simply means "not connected"
        return None
    return keys if keys and keys.get("access") and keys.get("secret") else None


def delete_keys(channel: str) -> None:
    if load_keys(channel):
        _keyring().delete_password(KEYRING_SERVICE, channel)


def my_address() -> str:
    """The public address malls see.  Asked only when the operator presses the button."""
    status, raw = send("GET", "https://api.ipify.org", {"User-Agent": "python"}, None, 10)
    address = raw.decode("ascii", "ignore").strip()
    if status != 200 or not 7 <= len(address) <= 45:
        raise MallError("인터넷 주소를 확인하지 못했습니다.")
    return address
