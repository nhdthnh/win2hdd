"""Tự cập nhật từ GitHub Releases.

Mỗi bản phát hành có tag vX.Y.Z và file WinRescue.exe. GitHub tự tính SHA256 cho file đính kèm
(trường "digest"), tool chỉ chấp nhận bản tải về khớp mã băm đó.
Exe đang chạy không ghi đè được nhưng đổi tên được: đổi bản cũ thành .old, đặt bản mới vào chỗ cũ,
mở bản mới rồi thoát. Bản mới xóa .old khi khởi động.
"""
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import VERSION, net
from .util import ToolError, log

REPO = "nhdthnh/win2hdd"
ASSET = "WinRescue.exe"
PAGE = f"https://github.com/{REPO}/releases"


def ver(s) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(s))[:3])


def exe() -> Path | None:
    return Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None


def check() -> dict | None:
    """Bản mới hơn bản đang chạy, hoặc None. Lỗi mạng ném ToolError."""
    rel = net.get_json(f"https://api.github.com/repos/{REPO}/releases/latest")
    if rel.get("draft") or rel.get("prerelease") or ver(rel.get("tag_name")) <= ver(VERSION):
        return None
    a = next((x for x in rel.get("assets", ()) if x.get("name") == ASSET), None)
    dig = (a or {}).get("digest") or ""
    if not a or not dig.startswith("sha256:"):
        log(f"Bản {rel.get('tag_name')} không có {ASSET} kèm mã băm, bỏ qua")
        return None
    return {"version": rel["tag_name"].lstrip("v"), "notes": (rel.get("body") or "").strip(),
            "url": a["browser_download_url"], "size": a["size"], "sha256": dig[7:]}


def apply(info, on_pct=None, on_info=None, cancel=None):
    """Tải và thay exe. Trả về đường dẫn exe mới; gọi restart() để chuyển sang."""
    cur = exe()
    if not cur:
        raise ToolError("Chỉ cập nhật được khi chạy từ WinRescue.exe.")
    new = cur.with_name(cur.stem + ".new.exe")
    old = cur.with_name(cur.stem + ".old.exe")
    net.download(info["url"], new, on_pct, on_info, cancel, sha256=info["sha256"], size=info["size"])
    try:   # cấu hình nằm trong luồng phụ của exe; chuyển sang bản mới
        with open(f"{cur}:settings", "rb") as f:
            data = f.read()
        with open(f"{new}:settings", "wb") as f:
            f.write(data)
    except OSError:
        pass
    try:
        if old.exists():
            old.unlink()
        os.replace(cur, old)
    except OSError as e:
        new.unlink(missing_ok=True)
        raise ToolError(f"Không thay được file tool (USB chống ghi?): {e}")
    try:
        os.replace(new, cur)
    except OSError as e:
        os.replace(old, cur)
        raise ToolError(f"Không thay được file tool: {e}")
    log(f"Đã cập nhật lên {info['version']}")
    return cur


def restart(path):
    # Bản mới phải tự giải nén riêng, không dùng lại thư mục tạm của tiến trình này
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen([str(path)], cwd=str(Path(path).parent), env=env, close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


def cleanup():
    """Xóa bản cũ còn sót sau khi cập nhật (bản cũ có thể chưa thoát hẳn nên thử lại vài lần)."""
    cur = exe()
    if not cur:
        return

    def work():
        for f in (cur.with_name(cur.stem + ".old.exe"), cur.with_name(cur.stem + ".new.exe.part")):
            for _ in range(30):
                try:
                    f.unlink(missing_ok=True)
                    break
                except OSError:
                    time.sleep(1)
    threading.Thread(target=work, daemon=True).start()
