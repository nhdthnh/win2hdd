"""Phân nhóm driver của hãng để người dùng chọn mang theo sang Windows mới.

Đọc C:\\Windows\\INF\\oem*.inf (bản sao inf của mọi driver bên thứ ba đã cài), xếp theo ClassGuid.
Sau khi DISM xuất driver, xóa các thư mục thuộc nhóm không được chọn.
"""
import re
import shutil
from pathlib import Path

from .util import log

# (id, nhãn, các ClassGuid). Thứ tự là thứ tự hiển thị; "other" gom phần còn lại.
GROUPS = (
    ("storage", "Ổ cứng", ("{4d36e97b-e325-11ce-bfc1-08002be10318}", "{4d36e96a-e325-11ce-bfc1-08002be10318}")),
    ("lan", "Mạng dây, 4G", ("{4d36e972-e325-11ce-bfc1-08002be10318}",)),
    ("wifi", "Wi-Fi", ()),           # cùng lớp Net với mạng dây, tách theo nội dung inf
    ("bluetooth", "Bluetooth", ("{e0cbf06c-cd8b-4647-bb8a-263b43f0f974}",)),
    ("display", "Đồ họa (VGA)", ("{4d36e968-e325-11ce-bfc1-08002be10318}",)),
    ("audio", "Âm thanh", ("{4d36e96c-e325-11ce-bfc1-08002be10318}", "{5989fce8-9cd0-467d-8a6a-5419e31529d4}")),
    ("input", "Touchpad, phím", ("{4d36e96f-e325-11ce-bfc1-08002be10318}", "{4d36e96b-e325-11ce-bfc1-08002be10318}",
                                 "{745a17a0-74d3-11d0-b6fe-00a0c90f57da}")),
    ("camera", "Camera", ("{ca3e7ab9-b4c3-4ae6-8251-579ef933890f}", "{6bdd1fc6-810f-11d0-bec7-08002be2092f}")),
    ("chipset", "Chipset, USB", ("{4d36e97d-e325-11ce-bfc1-08002be10318}", "{36fc9e60-c465-11cf-8056-444553540000}",
                                 "{88bae032-5a81-49f0-bc3d-a4ff138216d6}")),
    ("other", "Khác (phần mềm đi kèm, firmware...)", ()),
)
LOCKED = "storage"         # luôn giữ: thiếu là Windows mới không khởi động được trên ổ NVMe/RAID
IDS = [g[0] for g in GROUPS]
_BY_CLASS = {c: g for g, _, cs in GROUPS for c in cs}
_WIFI = re.compile(r"IfType\s*,\s*0x\d+\s*,\s*71\b|IfType\s*=\s*71\b|802\.11|wireless|wlan|wi-?fi", re.I)


def _read(path) -> str:
    raw = Path(path).read_bytes()
    return raw.decode("utf-16", "ignore") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("latin-1")


def group_of(inf) -> str:
    try:
        txt = _read(inf)
    except OSError:
        return "other"
    m = re.search(r"^\s*ClassGuid\s*=\s*(\{[^}]+\})", txt, re.I | re.M)
    g = _BY_CLASS.get(m.group(1).lower(), "other") if m else "other"
    if g == "lan" and _WIFI.search(txt):
        return "wifi"
    return g


def scan(root="C:\\") -> dict:
    """{nhóm: số driver} của Windows tại root (thư mục gốc phân vùng)."""
    out = dict.fromkeys(IDS, 0)
    for inf in (Path(root) / "Windows" / "INF").glob("oem*.inf"):
        out[group_of(inf)] += 1
    return out


def filter_export(folder, keep) -> int:
    """Xóa các driver đã xuất không thuộc nhóm keep. Trả về số driver bị bỏ."""
    keep = set(keep) | {LOCKED}
    if set(IDS) <= keep:
        return 0
    dropped = 0
    for sub in Path(folder).iterdir():
        infs = list(sub.glob("*.inf")) if sub.is_dir() else []
        if infs and group_of(infs[0]) not in keep:
            shutil.rmtree(sub, ignore_errors=True)
            dropped += 1
    log(f"Bỏ {dropped} driver không thuộc nhóm đã chọn")
    return dropped
