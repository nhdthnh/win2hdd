"""Hai cách cài giữ dữ liệu: chạy Windows Setup của bộ cài ngay trong Windows đang chạy.

  upgrade   Sửa / nâng cấp Windows: giữ ứng dụng, dữ liệu, tài khoản  (setup /auto upgrade)
  keepdata  Cài lại, giữ tài khoản và dữ liệu, bỏ ứng dụng           (setup /auto dataonly)

Setup chạy với /noreboot: chuẩn bị xong thì dừng, tool đếm ngược rồi khởi động lại. Trước lúc khởi
động lại, Windows cũ chưa bị đụng tới; hủy thì xóa mục khởi động và thư mục tạm của Setup.
"""
import os
import re
import shutil
import subprocess
import time
import winreg

from . import engine, iso
from .util import (NO_WINDOW, Cancelled, ToolError, human, in_winpe, is_admin, keep_awake, keep_log, log, powershell,
                   run, system_drive)

ARGS = {"upgrade": "upgrade", "keepdata": "dataonly"}
BT = "$WINDOWS.~BT"
# Mã lỗi hay gặp của Windows Setup
CODES = {
    0xC1900101: "Driver không tương thích làm Setup quay lui. Hãy cập nhật driver (nhất là ổ đĩa, đồ họa) rồi thử lại.",
    0xC1900107: "Windows còn bản cài cũ chờ dọn. Hãy khởi động lại máy rồi thử lại.",
    0xC1900200: "Máy không đạt cấu hình tối thiểu của bản Windows này (TPM, CPU, Secure Boot...).",
    0xC1900202: "Máy không đạt cấu hình tối thiểu của bản Windows này.",
    0xC1900204: "Bộ cài khác phiên bản, ngôn ngữ hoặc kiến trúc với Windows đang chạy nên không giữ được như đã chọn.",
    0xC1900208: "Có ứng dụng không tương thích chặn việc nâng cấp. Gỡ phần mềm diệt virus/VPN rồi thử lại.",
    0xC190020E: "Ổ C: không đủ chỗ trống cho Windows Setup.",
    0x8007001F: "Một thiết bị/driver ngừng hoạt động trong lúc cài.",
    0x80070070: "Ổ C: không đủ chỗ trống cho Windows Setup.",
}


