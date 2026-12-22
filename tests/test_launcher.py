from pathlib import Path


def test_batch_files_are_safe_on_korean_windows():
    for name in ("START_SHOPSOURCE.bat", "setup_windows.bat"):
        data = Path(name).read_bytes()
        assert data.isascii(), name  # cmd.exe misreads UTF-8 Korean and runs fragments as commands
    assert b"tools\\start.py" in Path("START_SHOPSOURCE.bat").read_bytes()
