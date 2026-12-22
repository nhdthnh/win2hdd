"""Chuẩn bị và thực hiện cài đặt.

Hai chế độ:
  reboot  đích là Windows đang chạy -> dựng WinPE trên phân vùng đệm, khởi động một lần vào đó.
  live    đích là phân vùng/ổ khác, hoặc tool đang chạy trong WinPE -> cài ngay.
Cả hai dùng chung payload/engine.cmd.
"""
import ctypes
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import apps, disks, drivers, iso, tweaks, unattend, wim
from .util import (Cancelled, SafeReader, ToolError, app_dir, copy_stream, diskpart, human, in_winpe, is_admin,
                   is_uefi, keep_awake, keep_log, log, powershell, res, run, system_drive)

GB = 1 << 30
AUTO = "AUTO"
BUFFER_LABEL = "WRBUFFER"
USER_DIRS = ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")
GUID = re.compile(r"\{[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\}")
STORAGE_CLASSES = ("{4d36e97b-e325-11ce-bfc1-08002be10318}", "{4d36e96a-e325-11ce-bfc1-08002be10318}")
# Cách cài: (tiêu đề, giữ được, mất, nhãn cảnh báo)
MODES = {
    "upgrade": ("Sửa / nâng cấp Windows", "Ứng dụng · Dữ liệu · Tài khoản", "", ""),
    "keepdata": ("Cài lại, giữ tài khoản, dữ liệu", "Dữ liệu · Tài khoản", "Ứng dụng", ""),
    "oldkeep": ("Cài sạch, giữ bản cũ", "Bản cũ vào Windows.old", "", "Cẩn thận"),
    "clean": ("Cài sạch hoàn toàn", "Driver", "Toàn bộ ổ đích", "Xóa ổ"),
}
SETUP_MODES = ("upgrade", "keepdata")      # chạy setup.exe, không qua WinPE


@dataclass
class Job:
    source: wim.Source
    image: wim.Image
    disk: disks.Disk
    part: object = None          # disks.Partition; None khi xóa cả ổ
    stage: str = AUTO            # ký tự phân vùng đệm hoặc AUTO
    opts: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    checks: list = field(default_factory=list)   # bảng kiểm tra máy: (điều kiện, đạt?, ghi chú, bắt buộc)

    @property
    def wipe(self):
        return self.part is None

    @property
    def mode(self):
        m = self.opts.get("mode", "clean")
        return m if m in MODES else "clean"

    @property
    def setup_mode(self):
        return self.mode in SETUP_MODES

    @property
    def reboot_mode(self):
        return bool(self.part and not in_winpe() and self.part.letter == system_drive())


def drive_of(path) -> str:
    return os.path.splitdrive(str(path))[0][:1].upper()


def stage_need(job) -> int:
    """Dung lượng phân vùng đệm cần có."""
    need = 3 * GB
    if not (job.source.kind == "wim" and job.stage == drive_of(job.source.path)):
        need += job.source.size
    if job.opts.get("drivers"):
        need += 2 * GB
    for a in apps.selected(job.opts):
        need += a.get("size_mb", 150) << 20
    return need


def same_disk(a, b):
    return bool(a and b) and (a.number, a.size, a.serial, a.model) == (b.number, b.size, b.serial, b.model)


def validate(job, all_disks=None):
    """Trả về (lỗi, cảnh báo) và điền job.checks. Có lỗi thì không được chạy."""
    if job.setup_mode:
        from . import upgrade
        err, warn = upgrade.validate(job)
    else:
        err, warn = _validate(job, all_disks)
    job.checks = preflight(job, err)
    err += [f"{c[0]}: {c[2]}" for c in job.checks if c[1] is False and c[3]]
    return err, warn


