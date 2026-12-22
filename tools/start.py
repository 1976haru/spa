"""Beginner launcher: prepare the private environment once, then open the program.

Runs on the system Python with the standard library only.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def main() -> int:
    if sys.version_info < (3, 11):
        print(f"파이썬이 오래되었습니다 ({sys.version.split()[0]}). https://www.python.org/downloads/ 에서 새 버전을 설치하세요.")
        return 1
    if not PYTHON.exists():
        print("처음 실행입니다. 필요한 프로그램을 준비합니다. 몇 분 걸릴 수 있습니다.", flush=True)
        if subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], cwd=ROOT).returncode:
            print("준비하지 못했습니다. 이 폴더에 쓸 수 있는지 확인하고 다시 실행하세요.")
            return 1
    ready = subprocess.run([str(PYTHON), "-c", "import shopsource, nicegui, PIL, rapidfuzz, keyring, bcrypt, openpyxl, liquid"],
                           cwd=ROOT, capture_output=True).returncode == 0
    if not ready:
        print("필요한 프로그램을 내려받는 중입니다.", flush=True)
        if subprocess.run([str(PYTHON), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                           "-e", ".[ui,similarity,credentials,malls]"], cwd=ROOT).returncode:
            print("내려받지 못했습니다. 인터넷 연결을 확인하고 다시 실행하세요.")
            return 1
    print("ShopSource를 시작합니다. 잠시 뒤 브라우저가 열립니다. 이 창은 닫지 마세요.", flush=True)
    code = subprocess.run([str(PYTHON), "-m", "shopsource.ui.v2", *sys.argv[1:]], cwd=ROOT).returncode
    if code:
        print("프로그램이 멈췄습니다. 이미 켜져 있다면 브라우저에서 http://127.0.0.1:8081 을 여세요.")
    return code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
