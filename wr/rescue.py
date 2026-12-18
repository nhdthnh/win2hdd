"""Công cụ cứu hộ dùng được cả trong Windows lẫn WinPE."""
import ctypes
import re
import time
from pathlib import Path

from . import disks, engine
from .util import ToolError, in_winpe, is_admin, is_uefi, run, system_drive


def need_admin():
    if not is_admin():
        raise ToolError("Cần chạy tool bằng quyền Administrator.")


def windows_parts():
    return [p for d in disks.scan() for p in d.parts if p.has_windows and p.letter]


def _running(part):
    return not in_winpe() and part.letter == system_drive()


def fix_boot(part, say):
    """Tạo lại file khởi động và BCD cho bản Windows đã chọn. Không đụng tới dữ liệu."""
    need_admin()
    ds = disks.scan()
    d, cur = disks.by_letter(ds, part.letter)
    uefi = is_uefi()
    if d is None or d.style != ("GPT" if uefi else "MBR"):
        raise ToolError(f"Máy đang khởi động kiểu {'UEFI' if uefi else 'Legacy'} nhưng ổ chứa Windows là "
                        f"{d.style if d else '?'}. Đổi chế độ khởi động USB/BIOS rồi thử lại.")
    bp = disks.boot_partition([d], d, uefi)
    if not bp:
        raise ToolError("Ổ này không có phân vùng khởi động (EFI/Active).")
    if not bp.volume:
        raise ToolError("Phân vùng khởi động chưa được định dạng.")
    letter, temp = bp.letter, False
    if not letter:
        letter, temp = disks.free_letter(), True
        run(["mountvol", f"{letter}:", bp.volume])
    fw = "UEFI" if uefi else "BIOS"
    try:
        store = Path(f"{letter}:\\") / ("EFI/Microsoft/Boot/BCD" if uefi else "Boot/BCD")
        if store.exists():
            bak = store.with_name("BCD.bak_" + time.strftime("%Y%m%d%H%M%S"))
            run(["bcdedit", "/store", store, "/export", bak], check=False)
            say(f"Đã sao lưu BCD cũ: {bak.name}")
        say(run(["bcdboot", f"{part.letter}:\\Windows", "/s", f"{letter}:", "/f", fw]).strip())
        if not uefi:
            say(run(["bootsect", "/nt60", f"{letter}:", "/mbr"], check=False).strip())
    finally:
        if temp:
            run(["mountvol", f"{letter}:", "/D"], check=False)
    say("Đã nạp lại boot. Khởi động lại máy để kiểm tra.")


def backup_drivers(part, folder, say, pct):
    need_admin()
    dest = Path(folder) / f"Drivers_{time.strftime('%Y%m%d_%H%M')}"
    dest.mkdir(parents=True)
    src = "/Online" if _running(part) else f"/Image:{part.letter}:\\"
    run(["dism", "/English", src, "/Export-Driver", f"/Destination:{dest}"], on_pct=pct)
    say(f"Đã sao lưu {sum(1 for _ in dest.rglob('*.inf'))} driver vào {dest}")


def backup_data(part, folder, say):
    if Path(folder).drive[:1].upper() == part.letter:
        raise ToolError("Hãy chọn nơi lưu nằm ngoài phân vùng đang sao lưu.")
    dest = Path(folder) / f"WR_Backup_{time.strftime('%Y%m%d_%H%M')}"
    bad = engine.backup_users(part.root, dest, say)
    if bad:
        say("CHƯA TRỌN VẸN, có file không đọc được trong:\n  " + "\n  ".join(bad))
    say(f"Đã lưu vào {dest}")


def repair_system(part, say, pct):
    need_admin()
    if _running(part):
        say("DISM đang sửa kho thành phần, có thể mất 10-20 phút...")
        run(["dism", "/English", "/Online", "/Cleanup-Image", "/RestoreHealth"], on_pct=pct)
        cmd = ["sfc", "/scannow"]
    else:
        cmd = ["sfc", "/scannow", f"/offbootdir={part.letter}:\\", f"/offwindir={part.letter}:\\Windows"]
    say("SFC đang kiểm tra file hệ thống...")
    out = run(cmd, check=False, on_pct=pct).replace("\0", "")      # sfc xuất UTF-16
    lines = [x.strip() for x in out.splitlines() if x.strip() and "%" not in x]
    say("\n".join(lines[-3:]))


def check_disk(part, say, pct):
    need_admin()
    args = ["chkdsk", f"{part.letter}:", "/scan" if _running(part) else "/f"]
    if not _running(part):
        args.append("/x")
    out = run(args, check=False, on_pct=pct)
    say("\n".join([x.rstrip() for x in out.splitlines() if x.strip() and "%" not in x][-14:]))


def oem_key() -> str:
    """Đọc key Windows hãng nạp sẵn trong BIOS (bảng ACPI MSDM)."""
    f = ctypes.windll.kernel32.GetSystemFirmwareTable
    sig = int.from_bytes(b"ACPI", "big")
    tbl = int.from_bytes(b"MSDM", "little")
    n = f(sig, tbl, None, 0)
    if not n:
        return ""
    buf = ctypes.create_string_buffer(n)
    f(sig, tbl, buf, n)
    m = re.search(rb"[A-Z0-9]{5}(?:-[A-Z0-9]{5}){4}", buf.raw)
    return m.group().decode() if m else ""