def _validate(job, all_disks=None):
    ds = all_disks if all_disks is not None else disks.scan()
    err, warn = [], []
    uefi = is_uefi()
    d, p, o = job.disk, job.part, job.opts
    src_drive, run_drive = drive_of(job.source.path), drive_of(app_dir())
    if not is_admin():
        err.append("Cần chạy tool bằng quyền Administrator.")
    try:
        unattend.check_names(o.get("computer", ""), o.get("user", ""), o.get("password", ""))
    except ToolError as e:
        err.append(str(e))

    if job.image.arch.startswith("arm"):
        err.append("Chưa hỗ trợ Windows cho máy ARM.")
    if job.image.arch == "x86" and uefi:
        err.append("Windows 32-bit không khởi động được ở chế độ UEFI 64-bit của máy này.")
    m = re.match(r"\d+", job.image.build)
    if not m or int(m.group()) < 10240:
        err.append("Chỉ hỗ trợ Windows 10/11 và Windows Server 2016 trở lên.")

    now = next((x for x in ds if x.number == d.number), None)
    if not same_disk(now, d):
        err.append("Ổ đĩa đích đã thay đổi từ lúc quét. Hãy bấm Quét lại.")
        return err, warn

    if job.wipe:
        letters = [x.letter for x in now.parts if x.letter]
        if not in_winpe() and system_drive() in letters:
            err.append("Không thể xóa cả ổ chứa Windows đang chạy. Chọn phân vùng Windows, hoặc khởi "
                       "động bằng USB WinPE rồi chạy tool.")
        for name, l in (("tool này", run_drive), ("file cài Windows", src_drive),
                        ("phân vùng đệm", job.stage)):
            if l in letters:
                err.append(f"Ổ định xóa đang chứa {name} ({l}:).")
        if now.external:
            warn.append("Đích là ổ USB/ổ ngoài — hãy chắc chắn bạn không chọn nhầm USB cứu hộ.")
        if now.parts:
            warn.append(f"Disk {d.number} đang có {len(now.parts)} phân vùng; TẤT CẢ sẽ bị xóa.")
        room = now.size
    else:
        cur = next((x for x in now.parts if (x.number, x.offset, x.size) == (p.number, p.offset, p.size)),
                   None)
        if not cur:
            err.append("Phân vùng đích đã thay đổi. Hãy bấm Quét lại.")
            return err, warn
        if cur.type != "basic" or not cur.letter:
            err.append("Phân vùng đích phải là phân vùng dữ liệu có ký tự ổ đĩa.")
        if cur.letter == run_drive and not job.reboot_mode:
            err.append("Tool đang chạy từ chính phân vùng đích. Hãy chạy từ USB.")
        if job.stage == cur.letter:
            err.append("Phân vùng đệm phải khác phân vùng đích.")
        if uefi and now.style != "GPT":
            err.append("Máy khởi động UEFI nhưng ổ đích là MBR. Vào WinPE và dùng 'Xóa cả ổ' để chuyển GPT.")
        if not uefi and now.style == "GPT":
            err.append("Máy khởi động Legacy/BIOS nhưng ổ đích là GPT. Hãy chuyển BIOS sang UEFI.")
        bp = disks.boot_partition(ds, now, uefi)
        if not bp:
            err.append("Không tìm thấy phân vùng khởi động (EFI/Active) trên máy.")
        elif uefi and bp.fs and bp.free < 25 << 20:
            err.append(f"Phân vùng EFI chỉ còn {human(bp.free)} trống, cần ít nhất 25 MB.")
        if cur.bitlocker:
            if job.reboot_mode:
                warn.append("Phân vùng đích bật BitLocker: tool sẽ tạm ngưng bảo vệ cho lần khởi động tới. "
                            "Nếu WinPE không mở được ổ, máy tự quay lại Windows cũ, không mất dữ liệu.")
            elif not cur.fs:
                err.append("Phân vùng đích đang khóa BitLocker. Hãy mở khóa hoặc format trước.")
        if src_drive == cur.letter:
            warn.append("File cài Windows nằm trên phân vùng đích: bản gốc sẽ bị xóa khi cài.")
        if job.reboot_mode and now.external:
            err.append("Windows đang chạy từ ổ USB, không hỗ trợ cài lại theo cách này.")
        room = cur.size

    if room < job.image.size + 8 * GB:
        err.append(f"Đích chỉ có {human(room)}, cần ít nhất {human(job.image.size + 8 * GB)}.")

    need = stage_need(job)
    if job.stage == AUTO:
        if o.get("backup_data"):
            err.append("Sao lưu dữ liệu người dùng cần một phân vùng đệm có sẵn (không dùng 'Tự tạo').")
        if job.wipe:
            if room < job.image.size + 8 * GB + need:
                err.append("Ổ đích không đủ chỗ cho cả Windows lẫn vùng đệm tạm.")
        else:
            if p.free < need + 5 * GB:
                err.append(f"Không đủ chỗ trống trên {p.letter}: để tự tạo vùng đệm "
                           f"(cần khoảng {human(need + 5 * GB)}).")
            if now.style == "MBR" and len(now.parts) >= 4:
                err.append("Ổ MBR đã đủ 4 phân vùng chính, không tự tạo vùng đệm được.")
            if p.fs and p.fs != "NTFS":
                err.append("Chỉ thu nhỏ được phân vùng NTFS.")
    else:
        sd, sp = disks.by_letter(ds, job.stage)
        if not sp:
            err.append(f"Không thấy phân vùng đệm {job.stage}:.")
        else:
            if sp.fs != "NTFS":
                err.append(f"Phân vùng đệm {job.stage}: phải là NTFS (đang là {sp.fs or 'không rõ'}).")
            if sp.bitlocker and job.reboot_mode:
                err.append(f"Phân vùng đệm {job.stage}: đang bật BitLocker, WinPE không đọc được.")
            if job.reboot_mode and sd.external:
                err.append("Vùng đệm phải nằm trên ổ cứng trong máy, không dùng USB khi cài lại ổ hệ thống.")
            if o.get("backup_data") and not job.wipe:
                need += user_data_size(job)
            if sp.free < need:
                err.append(f"Phân vùng đệm {job.stage}: còn {human(sp.free)}, cần {human(need)}.")
    old = job.mode == "oldkeep"
    if old:
        if job.wipe:
            err.append("'Cài sạch, giữ bản cũ' không dùng được với lựa chọn xóa cả ổ.")
        elif not cur.has_windows:
            err.append(f"{cur.letter}: không có Windows để giữ lại. Hãy chọn 'Cài sạch hoàn toàn'.")
        else:
            want = job.image.size + 6 * GB + (need + 5 * GB if job.stage == AUTO else 0)
            if cur.free < want:
                err.append(f"Giữ bản cũ cần {human(want)} trống trên {cur.letter}: (đang còn {human(cur.free)}). "
                           "Hãy dọn bớt hoặc chọn 'Cài sạch hoàn toàn'.")
    if o.get("backup_data") and (job.wipe or not p.has_windows):
        err.append("Không có Windows trên phân vùng đích để sao lưu dữ liệu người dùng.")
    if not old and not o.get("backup_data") and not job.wipe and p.has_windows:
        warn.append("Chưa bật sao lưu: Desktop, Documents, Downloads trên đích sẽ mất vĩnh viễn.")
    return err, warn


