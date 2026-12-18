"""Quét ổ đĩa bằng Win32 API trực tiếp (không cần PowerShell/WMI, chạy được trong WinPE)."""
import ctypes
import os
import struct
import uuid
from ctypes import wintypes as w
from dataclasses import dataclass, field

k = ctypes.WinDLL("kernel32", use_last_error=True)
k.CreateFileW.restype = w.HANDLE
k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
k.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD,
                              ctypes.POINTER(w.DWORD), w.LPVOID]
k.CloseHandle.argtypes = [w.HANDLE]
k.FindFirstVolumeW.restype = w.HANDLE
k.FindNextVolumeW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD]
k.FindVolumeClose.argtypes = [w.HANDLE]
k.SetErrorMode(1)   # không bật hộp thoại "Insert disk"

BAD = w.HANDLE(-1).value
ESP = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
MSR = "e3c9e316-0b5c-4db8-817d-f92df00215ae"
BASIC = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
RECOVERY = "de94bba4-06d1-4d40-a16a-bfd50179d6ac"
BUS = {1: "SCSI", 3: "ATA", 7: "USB", 8: "RAID", 10: "SAS", 11: "SATA", 12: "SD", 13: "MMC",
       14: "VHD", 15: "VHD", 17: "NVMe"}


@dataclass
class Partition:
    disk: int
    number: int
    offset: int
    size: int
    type: str                  # basic | esp | msr | recovery | other
    active: bool = False
    letter: str = ""
    volume: str = ""           # \\?\Volume{...}\
    label: str = ""
    fs: str = ""
    free: int = 0
    bitlocker: bool = False
    has_windows: bool = False

    @property
    def root(self):
        return f"{self.letter}:\\" if self.letter else self.volume


@dataclass
class Disk:
    number: int
    size: int
    model: str
    serial: str
    bus: str
    removable: bool
    style: str                 # GPT | MBR | RAW
    parts: list = field(default_factory=list)

    @property
    def external(self):
        return self.removable or self.bus in ("USB", "SD", "MMC")


def _open(path, access=0):
    h = k.CreateFileW(path, access, 3, None, 3, 0, None)
    return None if h == BAD else h


def _ioctl(h, code, inp=b"", out=1024):
    buf, got = ctypes.create_string_buffer(out), w.DWORD()
    if not k.DeviceIoControl(h, code, inp or None, len(inp), buf, out, ctypes.byref(got), None):
        return None
    return buf.raw[:got.value]


def _cstr(d, off):
    return d[off:d.index(b"\0", off)].decode("ascii", "replace").strip() if 0 < off < len(d) else ""


def _volumes():
    out, buf = {}, ctypes.create_unicode_buffer(512)
    h = k.FindFirstVolumeW(buf, 512)
    if h == BAD:
        return out
    while True:
        vol = buf.value
        vh = _open(vol.rstrip("\\"))
        if vh:
            d = _ioctl(vh, 0x2D1080)
            k.CloseHandle(vh)
            if d and len(d) >= 12:
                dev, num, part = struct.unpack("<IIi", d[:12])
                if dev == 7 and part > 0:
                    names = ctypes.create_unicode_buffer(1024)
                    n = w.DWORD()
                    letter = ""
                    if k.GetVolumePathNamesForVolumeNameW(vol, names, 1024, ctypes.byref(n)):
                        for m in names[:n.value].split("\0"):
                            if len(m) == 3 and m[1] == ":":
                                letter = m[0].upper()
                    out[(num, part)] = (vol, letter)
        if not k.FindNextVolumeW(h, buf, 512):
            break
    k.FindVolumeClose(h)
    return out


def _fill(p: Partition):
    if not p.volume:
        return
    label, fs = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
    if k.GetVolumeInformationW(p.root, label, 261, None, None, None, fs, 261):
        p.label, p.fs = label.value, fs.value
        free, tot, tf = (ctypes.c_ulonglong() for _ in range(3))
        if k.GetDiskFreeSpaceExW(p.root, ctypes.byref(free), ctypes.byref(tot), ctypes.byref(tf)):
            p.free = tf.value
        p.has_windows = os.path.exists(p.root + r"Windows\System32\config\SYSTEM") or \
            os.path.exists(p.root + r"Windows\System32\ntoskrnl.exe")