def _reg(path, name, hive=winreg.HKEY_LOCAL_MACHINE):
    try:
        with winreg.OpenKey(hive, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def current_build() -> int:
    b = str(_reg(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuild") or "0")
    return int(b) if b.isdigit() else 0


def current_lang() -> str:
    """Ngôn ngữ cài đặt gốc của Windows đang chạy, dạng en-US."""
    import locale
    code = _reg(r"SYSTEM\CurrentControlSet\Control\Nls\Language", "InstallLanguage") or ""
    try:
        return (locale.windows_locale.get(int(code, 16)) or "").replace("_", "-")
    except ValueError:
        return ""


def validate(job):
    err, warn = [], []
    o = job.opts
    if in_winpe():
        err.append("Cách cài này chỉ dùng được khi đang chạy Windows, không dùng trong WinPE.")
        return err, warn
    if not is_admin():
        err.append("Cần chạy tool bằng quyền Administrator.")
    if not (job.part and job.part.letter == system_drive()):
        err.append(f"Cách cài này chỉ áp dụng cho Windows đang chạy (ổ {system_drive()}:). "
                   "Muốn cài lên phân vùng khác hãy chọn 'Cài sạch'.")
    if job.source.kind != "iso":
        err.append("Cách cài này cần file ISO đầy đủ (có setup.exe), không dùng được file WIM/ESD rời.")
    else:
        try:
            with iso.Iso(job.source.path) as i:
                if "setup.exe" not in i.files:
                    err.append("ISO không có setup.exe nên không chạy được Windows Setup.")
        except (OSError, ToolError) as e:
            err.append(f"Không đọc được ISO: {e}")
    m = re.match(r"\d+", job.image.build)
    if m and int(m.group()) < current_build():
        err.append(f"Bộ cài (build {m.group()}) cũ hơn Windows đang chạy (build {current_build()}): "
                   "Setup không cho giữ dữ liệu. Hãy dùng bộ cài mới hơn hoặc chọn 'Cài sạch'.")
    if job.image.arch not in ("amd64", "") and os.environ.get("PROCESSOR_ARCHITECTURE", "").lower() == "amd64":
        err.append("Bộ cài khác kiến trúc (32/64-bit) với Windows đang chạy.")
    cur = current_lang()
    if o.get("mode") == "upgrade" and cur and job.image.lang and cur.lower() != job.image.lang.lower():
        err.append(f"Bộ cài tiếng {job.image.lang}, Windows đang chạy tiếng {cur}: không giữ được ứng dụng. "
                   "Chọn 'Cài lại, giữ tài khoản, dữ liệu' hoặc tải bộ cài cùng ngôn ngữ.")
    if job.part and job.part.free < 20 * engine.GB:
        err.append(f"Ổ {job.part.letter}: chỉ còn {human(job.part.free)} trống, Windows Setup cần ít nhất 20 GB.")
    warn.append("Windows Setup tự chọn phiên bản (Home/Pro...) theo bản quyền đang dùng, không theo lựa chọn ở bước 1.")
    if o.get("mode") == "keepdata":
        warn.append("Mọi ứng dụng đã cài sẽ bị gỡ; dữ liệu và tài khoản được giữ lại.")
    return err, warn


def _bt_entries():
    """Mục khởi động do Windows Setup tạo (trỏ vào $WINDOWS.~BT)."""
    out = run(["bcdedit", "/enum", "all", "/v"], check=False)
    return [m.group() for blk in re.split(r"\r?\n\s*\r?\n", out) if BT.lower() in blk.lower()
            for m in [engine.GUID.search(blk)] if m]


def _alive(name) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"], capture_output=True,
                         creationflags=NO_WINDOW).stdout.decode("oem", "ignore")
    return name.lower() in out.lower()


def _kill():
    for n in ("SetupHost.exe", "setupprep.exe", "setup.exe"):
        subprocess.run(["taskkill", "/T", "/F", "/IM", n], capture_output=True, creationflags=NO_WINDOW)


class Runner:
    """Cùng giao diện với engine.Runner: execute(), rollback(), formatting, j."""
    formatting = False

    def __init__(self, job, ui, cancel=lambda: False):
        self.j, self.ui, self.cancel = job, ui, cancel
        self.mounted = False
        self.letter = ""

    def step(self, text):
        if self.cancel():
            raise Cancelled()
        log("STEP " + text)
        self.ui("step", text)

    def execute(self):
        j = self.j
        self.step("Kiểm tra điều kiện an toàn")
        errors, _ = engine.validate(j)
        if errors:
            raise ToolError("\n".join(errors))
        keep_log(live=True)
        keep_awake(True)
        try:
            self._mount()
            self._setup()
            if not _bt_entries():
                raise ToolError("Windows Setup kết thúc nhưng chưa sẵn sàng cài. Xem C:\\$WINDOWS.~BT\\Sources\\Panther\\setuperr.log")
            self.ui("ready", "reboot")
        except BaseException:
            self.rollback()
            raise
        finally:
            self._unmount()
            keep_awake(False)

    def _mount(self):
        self.step("Mở file ISO")
        p = self.j.source.path.replace("'", "''")
        out = powershell(f"$d=Get-DiskImage -ImagePath '{p}'; if(-not $d.Attached){{$d=Mount-DiskImage -ImagePath '{p}' "
                         f"-PassThru; 'MOUNTED'}}; ($d|Get-Volume).DriveLetter")
        self.mounted = "MOUNTED" in out
        m = re.search(r"^([A-Z])\s*$", out, re.M)
        if not m:
            raise ToolError("Windows không mở được file ISO (thiếu dịch vụ ổ ảo?).")
        self.letter = m.group(1)

    def _unmount(self):
        if self.mounted:
            p = self.j.source.path.replace("'", "''")
            powershell(f"Dismount-DiskImage -ImagePath '{p}' | Out-Null", check=False)
            self.mounted = False

    def _setup(self):
        mode = ARGS[self.j.opts["mode"]]
        self.step("Windows Setup đang chuẩn bị (thường 20-60 phút, máy vẫn dùng được)")
        exe = f"{self.letter}:\\setup.exe"
        args = [exe, "/auto", mode, "/quiet", "/noreboot", "/dynamicupdate", "disable", "/compat", "ignorewarning",
                "/telemetry", "disable", "/showoobe", "none"]
        log("RUN " + " ".join(args))
        p = subprocess.Popen(args, creationflags=NO_WINDOW)
        vol = r"SYSTEM\Setup\MoSetup\Volatile"
        last = -1
        while p.poll() is None or _alive("SetupHost.exe"):
            if self.cancel():
                _kill()
                raise Cancelled()
            v = _reg(vol, "SetupProgress")
            if isinstance(v, int) and v != last:
                last = v
                self.ui("pct", min(v, 100))
            time.sleep(2)
        rc = p.returncode & 0xFFFFFFFF
        log(f"setup.exe thoát mã 0x{rc:08X}")
        if rc not in (0, 3010) and not _bt_entries():
            raise ToolError(CODES.get(rc, f"Windows Setup báo lỗi 0x{rc:08X}.") +
                            "\nChưa có gì thay đổi trên máy. Chi tiết: C:\\$WINDOWS.~BT\\Sources\\Panther\\setuperr.log")

    def rollback(self):
        """Hủy trước khi khởi động lại: Windows cũ vẫn nguyên vẹn."""
        log("ROLLBACK setup")
        _kill()
        for g in _bt_entries():
            run(["bcdedit", "/delete", g, "/f"], check=False)
        run(["bcdedit", "/deletevalue", "{bootmgr}", "bootsequence"], check=False)
        run(["bcdedit", "/default", "{current}"], check=False)
        shutil.rmtree(f"{system_drive()}:\\{BT}", ignore_errors=True)
        self._unmount()