def _power():
    """(cắm điện?, có pin?)"""
    buf = (ctypes.c_ubyte * 12)()
    ctypes.windll.kernel32.GetSystemPowerStatus(buf)
    return buf[0] != 0, buf[1] not in (128, 255)


def _ram() -> int:
    class Mem(ctypes.Structure):
        _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + \
                   [(x, ctypes.c_ulonglong) for x in ("total", "a", "b", "c", "d", "e", "f")]
    m = Mem()
    m.n = ctypes.sizeof(m)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.total


def _key_exists(path) -> bool:
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path))
        return True
    except OSError:
        return False


def pending_reboot() -> bool:
    """Windows đang chờ khởi động lại để hoàn tất cập nhật."""
    return any(_key_exists(k) for k in (
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired"))


def secure_boot_on() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\SecureBoot\State") as k:
            return winreg.QueryValueEx(k, "UEFISecureBootEnabled")[0] == 1
    except OSError:
        return False


_revoked = None


def pca2011_revoked() -> bool:
    """Máy đã đưa chứng chỉ khởi động cũ (PCA 2011) vào danh sách cấm DBX: WinPE ký bằng nó sẽ bị chặn."""
    global _revoked
    if _revoked is None:
        import base64
        try:
            out = powershell("[Convert]::ToBase64String((Get-SecureBootUEFI dbx).Bytes)", check=False)
            raw = base64.b64decode("".join(out.split()) or b"", validate=False)
        except (ToolError, ValueError):
            raw = b""
        _revoked = b"Windows Production PCA 2011" in raw
    return _revoked


def preflight(job, err) -> list:
    """Bảng 'Kiểm tra máy trước': (điều kiện, đạt? True/False, ghi chú, bắt buộc). Hàng bắt buộc chưa đạt chặn cài."""
    rows, strict = [], job.reboot_mode or job.setup_mode
    ac, batt = _power()
    rows.append(("Đang cắm sạc", ac or not batt, "máy bàn" if not batt else "đang cắm" if ac else
                 "đang chạy pin, hãy cắm sạc", strict))
    total = _ram()
    m = re.match(r"\d+", job.image.build)
    need = 4 * GB if m and int(m.group()) >= 22000 else 2 * GB
    rows.append(("Đủ RAM", total >= need - (256 << 20), f"{human(total)}, cần {human(need)}", True))
    if job.setup_mode:
        free = job.part.free if job.part else 0
        rows.append(("Đủ chỗ trống cho Windows Setup", free >= 20 * GB, f"{human(free)} trống trên ổ Windows", False))
    else:
        bad = any("đệm" in e for e in err)
        where = "tự tạo" if job.stage == AUTO else f"{job.stage}:"
        rows.append(("Có chỗ chép tạm (ổ khác ổ đích)", not bad, f"vùng đệm {where}" if not bad else "xem lỗi bên dưới", False))
    if in_winpe():
        rows.append(("Không chờ khởi động lại", True, "đang chạy WinPE", False))
    else:
        p = pending_reboot()
        rows.append(("Không chờ khởi động lại", not p, "Windows đang chờ khởi động lại để xong cập nhật, hãy "
                     "khởi động lại rồi mở tool" if p else "không có cập nhật dang dở", strict))
    if not job.reboot_mode or job.setup_mode or not is_uefi():
        rows.append(("Secure Boot cho phép khởi động Windows mới", True, "không cần khởi động qua WinPE", False))
    elif not secure_boot_on():
        rows.append(("Secure Boot cho phép khởi động Windows mới", True, "Secure Boot đang tắt", False))
    elif pca2011_revoked():
        rows.append(("Secure Boot cho phép khởi động Windows mới", True,
                     "máy đã chặn chứng chỉ cũ, tool sẽ kiểm tra chữ ký WinPE khi dựng", False))
    else:
        rows.append(("Secure Boot cho phép khởi động Windows mới", True, "chứng chỉ khởi động còn hiệu lực", False))
    return rows


def user_folders(root):
    base = Path(root) / "Users"
    skip = {"public", "default", "default user", "all users", "defaultapppool"}
    if not base.is_dir():
        return
    for u in base.iterdir():
        if u.name.lower() in skip or not u.is_dir():
            continue
        for n in USER_DIRS:
            for rel in (n, os.path.join("OneDrive", n)):
                f = u / rel
                try:
                    if f.is_dir() and not f.is_junction():
                        yield u.name, rel, f
                except OSError:
                    continue


def user_data_size(job) -> int:
    total = 0
    for _, _, d in user_folders(job.part.root) if job.part else ():
        for r, _, files in os.walk(d):
            for f in files:
                try:
                    total += os.lstat(os.path.join(r, f)).st_size
                except OSError:
                    pass
    return total


def backup_users(root, dest, step, cancel=None) -> list:
    """Robocopy các thư mục cá nhân. Trả về danh sách mục bị lỗi (rỗng = trọn vẹn)."""
    bad = []
    for user, rel, d in user_folders(root):
        step(f"Sao lưu {user}\\{rel}")
        try:   # mã 0-7 là thành công; /XA:O bỏ qua file OneDrive chỉ có trên mây
            run(["robocopy", d, Path(dest) / user / rel, "/E", "/XJ", "/XA:O", "/COPY:DAT", "/DCOPY:T",
                 "/R:1", "/W:1", "/MT:8", "/NP", "/NFL", "/NDL", "/NJH"], ok=range(8), cancel=cancel)
        except ToolError:
            bad.append(f"{user}\\{rel}")
    return bad


class Runner:
    """Thực thi Job. ui(kind, value) nhận: step, pct, line, nocancel, ready."""

    def __init__(self, job: Job, ui, cancel=lambda: False):
        self.j, self.ui, self.cancel = job, ui, cancel
        self.dir = None
        self.auto_letter = ""
        self.markers = []
        self.entries = []
        self.mounted = None
        self.formatting = False
        self.boot_is_target = False
        self.suspended = False

    def step(self, text):
        if self.cancel():
            raise Cancelled()
        log("STEP " + text)
        self.ui("step", text)

    def pct(self, v):
        self.ui("pct", v)

    # ------------------------------------------------------------------
    def execute(self):
        j = self.j
        self.step("Kiểm tra điều kiện an toàn")
        errors, _ = validate(j)
        if errors:
            raise ToolError("\n".join(errors))
        keep_log(live=True)
        keep_awake(True)
        try:
            apps.fetch(j.opts, self.step, self.pct, self.cancel)   # tải trước mọi thao tác phá hủy
            if j.wipe and j.stage == AUTO:
                self._wipe()
            self._stage()
            self._image()
            self._collect()
            if j.reboot_mode:
                self._winpe()
                self._markers()
                self._bcd()
                self.ui("ready", "reboot")
            else:
                if j.wipe and j.stage != AUTO:
                    self._wipe()
                self._markers()
                self._write_job()
                self._run_live()
                self.ui("ready", "done")
        except BaseException:
            if not self.formatting:
                self.rollback()
            raise
        finally:
            keep_awake(False)

    # ------------------------------------------------------------------
    def _wipe(self):
        j, uefi = self.j, is_uefi()
        self.step(f"Xóa và phân vùng lại Disk {j.disk.number}")
        now = next((x for x in disks.scan() if x.number == j.disk.number), None)
        if not same_disk(now, j.disk):
            raise ToolError("Ổ đích đã thay đổi, dừng lại để an toàn.")
        buf = stage_need(j) >> 20 if j.stage == AUTO else 0
        lw = disks.free_letter()
        lb = disks.free_letter(lw)
        head = f"select disk {j.disk.number}"
        for prep in ("online disk", "attributes disk clear readonly"):   # ổ mới thường offline/chỉ đọc
            try:
                diskpart(head, prep)
            except ToolError:
                pass                                                     # đã online/ghi được sẵn
        lines = [head, "clean", "convert gpt" if uefi else "convert mbr"]
        if uefi:
            lines += ["create partition efi size=300", "format fs=fat32 quick label=System",
                      "create partition msr size=16"]
        size = f" size={(j.disk.size >> 20) - buf - 400}" if buf else ""
        lines += [f"create partition primary{size}", "format fs=ntfs quick label=Windows"]
        if not uefi:
            lines.append("active")
        lines.append(f"assign letter={lw}")
        if buf:
            lines += ["create partition primary", f"format fs=ntfs quick label={BUFFER_LABEL}",
                      f"assign letter={lb}"]
        diskpart(*lines)
        for _ in range(20):
            p = disks.by_letter(disks.scan(), lw)[1]
            if p and p.fs == "NTFS" and p.disk == j.disk.number:
                break
            time.sleep(1)
        else:
            raise ToolError("Tạo phân vùng mới không thành công.")
        self.target = p
        if buf:
            self.auto_letter = lb

    def _stage(self):
        j = self.j
        if j.stage == AUTO and not j.wipe:
            need = stage_need(j) >> 20
            self.step(f"Thu nhỏ {j.part.letter}: để tạo vùng đệm {need / 1024:.0f} GB")
            letter = disks.free_letter()
            before = {p.offset for d in disks.scan() if d.number == j.disk.number for p in d.parts}
            diskpart(f"select volume {j.part.letter}", f"shrink desired={need} minimum={need}")
            try:
                cur = disks.by_letter(disks.scan(), j.part.letter)[1]
                off = ((cur.offset + cur.size + (1 << 20) - 1) >> 20) << 10      # KB, canh theo 1 MB
                diskpart(f"select disk {j.disk.number}", f"create partition primary offset={off}",
                         f"format fs=ntfs quick label={BUFFER_LABEL}", f"assign letter={letter}")
                p = disks.by_letter(disks.scan(), letter)[1]
                if not p or p.offset in before or p.fs != "NTFS":
                    raise ToolError("Tạo phân vùng đệm không thành công.")
            except BaseException:
                run_quiet = (f"select volume {j.part.letter}", "extend")
                try:
                    diskpart(*run_quiet)
                except ToolError:
                    pass
                raise
            self.auto_letter = letter
        letter = self.auto_letter or j.stage
        self.dir = Path(f"{letter}:\\WRSETUP") / j.id
        self.dir.mkdir(parents=True)
        if self.auto_letter:
            (self.dir / "autobuffer.tag").write_text(j.id)

    def _image(self):
        s = self.j.source
        if s.kind == "wim" and drive_of(s.path) == drive_of(self.dir):
            self.wimrel = os.path.splitdrive(s.path)[1].replace("/", "\\")
            if re.search(r'[%!^&"]', self.wimrel) or not self.wimrel.isascii():
                raise ToolError("Đường dẫn file WIM/ESD có dấu tiếng Việt hoặc ký tự đặc biệt. Hãy đổi tên.")
            return
        dst = self.dir / ("install" + s.ext)
        self.step(f"Chép bộ cài ({human(s.size)}) sang vùng đệm")
        if s.kind == "iso":
            with iso.Iso(s.path) as i:
                copy_stream(i.open(s.inner), dst, s.size, self.pct, self.cancel)
        else:
            with SafeReader(s.path) as f:
                copy_stream(f, dst, s.size, self.pct, self.cancel)
        self.wimrel = os.path.splitdrive(str(dst))[1]

    def _collect(self):
        """Driver, Wi-Fi, dữ liệu người dùng, phần mềm, unattend."""
        j, o = self.j, self.j.opts
        post = self.dir / "post"
        post.mkdir()
        if o.get("drivers"):
            src = None
            if not in_winpe():
                src = "/Online"
            elif j.part and j.part.has_windows:
                src = f"/Image:{j.part.letter}:\\"
            if src:
                self.step("Sao lưu driver của máy")
                (self.dir / "drivers").mkdir()
                out = run(["dism", "/English", src, "/Export-Driver", f"/Destination:{self.dir / 'drivers'}"],
                          check=False, on_pct=self.pct, cancel=self.cancel)
                if "successfully" not in out:
                    self.ui("line", "Cảnh báo: sao lưu driver không trọn vẹn.")
                if drivers.filter_export(self.dir / "drivers", o.get("driver_groups", drivers.IDS)):
                    self.ui("line", "Chỉ mang theo các nhóm driver đã chọn.")
        if o.get("wifi") and not in_winpe():
            self.step("Sao lưu cấu hình Wi-Fi")
            (post / "wifi").mkdir()
            run(["netsh", "wlan", "export", "profile", "key=clear", f"folder={post / 'wifi'}"], check=False)
        if o.get("backup_data"):
            dest = Path(self.dir.anchor) / "WR_Backup" / f"{o['computer']}_{time.strftime('%Y%m%d_%H%M')}"
            bad = backup_users(j.part.root, dest, self.step, self.cancel)
            if bad:
                raise ToolError("Một số file đang mở nên sao lưu không trọn vẹn:\n  " + "\n  ".join(bad) +
                                "\nHãy đóng hết chương trình rồi chạy lại. Chưa có gì bị xóa.")
            self.ui("line", f"Dữ liệu đã sao lưu tại {dest}")
        self.step("Chép phần mềm và cấu hình")
        if j.source.kind == "iso":
            with iso.Iso(j.source.path) as i:
                for n in i.files:
                    if n.startswith("sources/sxs/") and "netfx3" in n:
                        (post / "sxs").mkdir(exist_ok=True)
                        copy_stream(i.open(n), post / "sxs" / Path(n).name, i.size(n))
        apps.stage({**o, "mode_title": MODES[j.mode][0], "preset": tweaks.preset_of(o.get("tweaks", ()))}, post, j.id)
        for n in ("post.ps1", "post.cmd"):
            shutil.copy(res("payload") / n, post / n)
        (self.dir / "unattend.xml").write_text(
            unattend.build(o["computer"], o["user"], o.get("password", ""), j.image.arch, j.image.lang,
                           no_bitlocker="bitlocker" in o.get("tweaks", ())), encoding="utf-8")

    # ------------------------------------------------------------------
    def _winpe(self):
        j, d = self.j, self.dir
        self.step("Dựng môi trường WinPE")
        boot, sdi, got = d / "boot.wim", d / "boot.sdi", False
        win = Path(os.environ["SystemRoot"])
        if j.source.kind == "iso":
            with iso.Iso(j.source.path) as i:
                if "boot/boot.sdi" in i.files:
                    copy_stream(i.open("boot/boot.sdi"), sdi, i.size("boot/boot.sdi"))
                n = "sources/boot.wim"
                if n in i.files and any(x.arch == "amd64" for x in wim.parse(i.open(n))):
                    copy_stream(i.open(n), boot, i.size(n), self.pct, self.cancel)
                    got = True
        if not got:
            pe = [x for x in j.source.all_images if x.edition.lower() == "windowspe" and x.arch == "amd64"]
            pe = [x for x in pe if "setup" in x.name.lower()] or pe
            if pe:   # ESD chính hãng có sẵn WinPE bên trong
                run(["dism", "/English", "/Export-Image", f"/SourceImageFile:{d.drive}{self.wimrel}",
                     f"/SourceIndex:{pe[-1].index}", f"/DestinationImageFile:{boot}", "/Compress:max",
                     "/Bootable"], on_pct=self.pct, cancel=self.cancel)
            else:
                self._winre(boot)
        if not sdi.exists():
            for c in (r"Boot\DVD\EFI\boot.sdi", r"Boot\DVD\PCAT\boot.sdi"):
                if (win / c).exists():
                    shutil.copy(win / c, sdi)
                    break
            else:
                raise ToolError("Không tìm thấy boot.sdi trong ISO lẫn Windows đang chạy.")
        os.chmod(boot, 0o666)
        with open(boot, "rb") as f:
            idx = wim.boot_index(f) or len(wim.parse(f))
        m = d / "mount"
        m.mkdir()
        self.step("Nhúng trình cài tự động vào WinPE")
        self.mounted = m
        run(["dism", "/English", "/Mount-Image", f"/ImageFile:{boot}", f"/Index:{idx}", f"/MountDir:{m}"],
            on_pct=self.pct)
        sys32 = m / "Windows" / "System32"
        prepare_pe(sys32, j.id)
        if (d / "drivers").exists():
            for inf in (d / "drivers").rglob("*.inf"):
                if is_storage_inf(inf):
                    self.ui("line", f"Nạp driver ổ đĩa vào WinPE: {inf.name}")
                    run(["dism", "/English", f"/Image:{m}", "/Add-Driver", f"/Driver:{inf}"], check=False)
        ext = "efi" if is_uefi() else "exe"
        for c in (rf"Windows\System32\winload.{ext}", rf"Windows\System32\Boot\winload.{ext}"):
            if (m / c).exists():
                self.winload = "\\" + c
                break
        else:
            raise ToolError("WinPE không có winload phù hợp với kiểu khởi động của máy.")
        if is_uefi() and secure_boot_on() and pca2011_revoked() and \
                b"Windows UEFI CA 2023" not in (m / self.winload.lstrip("\\")).read_bytes():
            raise ToolError("Máy đã chặn chứng chỉ Secure Boot cũ (PCA 2011) nên WinPE trong bộ cài này sẽ không khởi "
                            "động được.\nHãy dùng ISO Windows phát hành từ 2025 trở đi, hoặc tạm tắt Secure Boot trong BIOS.")
        self.step("Lưu WinPE")
        run(["dism", "/English", "/Unmount-Image", f"/MountDir:{m}", "/Commit"], on_pct=self.pct)
        self.mounted = None

    def _winre(self, boot):
        """File WIM/ESD rời không kèm WinPE: mượn WinRE của máy."""
        cands = [os.path.join(os.environ["SystemRoot"], r"System32\Recovery\Winre.wim")]
        m = re.search(r"\\\\\?\\GLOBALROOT\\\S+", run(["reagentc", "/info"], check=False))
        if m:
            cands.insert(0, m.group().rstrip("\\") + r"\Winre.wim")
        for c in cands:
            try:
                f = open(c, "rb")
            except OSError:
                continue
            with f:
                n = f.seek(0, 2)
                f.seek(0)
                copy_stream(f, boot, n, self.pct, self.cancel)
            return
        raise ToolError("File WIM/ESD này không kèm WinPE và máy không còn WinRE. "
                        "Hãy dùng ISO gốc của Microsoft.")

    # ------------------------------------------------------------------
    def _markers(self):
        self.step("Đánh dấu phân vùng đích và phân vùng khởi động")
        j, ds = self.j, disks.scan()
        target = self.target if j.wipe else j.part
        d, cur = disks.by_letter(ds, target.letter)
        if not cur or (cur.offset, cur.disk) != (target.offset, target.disk):
            raise ToolError("Phân vùng đích đã thay đổi, dừng lại để an toàn.")
        bp = disks.boot_partition(ds, d, is_uefi())
        if not bp:
            raise ToolError("Không tìm thấy phân vùng khởi động.")
        self.boot_is_target = (bp.disk, bp.offset) == (cur.disk, cur.offset)
        for root, name in ((cur.root, "WRTARGET"), (bp.root, "WRBOOT")):
            f = f"{root}{name}_{j.id}.tag"
            try:
                with open(f, "w") as h:
                    h.write(j.id)
            except OSError as e:
                raise ToolError(f"Không ghi được dấu nhận dạng ({name}): {e}")
            self.markers.append(f)

    def _write_job(self, old=()):
        j = self.j
        (self.dir / "engine.cmd").write_bytes((res("payload") / "engine.cmd").read_bytes())
        (self.dir / "job.cmd").write_text("\n".join([
            f'set "JOB={j.id}"', f'set "WIMREL={self.wimrel}"', f'set "WIMINDEX={j.image.index}"',
            f'set "FW={"UEFI" if is_uefi() else "BIOS"}"',
            f'set "BOOT_IS_TARGET={int(self.boot_is_target)}"',
            f'set "OLD_ENTRIES={" ".join(old)}"', f'set "MODE={"OLD" if j.mode == "oldkeep" else "CLEAN"}"', ""]),
            "ascii")

    def _bcd(self):
        self.step("Tạo mục khởi động một lần")
        d = self.dir
        rel = os.path.splitdrive(str(d))[1]

        def create(*a):
            g = GUID.search(run(["bcdedit", "/create", *a]))
            if not g:
                raise ToolError("bcdedit không trả về mã mục khởi động.")
            self.entries.append(g.group())
            return g.group()

        rd = create("/d", "WinRescue RAMDisk", "/device")
        pe = create("/d", "WinRescue Setup", "/application", "osloader")
        dev = f"ramdisk=[{d.drive}]{rel}\\boot.wim,{rd}"
        for a in ((rd, "ramdisksdidevice", f"partition={d.drive}"), (rd, "ramdisksdipath", rel + r"\boot.sdi"),
                  (pe, "device", dev), (pe, "osdevice", dev), (pe, "path", self.winload),
                  (pe, "systemroot", r"\Windows"), (pe, "winpe", "yes"), (pe, "detecthal", "yes")):
            run(["bcdedit", "/set", *a])
        g = GUID.search(run(["bcdedit", "/enum", "{current}", "/v"]))
        self._write_job([x for x in (pe, rd, g and g.group()) if x])
        if self.j.part.bitlocker:
            run(["manage-bde", "-protectors", "-disable", f"{self.j.part.letter}:", "-RebootCount", "1"])
            self.suspended = True
        run(["bcdedit", "/bootsequence", pe])

    def _run_live(self):
        if self.cancel():
            raise Cancelled()
        fail = []
        names = {"1": "Kiểm tra lần cuối",
                 "2": "Chuyển Windows cũ vào Windows.old" if self.j.mode == "oldkeep" else "Format phân vùng đích",
                 "3": "Bung Windows",
                 "4": "Nạp driver", "5": "Chép cấu hình và phần mềm", "6": "Tạo file khởi động",
                 "7": "Dọn dẹp"}

        def line(t):
            m = re.match(r"\[\[STEP (\d)\]\]", t)
            if m:
                if m[1] == "2":
                    self.formatting = True
                    self.ui("nocancel", None)
                log("STEP " + names[m[1]])
                self.ui("step", names[m[1]])
            elif t.startswith("[[FAIL]]"):
                fail.append(t[8:].strip())
            elif t.strip() and "%" not in t and not t.startswith("[["):
                self.ui("line", t.strip())

        out = run(f'cmd.exe /d /c ""{self.dir}\\engine.cmd" LIVE"', check=False, on_line=line, on_pct=self.pct)
        if "[[DONE]]" not in out:
            raise ToolError((fail[0] if fail else "Engine dừng bất thường.") +
                            f"\nNhật ký: {self.dir}\\engine.log")
        if not self.j.opts.get("keep_stage"):
            for n in ("install.wim", "install.esd"):
                (self.dir / n).unlink(missing_ok=True)
            for n in ("drivers", "post", "scratch"):
                shutil.rmtree(self.dir / n, ignore_errors=True)

    # ------------------------------------------------------------------
    def rollback(self):
        """Đưa máy về như cũ khi hủy hoặc lỗi trước lúc format."""
        log("ROLLBACK")
        if self.mounted:
            run(["dism", "/English", "/Unmount-Image", f"/MountDir:{self.mounted}", "/Discard"], check=False)
            self.mounted = None
        if self.entries:
            run(["bcdedit", "/deletevalue", "{bootmgr}", "bootsequence"], check=False)
            for g in reversed(self.entries):
                run(["bcdedit", "/delete", g, "/f"], check=False)
            self.entries = []
        if self.suspended:
            run(["manage-bde", "-protectors", "-enable", f"{self.j.part.letter}:"], check=False)
            self.suspended = False
        for f in self.markers:
            try:
                os.unlink(f)
            except OSError:
                pass
        self.markers = []
        if self.dir and self.dir.exists():
            shutil.rmtree(self.dir, ignore_errors=True)
            try:
                self.dir.parent.rmdir()      # chỉ xóa được khi rỗng
            except OSError:
                pass
        if self.auto_letter and not self.j.wipe:
            p = disks.by_letter(disks.scan(), self.auto_letter)[1]
            if p and p.label == BUFFER_LABEL and p.disk == self.j.disk.number:
                try:
                    diskpart(f"select volume {self.auto_letter}", "delete partition override")
                    diskpart(f"select volume {self.j.part.letter}", "extend")
                    self.auto_letter = ""
                except ToolError as e:
                    log(f"Không gộp lại được vùng đệm: {e}")


def prepare_pe(sys32: Path, job_id: str):
    """Ghi trình khởi chạy vào WinPE đã mount (winpeshl.ini được ưu tiên hơn setup.exe)."""
    launch = (res("payload") / "launch.cmd").read_bytes().replace(b"@JOB@", job_id.encode())
    (sys32 / "wrlaunch.cmd").write_bytes(launch)
    (sys32 / "winpeshl.ini").write_bytes(
        b"[LaunchApps]\r\n%SYSTEMROOT%\\System32\\cmd.exe, /k %SYSTEMROOT%\\System32\\wrlaunch.cmd\r\n")
    need = ("diskpart.exe", "bcdboot.exe", "bcdedit.exe", "mountvol.exe", "format.com", "xcopy.exe",
            "find.exe", "Dism.exe")
    missing = [x for x in need if not (sys32 / x).exists()]
    if missing:
        raise ToolError("WinPE trong bộ cài bị lược bỏ mất công cụ: " + ", ".join(missing) +
                        ".\nHãy dùng ISO gốc của Microsoft.")


def is_storage_inf(path) -> bool:
    raw = Path(path).read_bytes()
    txt = raw.decode("utf-16", "ignore") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("latin-1")
    m = re.search(r"^\s*ClassGuid\s*=\s*(\{[^}]+\})", txt, re.I | re.M)
    return bool(m and m.group(1).lower() in STORAGE_CLASSES)


def reboot():
    run(["wpeutil", "reboot"] if in_winpe() else ["shutdown", "/r", "/t", "3"])