def scan() -> list:
    vols, disks = _volumes(), []
    for n in range(32):
        path = rf"\\.\PhysicalDrive{n}"
        h = _open(path)
        if not h:
            continue
        geo = _ioctl(h, 0x700A0)
        desc = _ioctl(h, 0x2D1400, struct.pack("<III", 0, 0, 0)) or b""
        lay = _ioctl(h, 0x70050, out=65536)
        k.CloseHandle(h)
        if not geo or len(geo) < 32:
            continue
        size = struct.unpack_from("<Q", geo, 24)[0]
        model = serial = bus = ""
        rem = False
        if len(desc) >= 32:
            rem = bool(desc[10])
            ven, prod, _, ser, b = struct.unpack_from("<IIIII", desc, 12)
            model = " ".join(x for x in (_cstr(desc, ven), _cstr(desc, prod)) if x)
            serial, bus = _cstr(desc, ser), BUS.get(b, "")
        d = Disk(n, size, model or f"Disk {n}", serial, bus, rem, "RAW")
        if lay and len(lay) >= 48:
            style, count = struct.unpack_from("<II", lay)
            d.style = {0: "MBR", 1: "GPT"}.get(style, "RAW")
            rh = _open(path, 0x80000000)   # cần admin; không có thì bỏ qua dò BitLocker
            for i in range(count if style in (0, 1) else 0):
                e = lay[48 + i * 144:48 + (i + 1) * 144]
                if len(e) < 144:
                    break
                off, length, num = struct.unpack_from("<QQI", e, 8)
                if not num or not length:
                    continue
                p = Partition(n, num, off, length, "other")
                if style == 1:
                    t = str(uuid.UUID(bytes_le=e[32:48]))
                    p.type = {ESP: "esp", MSR: "msr", BASIC: "basic", RECOVERY: "recovery"}.get(t, "other")
                else:
                    t = e[32]
                    if t in (0, 5, 15):
                        continue
                    p.active = bool(e[33])
                    p.type = "recovery" if t == 0x27 else "basic" if t in (7, 11, 12, 6, 14) else "other"
                p.volume, p.letter = vols.get((n, num), ("", ""))
                _fill(p)
                if rh:
                    p.bitlocker = _fve(rh, off)
                d.parts.append(p)
            if rh:
                k.CloseHandle(rh)
        disks.append(d)
    return disks


def _fve(h, off):
    """Đọc thẳng sector đầu phân vùng: chữ ký -FVE-FS- nghĩa là BitLocker."""
    buf, got = ctypes.create_string_buffer(4096), w.DWORD()
    k.SetFilePointerEx(w.HANDLE(h), ctypes.c_longlong(off), None, 0)
    if not k.ReadFile(w.HANDLE(h), buf, 4096, ctypes.byref(got), None):
        return False
    return buf.raw[3:11] == b"-FVE-FS-"


def by_letter(disks, letter):
    for d in disks:
        for p in d.parts:
            if p.letter and p.letter == letter.upper():
                return d, p
    return None, None


def free_letter(avoid=""):
    used = k.GetLogicalDrives()
    for c in "WVUTRSQPONMLKJIHGFZY":
        if c not in avoid and not used >> (ord(c) - 65) & 1:
            return c
    raise RuntimeError("Hết ký tự ổ đĩa trống")


def boot_partition(disks, disk: Disk, uefi: bool):
    """Phân vùng chứa file khởi động, ưu tiên cùng ổ vật lý với đích cài."""
    order = [disk] + [d for d in disks if d is not disk and not d.external]
    for d in order:
        for p in d.parts:
            if (p.type == "esp") if uefi else (p.active and d.style == "MBR"):
                return p
    return None
