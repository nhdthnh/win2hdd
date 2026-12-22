"""Tiện ích chung: chạy lệnh, quyền admin, đường dẫn, nhật ký."""
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

NO_WINDOW = 0x08000000


class ToolError(Exception):
    """Lỗi có thông điệp sẵn sàng hiển thị cho người dùng."""


class Cancelled(Exception):
    pass


def app_dir() -> Path:
    """Thư mục chứa exe (trên USB); là nơi lưu cấu hình và kho phần mềm."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def res(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "wr" / name


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def in_winpe() -> bool:
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                       r"SYSTEM\CurrentControlSet\Control\MiniNT"))
        return True
    except OSError:
        return False


def is_uefi() -> bool:
    kind = ctypes.c_uint(0)
    if ctypes.windll.kernel32.GetFirmwareType(ctypes.byref(kind)):
        return kind.value == 2
    return os.environ.get("firmware_type", "").upper() == "UEFI"


def system_drive() -> str:
    return os.environ.get("SystemDrive", "C:")[:1].upper()


_log_lock = threading.Lock()
_log_buf = deque(maxlen=2000)
_log_live = False


def log(msg: str):
    """Ghi nhớ trong RAM; chỉ ra file sau khi keep_log() được gọi."""
    with _log_lock:
        _log_buf.append(time.strftime("%Y-%m-%d %H:%M:%S ") + msg)
        if _log_live:
            _flush_log()


def keep_log(live=False):
    """Ghi log ra Apps/WinRescue.log: khi có lỗi, hoặc ghi liền tay (live) trong lúc cài Windows."""
    global _log_live
    with _log_lock:
        _log_live = _log_live or live
        _flush_log()


def _flush_log():
    try:
        d = app_dir() / "Apps"
        d.mkdir(exist_ok=True)
        with open(d / "WinRescue.log", "a", encoding="utf-8") as f:
            f.writelines(x + "\n" for x in _log_buf)
        _log_buf.clear()
    except OSError:
        pass  # USB chống ghi: không được làm hỏng tác vụ chính


def human(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024


def _decode(b: bytes) -> str:
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("oem", "replace")


_PCT = re.compile(rb"(\d{1,3})(?:[.,]\d+)?\s?%")


def run(cmd, check=True, on_pct=None, on_line=None, ok=(0,), cancel=None, stdin=None, secret=False) -> str:
    """Chạy lệnh, trả về stdout+stderr. on_pct(0..100) nhận tiến độ kiểu DISM."""
    shown = cmd if isinstance(cmd, str) else subprocess.list2cmdline([str(c) for c in cmd])
    log("RUN " + ("<lệnh ẩn>" if secret else shown))
    try:
        p = subprocess.Popen(cmd if isinstance(cmd, str) else [str(c) for c in cmd],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
                             creationflags=NO_WINDOW)
    except OSError as e:
        raise ToolError(f"Không chạy được lệnh: {shown}\n{e}")
    if stdin:
        p.stdin.write(stdin.encode("oem", "replace"))
        p.stdin.close()
    out, line = bytearray(), bytearray()

    def flush():
        if line:
            m = _PCT.findall(bytes(line))
            if m and on_pct:
                on_pct(min(100, int(m[-1])))
            if on_line:
                on_line(_decode(bytes(line)).rstrip())
            line.clear()

    while True:
        chunk = p.stdout.read1(4096)
        if not chunk:
            break
        out += chunk
        for b in chunk:
            if b in (10, 13):
                flush()
            else:
                line.append(b)
        if cancel and cancel():
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)],
                           capture_output=True, creationflags=NO_WINDOW)
            p.wait()
            raise Cancelled()
    flush()
    code = p.wait()
    text = _decode(bytes(out))
    if code not in ok:
        log(f"EXIT {code}\n" + text[-3000:])
        if check:
            tail = "\n".join([x for x in text.splitlines() if x.strip()][-6:])
            name = "Lệnh" if secret else Path(shown.split()[0].strip('"')).name
            raise ToolError(f"{name} báo lỗi (mã {code}):\n{tail}")
    return text


def diskpart(*lines) -> str:
    """Chạy diskpart bằng file script; diskpart trả mã khác 0 khi có lệnh hỏng."""
    import tempfile
    fd, name = tempfile.mkstemp(suffix=".txt", prefix="wr_dp_")
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write("\n".join(lines) + "\nexit\n")
    log("DISKPART " + " | ".join(lines))
    try:
        return run(["diskpart", "/s", name])
    finally:
        os.unlink(name)


def powershell(script: str, check=True, secret=False) -> str:
    import base64
    script = ("$ProgressPreference='SilentlyContinue';"
              "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script)
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    return run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-EncodedCommand", enc], check=check, secret=secret)


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _settings_paths():
    """Nơi lưu cấu hình: luồng phụ NTFS gắn vào chính file exe (không hiện thành file riêng).

    USB FAT32/exFAT không có luồng phụ nên dùng file trong thư mục Apps.
    """
    if getattr(sys, "frozen", False):
        yield Path(sys.executable).resolve().as_posix() + ":settings"
    yield str(app_dir() / "Apps" / "settings.json")


def load_settings() -> dict:
    old = app_dir() / "settings.json"          # bản 1.0.0 để file này cạnh exe
    for p in (str(old), *_settings_paths()):
        d = load_json(p, None)
        if isinstance(d, dict):
            if p == str(old):
                try:
                    save_settings(d)
                    old.unlink()
                except OSError as e:
                    log(f"Chưa chuyển được settings.json vào tool: {e}")
            return d
    return {}


def save_settings(data: dict):
    err = None
    for p in _settings_paths():
        try:
            if p.endswith(".json"):
                os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            if load_json(p, None) == data:
                return
        except OSError as e:
            err = e
    raise err or OSError("ghi xong nhưng đọc lại không khớp")


def _profile_dir() -> Path:
    return app_dir() / "Apps" / "profiles"


def _profile_file(name: str) -> Path:
    safe = re.sub(r'[\\/:*?"<>|]', "_", name.strip()).strip(" .")
    if not safe:
        raise ToolError("Tên cấu hình không hợp lệ.")
    return _profile_dir() / f"{safe[:60]}.json"


def list_profiles() -> list:
    """Cấu hình đã lưu trên USB (Apps\\profiles), để dùng lại cho máy khác."""
    d = _profile_dir()
    return sorted((p.stem for p in d.glob("*.json")), key=str.lower) if d.is_dir() else []


def save_profile(name: str, data: dict):
    f = _profile_file(name)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")


def load_profile(name: str) -> dict:
    d = load_json(_profile_file(name), None)
    if not isinstance(d, dict):
        raise ToolError(f"Không đọc được cấu hình '{name}'.")
    return d


class SafeReader:
    """Đọc file nguồn trên USB. USB chập chờn thì chờ nó nối lại rồi đọc tiếp đúng chỗ dang dở.

    Windows báo mất thiết bị bằng EACCES/EINVAL, nên không dựa vào mã lỗi để phân biệt.
    """
    WAIT = 90

    def __init__(self, path):
        self.path, self.pos = str(path), 0
        self.f = open(self.path, "rb")
        st = os.fstat(self.f.fileno())
        self.mark = (st.st_size, st.st_mtime_ns)

    def seek(self, pos):
        self.pos = pos

    def read(self, n=-1):
        end = None
        while True:
            try:
                if self.f is None:
                    f = open(self.path, "rb")
                    st = os.fstat(f.fileno())
                    if (st.st_size, st.st_mtime_ns) != self.mark:
                        f.close()
                        raise ToolError(f"File {self.path} đã bị thay đổi trong lúc chép.")
                    self.f = f
                    log("Đã nối lại được nguồn, đọc tiếp")
                self.f.seek(self.pos)
                b = self.f.read(n)
                self.pos += len(b)
                return b
            except OSError as e:
                if end is None:
                    end = time.time() + self.WAIT
                    log(f"Mất kết nối khi đọc {self.path} tại {self.pos}: {e}. Chờ nối lại")
                self.close()
                if time.time() > end:
                    raise ToolError(f"Không đọc được {self.path}.\nUSB/ổ chứa file bị ngắt kết nối hoặc bị lỗi. "
                                    "Hãy cắm sang cổng khác, hoặc chép file sang ổ cứng rồi chọn lại.")
                time.sleep(2)

    def close(self):
        f, self.f = self.f, None
        if f:
            try:
                f.close()
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def copy_stream(src, dst_path, total, on_pct=None, cancel=None):
    done = 0
    with open(dst_path, "wb") as d:
        while True:
            if cancel and cancel():
                raise Cancelled()
            b = src.read(4 << 20)
            if not b:
                break
            d.write(b)
            done += len(b)
            if on_pct and total:
                on_pct(done * 100 / total)
        d.flush()
        os.fsync(d.fileno())
    if total and done != total:
        raise ToolError(f"Chép thiếu dữ liệu: {done}/{total} byte ({dst_path}).")


def keep_awake(on: bool):
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
