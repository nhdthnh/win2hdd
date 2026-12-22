"""Giao diện chính."""
import os
import platform
import queue
import threading
import traceback
import webbrowser
import winreg
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import APP, TAGLINE, VERSION, apps, disks, drivers, engine, icons, net, rescue, tweaks, update, upgrade, wim
from .util import (Cancelled, ToolError, app_dir, human, in_winpe, is_admin, is_uefi, keep_log, list_profiles, load_profile,
                   load_settings, log, res, save_profile, save_settings, system_drive)

BG, CARD, LINE = "#F3F5FA", "#FFFFFF", "#D5DBE7"
INK, MUTED = "#17202F", "#5C6880"
NAVY, BLUE, BLUE_H = "#131B2C", "#1F6FC4", "#185A9F"
AMBER, GREEN, RED = "#A86408", "#1E7F46", "#B3261E"
SECRETS = ("password", "telegram_token", "telegram_chat", "remote_password")
DEFAULTS = {"computer": "MY-PC", "user": "Admin", "password": "", "telegram_token": "", "telegram_chat": "",
            "remote_password": "", "remember": False, "reboot_after": True, "keep_stage": False,
            "drivers": True, "wifi": True, "backup_data": False, "office": next(iter(apps.OFFICE)),
            "tweaks": tweaks.DEFAULT, "apps": [a["id"] for a in apps.catalog() if a.get("default")],
            "mode": "clean", "driver_groups": list(drivers.IDS)}
COUNTDOWN = 30      # giây chờ trước khi tự khởi động lại để cài


FAMILY = "Tahoma" if in_winpe() else "Segoe UI"     # WinPE thường thiếu Segoe UI kiểu thường


def font(size=13, weight="normal"):
    return ctk.CTkFont(FAMILY, size, weight)


def label(parent, text="", size=13, color=INK, weight="normal", **kw):
    return ctk.CTkLabel(parent, text=text, font=font(size, weight), text_color=color, anchor="w",
                        justify="left", height=kw.pop("height", 20), **kw)


def button(parent, text, cmd, primary=False, **kw):
    style = dict(fg_color=BLUE, hover_color=BLUE_H, text_color="white") if primary else \
        dict(fg_color=CARD, hover_color="#E6ECF6", text_color=INK, border_width=1, border_color="#B9C3D6")
    return ctk.CTkButton(parent, text=text, command=cmd, font=font(13, "bold" if primary else "normal"),
                         corner_radius=8, height=kw.pop("height", 36), **{**style, **kw})


def card(parent, **kw):
    return ctk.CTkFrame(parent, fg_color=CARD, border_width=1, border_color=LINE, corner_radius=10, **kw)


def entry(parent, var, width=180, **kw):
    return ctk.CTkEntry(parent, textvariable=var, width=width, height=34, font=font(), corner_radius=6,
                        border_width=1, border_color="#B9C3D6", fg_color=CARD, text_color=INK, **kw)


def check(parent, text, var, **kw):
    return ctk.CTkCheckBox(parent, text=text, variable=var, font=font(), text_color=INK, fg_color=BLUE,
                           hover_color=BLUE_H, checkbox_width=20, checkbox_height=20, corner_radius=5,
                           border_width=2, border_color="#7D8AA3", **kw)


def combo(parent, values, cmd=None, width=300, **kw):
    return ctk.CTkOptionMenu(parent, values=values, command=cmd, width=width, height=34, font=font(),
                             dropdown_font=font(), fg_color="#E9EEF7", button_color="#CBD5E7",
                             button_hover_color="#B9C6DE", text_color=INK, corner_radius=6,
                             dropdown_fg_color=CARD, dropdown_text_color=INK, anchor="w",
                             dynamic_resizing=False, **kw)


def sysinfo():
    import ctypes

    class Mem(ctypes.Structure):
        _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + \
                   [(x, ctypes.c_ulonglong) for x in ("total", "a", "b", "c", "d", "e", "f")]
    m = Mem()
    m.n = ctypes.sizeof(m)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))

    def reg(path, name):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
                return str(winreg.QueryValueEx(k, name)[0]).strip()
        except OSError:
            return ""
    nt = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    build = reg(nt, "CurrentBuild")
    osname = reg(nt, "ProductName") or platform.platform()
    if build.isdigit() and int(build) >= 22000:
        osname = osname.replace("Windows 10", "Windows 11")
    cpu = reg(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString") or platform.processor()
    for junk in ("(R)", "(TM)", " CPU", "th Gen Intel"):
        cpu = cpu.replace(junk, " Intel" if junk.startswith("th") else "")
    return {"ram": human(m.total), "cpu": " ".join(cpu.split("@")[0].split()),
            "os": "WinPE " + build if in_winpe() else f"{osname} ({build})",
            "fw": "UEFI" if is_uefi() else "Legacy BIOS"}


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        ctk.set_appearance_mode("light")
        self.title(f"{APP} {VERSION}")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.minsize(min(1000, sw), min(660, sh - 60))
        if sw < 1120 or sh < 780:          # WinPE hay chạy 1024x768
            self.geometry(f"{sw}x{sh - 60}+0+0")
            self.after(100, lambda: self.state("zoomed"))
        else:
            self.geometry(f"1080x720+{(sw - 1080) // 2}+{(sh - 760) // 2}")
        ico = res("../app.ico")
        if ico.exists():
            try:
                self.after(250, lambda: self.iconbitmap(str(ico)))
            except Exception:
                pass
        self.q, self.busy, self.stop = queue.Queue(), False, threading.Event()
        self.opts = {**DEFAULTS, **load_settings()}
        self.source, self.disks, self.runner, self.info = None, [], None, sysinfo()
        self.page = None
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._header()
        self.body = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.body.pack(fill="both", expand=True, padx=24, pady=(16, 16))
        self.home()
        self.after(60, self._pump)
        self.rescan()
        update.cleanup()
        self.after(1500, self._check_update)

    # ---- hạ tầng ------------------------------------------------------
    def _header(self):
        h = ctk.CTkFrame(self, fg_color=NAVY, corner_radius=0, height=50)
        h.pack(fill="x")
        h.pack_propagate(False)
        ctk.CTkLabel(h, text="", image=ctk.CTkImage(icons.logo(56), size=(28, 28))).pack(side="left", padx=(18, 10))
        label(h, APP, 16, "white", "bold").pack(side="left")
        label(h, f"{self.info['fw']} · {self.info['ram']} RAM", 12, "#A9C7EC").pack(side="left", padx=16)
        label(h, f"v{VERSION}", 12, "#A9C7EC").pack(side="left")
        self.upd_box = ctk.CTkFrame(h, fg_color=NAVY)
        self.upd_box.pack(side="right", padx=(0, 14))
        if not is_admin():
            label(h, "Chưa có quyền Administrator: chỉ xem được, không cài được", 12, "#FFC670").pack(
                side="right", padx=18)

    def _pump(self):
        try:
            while True:
                fn, a = self.q.get_nowait()
                try:
                    fn(*a)
                except Exception:
                    log(traceback.format_exc())
                    keep_log()
        except queue.Empty:
            pass
        self.after(60, self._pump)

    def post(self, fn, *a):
        self.q.put((fn, a))

    def task(self, fn, done=None, fail=None):
        """Chạy fn ở luồng nền; done/fail chạy lại trên luồng giao diện."""
        def work():
            try:
                r = fn()
            except Cancelled:
                self.post(fail or self.error, "Đã hủy.")
            except ToolError as e:
                log(f"LỖI {e}")
                keep_log()
                self.post(fail or self.error, str(e))
            except Exception as e:
                log(traceback.format_exc())
                keep_log()
                self.post(fail or self.error, f"Lỗi không mong đợi: {e}\nChi tiết trong Apps\\WinRescue.log")
            else:
                if done:
                    self.post(done, r)
        threading.Thread(target=work, daemon=True).start()

    def error(self, msg):
        messagebox.showerror(APP, msg, parent=self)

    def clear(self, title="", sub=""):
        for w in self.body.winfo_children():
            w.destroy()
        if title:
            top = ctk.CTkFrame(self.body, fg_color=BG)
            top.pack(fill="x", pady=(0, 12))
            self.back = button(top, "←  Trang chính", self.home, width=120, height=34)
            self.back.pack(side="left", padx=(0, 16))
            t = ctk.CTkFrame(top, fg_color=BG)
            t.pack(side="left")
            label(t, title, 19, weight="bold", height=26).pack(anchor="w")
            if sub:
                label(t, sub, 12, MUTED).pack(anchor="w")

    def rescan(self):
        def done(ds):
            self.disks = ds
            if self.page == "home":
                self._status()
            elif self.page == "install":
                self._targets()
        self.task(disks.scan, done)

    def save(self):
        keep = {k: v for k, v in self.opts.items() if self.opts.get("remember") or k not in SECRETS}
        try:
            save_settings(keep)
        except OSError as e:
            self.error(f"Không lưu được cài đặt vào tool (USB chống ghi?): {e}")

    # ---- tự cập nhật ---------------------------------------------------
    def _check_update(self):
        if not update.exe():
            return

        def done(info):
            if info:
                self.upd = info
                button(self.upd_box, f"Có bản mới v{info['version']}  ·  Cập nhật", self._update, True,
                       width=220, height=32).pack()
        # Không có mạng (thường gặp trong WinPE) thì im lặng
        self.task(update.check, done, lambda m: log(f"Không kiểm tra được bản mới: {m}"))

    def _update(self):
        if self.busy or self.runner:
            return self.error("Tool đang làm việc hoặc đang chờ khởi động lại để cài. Hãy cập nhật sau.")
        info = self.upd
        notes = info["notes"][:900] or "(không có ghi chú)"
        if not messagebox.askyesno(APP, f"Cập nhật từ v{VERSION} lên v{info['version']} "
                                        f"({human(info['size'])})?\n\n{notes}\n\n"
                                        "Tool sẽ tự mở lại sau khi cập nhật, cấu hình được giữ nguyên.", parent=self):
            return
        self._progress(f"Cập nhật lên v{info['version']}", update.PAGE)
        self.busy = True
        self.l_step.configure(text="Đang tải bản mới")
        info_cb = lambda t: self.post(lambda x: self.l_pct.configure(text=x), t)

        def work():
            return update.apply(info, lambda v: self.post(self.pbar.set, v / 100), info_cb, self.stop.is_set)

        def ok(path):
            self.busy = False
            update.restart(path)
            self.destroy()

        def fail(m):
            self.busy = False
            self.l_step.configure(text="Không cập nhật được", text_color=RED)
            self.say(m)
            self.b_cancel.pack_forget()
            self.back.configure(state="normal")
        self.task(work, ok, fail)

    def on_close(self):
        if self.busy:
            messagebox.showwarning(APP, "Tool đang làm việc. Hãy bấm Hủy và chờ hoàn nguyên xong.", parent=self)
            return
        if self.runner:
            a = messagebox.askyesnocancel(
                APP, "Máy đã sẵn sàng cài ở lần khởi động tới.\n\nCó: giữ nguyên và thoát (khởi động lại là cài)."
                "\nKhông: hủy cài đặt, trả máy về như cũ.", parent=self)
            if a is None:
                return
            if a is False:
                self._undo(self.destroy)
                return
        self.destroy()

    # ---- trang chính --------------------------------------------------
    def home(self):
        self.page = "home"
        self.clear()
        label(self.body, "Cài lại Windows, không cần USB boot", 24, BLUE, "bold", height=34).pack(anchor="w")
        label(self.body, TAGLINE, 13, MUTED).pack(anchor="w")
        self.status = card(self.body)
        self.status.pack(side="bottom", fill="x")
        mid = ctk.CTkFrame(self.body, fg_color=BG)
        mid.pack(expand=True)
        big = self._tile(mid, icons.install(224), 112, "Cài lại Windows",
                         "Chọn ISO / WIM / ESD, chọn phân vùng, cài sạch", self.install, 330, 336, True)
        big.grid(row=0, column=0, rowspan=3, padx=(0, 16))
        for i, (ic, t, s, c) in enumerate((
                (icons.download(112), "Tải Windows", "Bản chính hãng từ Microsoft\nhoặc dán link trực tiếp", self.downloads),
                (icons.gear(112), "Tùy chọn & phần mềm", "Tinh chỉnh, phần mềm tự cài,\ntài khoản, báo cáo Telegram", self.options),
                (icons.rescue(112), "Công cụ cứu hộ", "Nạp boot, sao lưu dữ liệu,\ndriver, sửa lỗi hệ thống", self.rescue_page))):
            self._tile(mid, ic, 56, t, s, c, 340, 101, False).grid(row=i, column=1, pady=(0 if i == 0 else 16, 0))
        self._status()

    def _tile(self, parent, img, size, title, sub, cmd, w, h, big):
        f = card(parent, width=w, height=h, cursor="hand2")
        f.pack_propagate(False)
        pic = ctk.CTkLabel(f, text="", image=ctk.CTkImage(img, size=(size, size)))
        if big:
            pic.pack(pady=(62, 18))
            t, s = label(f, title, 20, weight="bold", height=28), label(f, sub, 13, MUTED)
            t.pack()
            s.pack()
        else:
            pic.pack(side="left", padx=16)
            box = ctk.CTkFrame(f, fg_color=CARD)
            box.pack(side="left")
            t, s = label(box, title, 15, weight="bold", height=22), label(box, sub, 12, MUTED, height=34)
            t.pack(anchor="w")
            s.pack(anchor="w")

        def hover(on):
            f.configure(border_color=BLUE if on else LINE)
        for wdg in [f, pic, t, s] + ([] if big else [box]):
            wdg.bind("<Button-1>", lambda e: cmd())
            wdg.bind("<Enter>", lambda e: hover(True))
            wdg.bind("<Leave>", lambda e: hover(False))
        return f

    def _status(self):
        for w in self.status.winfo_children():
            w.destroy()
        sysd, sysp = disks.by_letter(self.disks, system_drive())
        cols = (("KHỞI ĐỘNG", self.info["fw"], f"Ổ hệ thống: {sysd.style}" if sysd else "Không có ổ hệ thống"),
                ("MÁY", self.info["cpu"][:30], self.info["ram"] + " RAM"),
                ("HỆ ĐIỀU HÀNH", self.info["os"][:34], ""),
                ("Ổ ĐĨA", f"{len(self.disks)} ổ" if self.disks else "Đang quét...",
                 f"Vùng đệm gợi ý: {self._best_stage(sysp)}" if self.disks else ""))
        for i, (a, b, c) in enumerate(cols):
            f = ctk.CTkFrame(self.status, fg_color=CARD)
            f.grid(row=0, column=i, padx=(18, 4), pady=10, sticky="w")
            label(f, a, 11, MUTED, "bold", height=16).pack(anchor="w")
            label(f, b, 13, INK, "bold").pack(anchor="w")
            label(f, c, 12, MUTED, height=16).pack(anchor="w")
            self.status.grid_columnconfigure(i, weight=1)
        button(self.status, "Quét lại", self.rescan, width=90).grid(row=0, column=9, padx=16)

    def _best_stage(self, target, wipe_disk=None):
        ok = [(p.free, p.letter) for d in self.disks for p in d.parts
              if p.letter and p.fs == "NTFS" and not p.bitlocker and p is not target and d is not wipe_disk
              and d is not None and (in_winpe() or not d.external) and p.free > 12 * engine.GB]
        if ok:
            return max(ok)[1] + ":"
        return "Tự tạo"

    # ---- trang cài đặt ------------------------------------------------
    def install(self):
        self.page = "install"
        self.clear("Cài lại Windows", "Không có gì bị xóa cho tới khi bạn xác nhận ở bước cuối")
        bar = ctk.CTkFrame(self.body, fg_color=BG)
        bar.pack(side="bottom", fill="x", pady=(12, 0))
        button(bar, "Chuẩn bị cài: kiểm tra máy  →", self._review, True, width=260, height=42).pack(side="right")
        button(bar, "Tùy chọn & phần mềm", self.options, height=42).pack(side="right", padx=10)
        self.hint = label(bar, "", 12, MUTED)
        self.hint.pack(side="left")

        a = card(self.body)
        a.pack(fill="x", pady=(0, 10))
        label(a, "1.  Bộ cài Windows", 14, weight="bold").grid(row=0, column=0, sticky="w", padx=16, pady=(10, 4))
        row = ctk.CTkFrame(a, fg_color=CARD)
        row.grid(row=1, column=0, sticky="ew", padx=16)
        a.grid_columnconfigure(0, weight=1)
        self.v_src = ctk.StringVar(value=self.source.path if self.source else "")
        button(row, "Chọn file...", self._browse, width=110, height=34).pack(side="right", padx=(8, 0))
        e = entry(row, self.v_src)
        e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda _: self._load(self.v_src.get()))
        self.cb_img = combo(row, ["Chưa chọn file ISO / WIM / ESD"], width=360)
        self.cb_img.pack(side="right", padx=(8, 0))
        row.grid_configure(pady=(0, 12))
        if self.source:
            self._show_images()

        m = card(self.body)
        m.pack(fill="x", pady=(0, 10))
        label(m, "2.  Cách cài", 14, weight="bold").grid(row=0, column=0, columnspan=4, sticky="w", padx=16, pady=(10, 4))
        self.mode_tiles = {}
        for i, (k, (t, keep, lose, tag)) in enumerate(engine.MODES.items()):
            f = ctk.CTkFrame(m, fg_color=CARD, border_width=2, border_color=LINE, corner_radius=8, cursor="hand2")
            f.grid(row=1, column=i, sticky="nsew", padx=(16 if i == 0 else 6, 16 if i == 3 else 0), pady=(0, 10))
            m.grid_columnconfigure(i, weight=1, uniform="m")
            parts = [label(f, t, 13, weight="bold", height=18)]
            parts[0].grid(row=0, column=0, sticky="w", padx=(10, 4), pady=(6, 0))
            if tag:
                parts.append(label(f, tag, 11, RED if tag == "Xóa ổ" else AMBER, "bold", height=18))
                parts[-1].grid(row=0, column=1, sticky="e", padx=(0, 10), pady=(6, 0))
            f.grid_columnconfigure(1, weight=1)
            parts.append(label(f, "✓ " + keep + ("   ✕ " + lose if lose else ""), 12, GREEN if not lose else MUTED,
                               height=18))
            parts[-1].grid(row=1, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 7))
            for w in [f] + parts:
                w.bind("<Button-1>", lambda e, k=k: self._set_mode(k))
            self.mode_tiles[k] = f

        c = card(self.body)
        c.pack(side="bottom", fill="x", pady=(10, 0))
        label(c, "4.  Vùng đệm và những gì giữ lại", 14, weight="bold").grid(
            row=0, column=0, columnspan=6, sticky="w", padx=16, pady=(10, 4))
        label(c, "Phân vùng đệm").grid(row=1, column=0, padx=(16, 8), pady=(0, 12))
        self.cb_stage = combo(c, ["Tự tạo"], width=230)
        self.cb_stage.grid(row=1, column=1, pady=(0, 12))
        self.keep, self.keep_w = {}, []
        for i, (k, t) in enumerate((("drivers", "Driver"), ("wifi", "Mang theo Wi-Fi"),
                                    ("backup_data", "Sao lưu dữ liệu cá nhân"))):
            v = ctk.BooleanVar(value=self.opts[k])
            self.keep[k] = v
            w = check(c, t, v)
            w.grid(row=1, column=2 + 2 * i, padx=(18, 0), pady=(0, 12))
            self.keep_w.append(w)
            if k == "drivers":
                self.b_drv = button(c, self._drv_text(), self._driver_dialog, width=120, height=30)
                self.b_drv.grid(row=1, column=3, padx=(6, 0), pady=(0, 12))
                self.keep_w.append(self.b_drv)
        self.l_setup = label(c, "", 12, MUTED)
        self.l_setup.grid(row=2, column=0, columnspan=8, sticky="w", padx=16, pady=(0, 10))

        b = card(self.body)
        b.pack(fill="both", expand=True)
        top = ctk.CTkFrame(b, fg_color=CARD)
        top.pack(fill="x", padx=16, pady=(10, 2))
        label(top, "3.  Cài vào đâu", 14, weight="bold").pack(side="left")
        self.v_wipe = ctk.BooleanVar(value=False)
        self.c_wipe = check(top, "Hiện lựa chọn xóa cả ổ (SSD mới, đổi sang GPT)", self.v_wipe, command=self._targets)
        self.c_wipe.pack(side="right")
        self.tlist = ctk.CTkScrollableFrame(b, fg_color=CARD, corner_radius=0)
        self.tlist.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.v_target = ctk.StringVar()
        self._targets()
        self._set_mode(self.opts.get("mode", "clean"))

    def _set_mode(self, k):
        if k not in engine.MODES:
            k = "clean"
        self.opts["mode"] = k
        for n, f in self.mode_tiles.items():
            on = n == k
            f.configure(border_color=BLUE if on else LINE, fg_color="#EAF2FC" if on else CARD)
            for w in f.winfo_children():
                w.configure(fg_color="#EAF2FC" if on else CARD)
        setup = k in engine.SETUP_MODES
        for w in self.keep_w + [self.cb_stage, self.c_wipe]:
            w.configure(state="disabled" if setup else "normal")
        if setup:
            self.v_wipe.set(False)
            self._targets()
            sysk = next((key for key, (d, p) in self.tmap.items() if p and p.letter == system_drive()), "")
            if sysk:
                self.v_target.set(sysk)
                self._stage_list()
        self._setup_summary()

    def _setup_summary(self):
        o = self.opts
        if o.get("mode") in engine.SETUP_MODES:
            t = ("Windows Setup tự giữ " + ("ứng dụng, dữ liệu, tài khoản" if o["mode"] == "upgrade" else "dữ liệu, tài khoản") +
                 "; không áp dụng tối ưu và phần mềm cài sau.")
        else:
            n = len(apps.selected(o))
            t = (f"Thiết lập Windows mới: tài khoản {o['user']} · " + ("có mật khẩu" if o["password"] else "không mật khẩu") +
                 f" · máy {o['computer']} · tối ưu: {tweaks.preset_of(o['tweaks'])} ({len(o['tweaks'])} mục)"
                 f" · {n} phần mềm   —  bấm 'Tùy chọn & phần mềm' để thay đổi")
        self.l_setup.configure(text=t)

    def _drv_text(self):
        g = self.opts.get("driver_groups", drivers.IDS)
        return f"Chọn gói... ({len(set(g) | {drivers.LOCKED})}/{len(drivers.IDS)})"

    def _driver_dialog(self):
        d, p = self.tmap.get(self.v_target.get(), (None, None))
        root = p.root if in_winpe() and p and p.has_windows else system_drive() + ":\\"
        counts = drivers.scan(root)
        w = ctk.CTkToplevel(self, fg_color=BG)
        w.title("Nhóm driver mang theo")
        w.transient(self)
        w.resizable(False, False)
        box = card(w)
        box.pack(fill="both", expand=True, padx=16, pady=(16, 8))
        label(box, "Driver của Windows này (đếm theo file .inf)", 13, MUTED).grid(row=0, column=0, columnspan=2,
                                                                                    sticky="w", padx=14, pady=(10, 4))
        cur = set(self.opts.get("driver_groups", drivers.IDS))
        vs, ls = {}, {}
        total = sum(counts.values())
        v_all = ctk.BooleanVar(value=set(drivers.IDS) <= cur | {drivers.LOCKED})

        def sync():
            v_all.set(all(v.get() for v in vs.values()))
            n = sum(counts[g] for g, v in vs.items() if v.get())
            l_all.configure(text=f"{n}/{total}")
            for g, v in vs.items():
                ls[g].configure(text=f"{counts[g] if v.get() else 0}/{counts[g]}")

        def all_():
            for g, v in vs.items():
                v.set(v_all.get() or g == drivers.LOCKED)
            sync()
        check(box, "Tất cả", v_all, command=all_).grid(row=1, column=0, sticky="w", padx=14, pady=4)
        l_all = label(box, "", 13, MUTED)
        l_all.grid(row=1, column=1, sticky="e", padx=14)
        for i, (g, name, _) in enumerate(drivers.GROUPS, 2):
            vs[g] = ctk.BooleanVar(value=g in cur or g == drivers.LOCKED)
            cb = check(box, name + ("  (luôn giữ)" if g == drivers.LOCKED else ""), vs[g], command=sync)
            if g == drivers.LOCKED:
                cb.configure(state="disabled")
            cb.grid(row=i, column=0, sticky="w", padx=(34, 14), pady=3)
            ls[g] = label(box, "", 13, MUTED)
            ls[g].grid(row=i, column=1, sticky="e", padx=14)
        sync()

        def ok():
            self.opts["driver_groups"] = [g for g, v in vs.items() if v.get()]
            self.b_drv.configure(text=self._drv_text())
            self.save()
            w.destroy()
        bar = ctk.CTkFrame(w, fg_color=BG)
        bar.pack(fill="x", padx=16, pady=(0, 16))
        button(bar, "Xong", ok, True, width=100).pack(side="right")
        button(bar, "Hủy", w.destroy, width=80).pack(side="right", padx=8)
        label(bar, "Thiếu driver ổ cứng thì Windows mới không khởi động được, nên nhóm này luôn được giữ.", 11, MUTED,
              wraplength=300).pack(side="left")
        w.after(100, w.grab_set)

    def _browse(self):
        f = filedialog.askopenfilename(parent=self, title="Chọn bộ cài Windows", filetypes=[
            ("Bộ cài Windows", "*.iso *.wim *.esd"), ("Tất cả", "*.*")])
        if f:
            self.v_src.set(os.path.normpath(f))
            self._load(f)

    def _load(self, path):
        self.hint.configure(text="Đang đọc bộ cài...", text_color=MUTED)

        def done(s):
            self.source = s
            if self.page == "install":
                self.hint.configure(text="")
                self._show_images()

        def fail(m):
            self.source = None
            if self.page == "install":
                self.cb_img.configure(values=["Chưa chọn file ISO / WIM / ESD"])
                self.cb_img.set("Chưa chọn file ISO / WIM / ESD")
                self.hint.configure(text="")
            self.error(m)
        self.task(lambda: wim.inspect(path.strip().strip('"')), done, fail)

    def _show_images(self):
        vals = [i.label for i in self.source.images]
        self.cb_img.configure(values=vals)
        pro = next((i.label for i in self.source.images if i.edition == "Professional"), vals[0])
        self.cb_img.set(pro)

    def _targets(self):
        for w in self.tlist.winfo_children():
            w.destroy()
        self.tmap = {}
        run_drive = engine.drive_of(app_dir())
        for d in self.disks:
            rows = []
            if self.v_wipe.get():
                has_sys = not in_winpe() and any(p.letter == system_drive() for p in d.parts)
                if not has_sys and not any(p.letter == run_drive for p in d.parts):
                    rows.append((None, "Xóa cả ổ, tạo lại phân vùng " + ("GPT" if is_uefi() else "MBR"), RED))
            for p in d.parts:
                if p.type == "basic" and p.letter and p.size > 20 * engine.GB:
                    tag = " · Windows đang chạy" if p.letter == system_drive() and not in_winpe() else \
                        " · có Windows" if p.has_windows else ""
                    tag += " · BitLocker" if p.bitlocker else ""
                    use = f"dùng {human(p.size - p.free)} / {human(p.size)}" if p.fs else f"{human(p.size)}, chưa đọc được"
                    rows.append((p, f"{p.letter}:  {p.label or 'Không tên'}   {use}{tag}", INK))
            if not rows:
                continue
            label(self.tlist, f"Disk {d.number} · {d.model} · {human(d.size)} · {d.bus} {d.style}"
                  + (" · Ổ NGOÀI/USB" if d.external else ""), 12, MUTED).pack(anchor="w", padx=8, pady=(6, 2))
            for p, text, color in rows:
                key = f"{d.number}:{p.number if p else 'wipe'}"
                self.tmap[key] = (d, p)
                ctk.CTkRadioButton(self.tlist, text=text, value=key, variable=self.v_target, font=font(),
                                   text_color=color, fg_color=BLUE, hover_color=BLUE_H, border_color="#7D8AA3",
                                   radiobutton_width=20, radiobutton_height=20,
                                   command=self._stage_list).pack(anchor="w", padx=24, pady=4)
        if not self.disks:
            label(self.tlist, "Đang quét ổ đĩa...", color=MUTED).pack(padx=8, pady=8)
        if self.v_target.get() not in self.tmap:
            self.v_target.set(next((k for k, (d, p) in self.tmap.items()
                                    if p and p.letter == system_drive() and not in_winpe()), ""))
        self._stage_list()

    def _stage_list(self):
        d, p = self.tmap.get(self.v_target.get(), (None, None))
        vals = ["Tự tạo"]
        for x in self.disks:
            for q in x.parts:
                if q.letter and q.fs == "NTFS" and q is not p and not (d is x and p is None):
                    vals.append(f"{q.letter}: {q.label} (trống {human(q.free)})")
        self.cb_stage.configure(values=vals)
        best = self._best_stage(p, d if p is None else None)
        self.cb_stage.set(next((v for v in vals if v.startswith(best)), vals[0]))

    def _review(self):
        if not self.source:
            return self.error("Hãy chọn file ISO, WIM hoặc ESD trước.")
        if self.v_target.get() not in self.tmap:
            return self.error("Hãy chọn nơi cài Windows.")
        for k, v in self.keep.items():
            self.opts[k] = v.get()
        d, p = self.tmap[self.v_target.get()]
        st = self.cb_stage.get()
        img = next(i for i in self.source.images if i.label == self.cb_img.get())
        job = engine.Job(self.source, img, d, p, engine.AUTO if st == "Tự tạo" else st[0], dict(self.opts))
        self.hint.configure(text="Đang kiểm tra điều kiện...")
        self.task(lambda: engine.validate(job), lambda r: self._confirm(job, *r))

    # ---- xác nhận -----------------------------------------------------
    def _confirm(self, job, errors, warns):
        if self.page != "install":
            return
        self.page = "confirm"
        self.clear("Xác nhận cài đặt", "Đọc kỹ trước khi bắt đầu")
        self.back.configure(text="←  Quay lại", command=self.install)
        bar = ctk.CTkFrame(self.body, fg_color=BG)
        bar.pack(side="bottom", fill="x", pady=(12, 0))
        c = ctk.CTkScrollableFrame(self.body, fg_color=CARD, border_width=1, border_color=LINE, corner_radius=10)
        c.pack(fill="both", expand=True)
        c.grid_columnconfigure(1, weight=1)
        o, p, d = job.opts, job.part, job.disk
        where = f"Disk {d.number} · {d.model} · {human(d.size)}"
        names = [a["name"] for a in apps.selected(o)]
        mode = engine.MODES[job.mode][0]
        if job.setup_mode:
            rows = [("Bộ cài", f"{Path(job.source.path).name} (Windows Setup tự chọn phiên bản)"),
                    ("Cách cài", mode),
                    ("Sẽ bị xóa", "Ứng dụng đã cài trên " + p.letter + ":" if job.mode == "keepdata" else "Không xóa gì"),
                    ("Cách chạy", "Windows Setup chuẩn bị ngay trong Windows, xong thì khởi động lại để cài")]
        else:
            drv = len(set(o.get("driver_groups", drivers.IDS)) | {drivers.LOCKED})
            keep = [t for k, t in (("drivers", f"driver ({drv}/{len(drivers.IDS)} nhóm)"), ("wifi", "Wi-Fi"),
                                   ("backup_data", "dữ liệu người dùng")) if o[k]]
            rows = [("Bộ cài", f"{job.image.name}  ·  {Path(job.source.path).name}"),
                    ("Cách cài", mode),
                    ("Sẽ bị xóa", f"TOÀN BỘ {where}" if job.wipe else
                     f"Không xóa: Windows cũ trên {p.letter}: chuyển vào {p.letter}:\\Windows.old" if job.mode == "oldkeep" else
                     f"Phân vùng {p.letter}: {p.label} ({human(p.size)}) trên {where}"),
                    ("Vùng đệm", "Tự tạo, tự gộp lại sau khi cài" if job.stage == engine.AUTO else f"{job.stage}: (dữ liệu giữ nguyên)"),
                    ("Giữ lại", ", ".join(keep) or "Không giữ gì"),
                    ("Tài khoản", f"{o['user']} trên máy {o['computer']}"),
                    ("Gói tối ưu", f"{tweaks.preset_of(o['tweaks'])} · {len(o['tweaks'])} mục"),
                    ("Phần mềm", ", ".join(names) or "Không"),
                    ("Cách chạy", "Khởi động lại vào WinPE rồi cài tự động" if job.reboot_mode else "Cài ngay trong cửa sổ này")]
        for i, (a, b) in enumerate(rows):
            hot = a == "Sẽ bị xóa" and not b.startswith("Không")
            label(c, a, 13, MUTED).grid(row=i, column=0, sticky="nw", padx=(12, 24), pady=4)
            label(c, b, 13, RED if hot else INK, "bold" if hot else "normal", wraplength=760).grid(
                row=i, column=1, sticky="w", pady=4)
        r = len(rows)
        t = ctk.CTkFrame(c, fg_color="#F7F9FC", border_width=1, border_color=LINE, corner_radius=8)
        t.grid(row=r, column=0, columnspan=2, sticky="ew", padx=12, pady=(10, 4))
        t.grid_columnconfigure(0, weight=1)
        label(t, "Kiểm tra máy trước khi cài", 12, MUTED, "bold").grid(row=0, column=0, sticky="w", padx=12, pady=(6, 2))
        label(t, "Kết quả", 12, MUTED, "bold").grid(row=0, column=1, sticky="w", padx=12, pady=(6, 2))
        for i, (name, ok, note, need) in enumerate(job.checks, 1):
            label(t, name, 13).grid(row=i, column=0, sticky="w", padx=12, pady=2)
            res_ = "✓ Đạt" if ok else ("✕ Chưa đạt" if need else "! Lưu ý")
            label(t, f"{res_}   ·  {note}", 13, GREEN if ok else RED if need else AMBER).grid(
                row=i, column=1, sticky="w", padx=12, pady=2)
        r += 1
        for msg, color, head in [(e, RED, "Chưa thể cài: ") for e in errors] + [(w, AMBER, "Lưu ý: ") for w in warns]:
            label(c, head + msg, 13, color, wraplength=900).grid(row=r, column=0, columnspan=2, sticky="w",
                                                                 padx=12, pady=(8 if r == len(rows) else 2, 2))
            r += 1
        go = button(bar, "Chuẩn bị cài", lambda: self._start(job), True, width=220, height=42, state="disabled",
                    fg_color="#C9CFDA", hover_color="#8C1D17", text_color_disabled="#5C6880")

        def arm(on):
            go.configure(state="normal" if on else "disabled", fg_color=RED if on else "#C9CFDA")

        go.pack(side="right")
        if errors:
            label(bar, "Sửa các lỗi trên rồi thử lại.", 13, RED).pack(side="left")
            return
        if job.wipe:
            v = ctk.StringVar()
            label(bar, f"Gõ XOA {d.number} để xác nhận xóa Disk {d.number}:").pack(side="left")
            entry(bar, v, 110).pack(side="left", padx=10)
            v.trace_add("write", lambda *_: arm(v.get().strip().upper() == f"XOA {d.number}"))
        else:
            v = ctk.BooleanVar()
            text = {"upgrade": "Tôi đã sao lưu dữ liệu quan trọng (phòng khi Windows Setup gặp sự cố)",
                    "keepdata": f"Tôi hiểu mọi ứng dụng trên {p.letter}: sẽ bị gỡ, chỉ giữ dữ liệu và tài khoản",
                    "oldkeep": f"Tôi hiểu Windows cũ sẽ ngừng chạy, file cũ nằm trong {p.letter}:\\Windows.old"}.get(
                job.mode, f"Tôi hiểu toàn bộ dữ liệu trên {p.letter}: sẽ bị xóa vĩnh viễn")
            check(bar, text, v, command=lambda: arm(v.get())).pack(side="left")

    # ---- tiến trình ---------------------------------------------------
    def _progress(self, title, sub, cancel=True):
        self.page = "progress"
        self.clear(title, sub)
        self.back.configure(state="disabled")
        self.stop.clear()
        c = card(self.body)
        c.pack(fill="both", expand=True)
        self.l_step = label(c, "Đang chuẩn bị...", 16, weight="bold", height=26)
        self.l_step.pack(anchor="w", padx=20, pady=(20, 8))
        self.pbar = ctk.CTkProgressBar(c, height=12, progress_color=BLUE, fg_color="#DDE4F0")
        self.pbar.set(0)
        self.pbar.pack(fill="x", padx=20)
        self.l_pct = label(c, "", 12, MUTED)
        self.l_pct.pack(anchor="w", padx=20, pady=4)
        self.logbox = ctk.CTkTextbox(c, font=ctk.CTkFont("Consolas", 12), fg_color="#F7F9FC", text_color=INK,
                                     border_width=1, border_color=LINE, state="disabled", wrap="word")
        self.logbox.pack(fill="both", expand=True, padx=20, pady=(8, 20))
        self.pbtns = ctk.CTkFrame(self.body, fg_color=BG)
        self.pbtns.pack(fill="x", pady=(12, 0))
        self.b_cancel = button(self.pbtns, "Hủy", self._cancel, width=120, height=42)
        if cancel:
            self.b_cancel.pack(side="right")

    def _cancel(self):
        self.stop.set()
        self.b_cancel.configure(state="disabled", text="Đang hủy...")

    def say(self, t):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", t.rstrip() + "\n")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def set_pct(self, v):
        self.pbar.set(v / 100)
        self.l_pct.configure(text=f"{v:.0f}%")

    def on_engine(self, kind, value):
        if kind == "step":
            self.l_step.configure(text=value)
            self.set_pct(0)
            self.l_pct.configure(text="")
            self.say("• " + value)
        elif kind == "pct":
            self.set_pct(value)
        elif kind == "line":
            self.say("  " + value)
        elif kind == "nocancel":
            self.b_cancel.configure(state="disabled")

    def _start(self, job):
        self._progress("Đang chuẩn bị cài Windows", engine.MODES[job.mode][0] + " · Không tắt máy, không rút USB")
        self.busy = True
        cls = upgrade.Runner if job.setup_mode else engine.Runner
        r = cls(job, lambda k, v: self.post(self.on_engine, k, v), self.stop.is_set)

        def done(_):
            self.busy = False
            self.set_pct(100)
            self.b_cancel.pack_forget()
            if job.reboot_mode:
                self.runner = r
                self.say("\nLưu mọi việc đang mở. " + ("Máy sẽ khởi động lại và Windows Setup tự cài tiếp." if job.setup_mode
                         else "Máy sẽ vào WinPE, cài Windows và tự chạy tới Desktop."))
                button(self.pbtns, "Khởi động lại ngay", self._reboot, True, width=200, height=42,
                       fg_color=RED, hover_color="#8C1D17").pack(side="right")
                button(self.pbtns, "Hủy cài", lambda: self._undo(self.home), width=140, height=42).pack(side="right", padx=10)
                self._countdown(COUNTDOWN)
            else:
                self.l_step.configure(text="Đã cài xong Windows", text_color=GREEN)
                self.say("\nRút USB khi máy khởi động lại để vào Windows mới.")
                self.back.configure(state="normal")
                button(self.pbtns, "Khởi động lại", self._reboot, True, width=200, height=42).pack(side="right")

        def fail(m):
            self.busy = False
            hurt = r.formatting
            self.l_step.configure(text="Cài đặt thất bại" if hurt else "Đã dừng, máy vẫn như cũ", text_color=RED)
            self.say("\n" + m)
            self.say(("\nWindows cũ đã nằm trong Windows.old, hãy chạy lại cài đặt." if job.mode == "oldkeep" else
                      "\nPhân vùng đích đã bị format, hãy chạy lại cài đặt.") if hurt else
                     "\nỔ đã bị xóa theo yêu cầu, hãy chạy lại cài đặt." if job.wipe and hasattr(r, "target") else
                     "\nChưa có dữ liệu nào bị xóa, các thay đổi tạm đã được hoàn nguyên.")
            self.b_cancel.pack_forget()
            self.back.configure(state="normal")
            self.rescan()
        self.task(r.execute, done, fail)

    def _countdown(self, n):
        """Đếm ngược rồi tự khởi động lại; bấm Hủy cài (self.runner bị gỡ) là dừng."""
        if not self.runner or self.page != "progress":
            return
        if n <= 0:
            return self._reboot()
        self.l_step.configure(text=f"Sắp khởi động lại để cài Windows ({n} giây)", text_color=GREEN)
        self.pbar.set(n / COUNTDOWN)
        self.after(1000, lambda: self._countdown(n - 1))

    def _reboot(self):
        if not self.runner and self.page == "progress" and self.busy:
            return
        self.runner = None
        self.task(engine.reboot)

    def _undo(self, then):
        r, self.runner, self.busy = self.runner, None, True

        def done(_):
            self.busy = False
            self.rescan()
            then()
        self.l_step.configure(text="Đang hoàn nguyên...", text_color=INK)
        self.task(r.rollback, done)

    # ---- tùy chọn -----------------------------------------------------
    def options(self, back=None):
        if back is None:
            back = self.install if self.page == "install" else self.home
        if self.page == "install":
            for k, v in self.keep.items():
                self.opts[k] = v.get()
        self.page = "options"
        self.clear("Tùy chọn & phần mềm", "Áp dụng tự động ở lần đầu vào Desktop")
        self.back.configure(command=lambda: self._save_opts(back))
        self._opts_back = back
        bar = ctk.CTkFrame(self.body, fg_color=BG)
        bar.pack(side="bottom", fill="x", pady=(10, 0))
        button(bar, "Lưu tùy chọn", lambda: self._save_opts(back), True, width=180, height=42).pack(side="right")
        o, self.v = self.opts, {}

        def bvar(k):
            self.v[k] = ctk.BooleanVar(value=o[k])
            return self.v[k]
        check(bar, "Tự khởi động lại khi cài xong", bvar("reboot_after")).pack(side="left")
        check(bar, "Giữ thư mục tạm", bvar("keep_stage")).pack(side="left", padx=18)
        check(bar, "Nhớ mật khẩu và token trong tool (không mã hóa)", bvar("remember")).pack(side="left")

        acc = card(self.body)
        acc.pack(side="bottom", fill="x", pady=(10, 0))
        fields = (("computer", "Tên máy", 170), ("user", "Người dùng", 170), ("password", "Mật khẩu Windows", 170),
                  ("telegram_token", "Telegram bot token", 170), ("telegram_chat", "Chat ID", 170),
                  ("remote_password", "Mật khẩu RustDesk", 170))
        for i, (k, t, w) in enumerate(fields):
            self.v[k] = ctk.StringVar(value=o[k])
            r, c = divmod(i, 3)
            label(acc, t, 12, MUTED).grid(row=r, column=c * 2, sticky="e", padx=(16, 8), pady=6)
            entry(acc, self.v[k], w, show="•" if k in ("password", "telegram_token", "remote_password") else "").grid(
                row=r, column=c * 2 + 1, sticky="ew", pady=6, padx=(0, 10))
            acc.grid_columnconfigure(c * 2 + 1, weight=1)
        label(acc, "Cấu hình", 12, MUTED).grid(row=2, column=0, sticky="e", padx=(16, 8), pady=(2, 10))
        names = list_profiles()
        cb = combo(acc, names or ["(chưa có cấu hình nào)"], lambda n: self._load_profile(n, back), width=170)
        cb.set("Chọn để nạp cấu hình...")
        cb.grid(row=2, column=1, sticky="ew", pady=(2, 10), padx=(0, 10))
        pr = ctk.CTkFrame(acc, fg_color=CARD)
        pr.grid(row=2, column=2, columnspan=4, sticky="w", pady=(2, 10))
        button(pr, "Lưu cấu hình...", self._save_profile, width=130, height=34).pack(side="left", padx=(8, 12))
        label(pr, "Lưu vào USB (Apps\\profiles), mang sang máy khác chọn lại là xong", 12, MUTED).pack(side="left")

        tabs = ctk.CTkTabview(self.body, fg_color=BG, segmented_button_fg_color="#E1E7F2",
                              segmented_button_selected_color=BLUE, segmented_button_selected_hover_color=BLUE_H,
                              segmented_button_unselected_color="#E1E7F2", text_color=INK, anchor="w",
                              segmented_button_unselected_hover_color="#CBD5E7")
        tabs._segmented_button.configure(font=font(13, "bold"))
        tabs.pack(fill="both", expand=True)
        t1, t2 = tabs.add("  Tinh chỉnh Windows  "), tabs.add("  Phần mềm tự cài  ")
        paint = lambda name: tabs._segmented_button._buttons_dict[name].configure(text_color="white")
        self.v_tw = {t[0]: ctk.BooleanVar(value=t[0] in o["tweaks"]) for t in tweaks.ALL}
        head = ctk.CTkFrame(t1, fg_color=BG)
        head.pack(fill="x", pady=(0, 8))
        label(head, "Gói tối ưu", 13, weight="bold").pack(side="left", padx=(2, 10))
        plabel = {n: f"{n}  —  {d}" for n, d, _ in tweaks.PRESETS}
        self.cb_preset = combo(head, list(plabel.values()), lambda v: self._apply_preset(v.split("  —  ")[0]), width=460)
        self.cb_preset.pack(side="left")
        label(head, "Chọn một gói rồi tích thêm/bỏ từng mục nếu cần", 12, MUTED).pack(side="left", padx=12)
        self._plabel = plabel

        def show_preset(*_):
            n = tweaks.preset_of(k for k, v in self.v_tw.items() if v.get())
            self.cb_preset.set(plabel.get(n, tweaks.CUSTOM))
        for v in self.v_tw.values():
            v.trace_add("write", show_preset)
        show_preset()
        self._picker(t1, [(g, [(t[0], t[1] + ("  ⚠" if t[3] else "")) for t in ts]) for g, ts in tweaks.GROUPS],
                     self.v_tw, tweaks.DEFAULT,
                     "⚠ Làm giảm bảo mật, chỉ bật khi thật cần: " + "; ".join(t[1] for t in tweaks.ALL if t[3]))
        cat = apps.catalog()
        self.v_app = {a["id"]: ctk.BooleanVar(value=a["id"] in o["apps"]) for a in cat}
        groups = [(g, [(a["id"], a["name"]) for a in cat if a["group"] == i]) for i, g in enumerate(apps.GROUPS)]
        bottom = self._picker(t2, groups, self.v_app, [a["id"] for a in cat if a.get("default")], "", cached={
            a["id"] for a in cat if apps.cached(a)})
        label(bottom, "Phiên bản Office", 12, MUTED).pack(side="left", padx=(0, 8))
        self.cb_office = combo(bottom, list(apps.OFFICE), width=290)
        self.cb_office.set(o["office"] if o["office"] in apps.OFFICE else next(iter(apps.OFFICE)))
        self.cb_office.pack(side="left")
        button(bottom, "Tải sẵn về USB", self._precache, height=34).pack(side="right")
        pre = ctk.CTkFrame(t2, fg_color=BG)
        pre.pack(side="top", fill="x", pady=(0, 8), before=t2.winfo_children()[0])
        label(pre, "Bộ chọn sẵn", 13, weight="bold").pack(side="left", padx=(2, 10))
        for n, ids in apps.PRESETS.items():
            button(pre, n, lambda ids=ids: [v.set(k in ids) for k, v in self.v_app.items()], width=110,
                   height=32).pack(side="left", padx=4)
        label(pre, "hoặc tích từng phần mềm bên dưới", 12, MUTED).pack(side="left", padx=10)

        def recolor():
            cur = tabs.get()
            for n, b in tabs._segmented_button._buttons_dict.items():
                b.configure(text_color="white" if n == cur else INK)
        tabs.configure(command=recolor)
        paint("  Tinh chỉnh Windows  ")

    def _apply_preset(self, name):
        ids = next((t for n, _, t in tweaks.PRESETS if n == name), None)
        if ids is not None:
            for k, v in self.v_tw.items():
                v.set(k in ids)

    def _save_profile(self):
        self._collect_opts()
        d = ctk.CTkInputDialog(title="Lưu cấu hình", text="Tên cấu hình (ví dụ: Máy Game, Văn phòng kế toán):")
        name = (d.get_input() or "").strip()
        if not name:
            return
        keep = {k: v for k, v in self.opts.items() if self.opts.get("remember") or k not in SECRETS}
        try:
            if name in list_profiles() and not messagebox.askyesno(APP, f"Đã có cấu hình '{name}'. Ghi đè?", parent=self):
                return
            save_profile(name, keep)
        except (OSError, ToolError) as e:
            return self.error(f"Không lưu được cấu hình: {e}")
        messagebox.showinfo(APP, f"Đã lưu cấu hình '{name}'. Lần sau chọn lại ở ô Cấu hình.", parent=self)
        self.options(self._opts_back)

    def _load_profile(self, name, back):
        if name not in list_profiles():
            return
        try:
            d = load_profile(name)
        except ToolError as e:
            return self.error(str(e))
        known = set(DEFAULTS) | {"mode", "driver_groups"}
        self.opts.update({k: v for k, v in d.items() if k in known and not (k in SECRETS and not v)})
        self.opts["apps"] = [a for a in self.opts.get("apps", []) if a in {x["id"] for x in apps.catalog()}]
        self.opts["tweaks"] = [t for t in self.opts.get("tweaks", []) if t in {x[0] for x in tweaks.ALL}]
        self.save()
        self.options(back)

    def _picker(self, tab, groups, vars_, default, note, cached=()):
        low = ctk.CTkFrame(tab, fg_color=BG)
        low.pack(side="bottom", fill="x", pady=(8, 0))
        tools = ctk.CTkFrame(low, fg_color=BG)
        tools.pack(side="right")
        sets = lambda f: [v.set(f(k)) for k, v in vars_.items()]
        button(tools, "Mặc định", lambda: sets(lambda k: k in default), width=80, height=34).pack(side="left", padx=4)
        button(tools, "Bỏ chọn hết", lambda: sets(lambda k: False), width=90, height=34).pack(side="left", padx=4)
        if note:
            label(low, note, 12, AMBER, wraplength=700).pack(side="left")
        grid = ctk.CTkFrame(tab, fg_color=BG)
        grid.pack(fill="both", expand=True)
        for i, (g, its) in enumerate(groups):
            outer = card(grid)
            outer.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 10, 0))
            grid.grid_columnconfigure(i, weight=1, uniform="g")
            label(outer, g, 14, BLUE, "bold").pack(anchor="w", padx=16, pady=(10, 2))
            c = ctk.CTkScrollableFrame(outer, fg_color=CARD, corner_radius=0, scrollbar_button_color="#D5DBE7")
            c.pack(fill="both", expand=True, padx=(4, 2), pady=(0, 6))
            for k, t in its:
                check(c, t + ("  (đã tải)" if k in cached else ""), vars_[k]).pack(anchor="w", padx=8, pady=3)
        grid.grid_rowconfigure(0, weight=1)
        return low

    def _collect_opts(self):
        for k, v in self.v.items():
            self.opts[k] = v.get().strip() if isinstance(v, ctk.StringVar) and k != "password" else v.get()
        self.opts["tweaks"] = [k for k, v in self.v_tw.items() if v.get()]
        self.opts["apps"] = [k for k, v in self.v_app.items() if v.get()]
        self.opts["office"] = self.cb_office.get()

    def _save_opts(self, then):
        self._collect_opts()
        try:
            from .unattend import check_names
            check_names(self.opts["computer"], self.opts["user"], self.opts["password"])
        except ToolError as e:
            return self.error(str(e))
        self.save()
        then()

    def _precache(self):
        self._collect_opts()
        self.save()
        want = apps.selected(self.opts)
        if not want:
            return self.error("Hãy chọn ít nhất một phần mềm.")
        self._progress("Tải sẵn phần mềm về USB", "Lần cài sau không cần mạng; bản cũ được cập nhật")
        self.busy = True

        def work():
            bad = []
            for a in want:
                if self.stop.is_set():
                    raise Cancelled()
                self.post(self.on_engine, "step", a["name"])
                try:
                    apps.fetch_app(a, lambda v: self.post(self.set_pct, v), self.stop.is_set, refresh=True,
                                   info=lambda t: self.post(lambda x: self.l_pct.configure(text=x), t))
                except ToolError as e:
                    bad.append(a["name"])
                    self.post(self.say, f"  LỖI: {e}")
            return bad
        self._simple(work, lambda bad: "Xong." if not bad else "Chưa tải được: " + ", ".join(bad))

    def _simple(self, work, text):
        """Chạy tác vụ trên trang tiến trình rồi mở khóa nút quay lại."""
        def end(ok, msg):
            self.busy = False
            self.l_step.configure(text="Hoàn tất" if ok else "Không thành công", text_color=GREEN if ok else RED)
            self.say(msg)
            self.b_cancel.pack_forget()
            self.back.configure(state="normal")
            if ok:
                self.set_pct(100)
        self.task(work, lambda r: end(True, text(r)), lambda m: end(False, m))

    # ---- tải Windows --------------------------------------------------
    def downloads(self):
        self.page = "download"
        self.clear("Tải Windows", "Tải thẳng từ máy chủ Microsoft, tự kiểm tra mã băm, rớt mạng tự nối tiếp")
        a = card(self.body)
        a.pack(fill="x")
        label(a, "Bản chính hãng (Home, Pro, Education, Enterprise)", 14, weight="bold").grid(
            row=0, column=0, columnspan=4, sticky="w", padx=16, pady=(12, 6))
        self.cb_prod = combo(a, list(net.MCT), self._catalog, width=150)
        self.cb_prod.grid(row=1, column=0, padx=(16, 8), pady=(0, 14))
        self.cb_lang = combo(a, ["Đang tải..."], self._esds, width=220)
        self.cb_lang.grid(row=1, column=1, padx=(0, 8), pady=(0, 14))
        self.cb_esd = combo(a, ["Đang tải..."], width=440)
        self.cb_esd.grid(row=1, column=2, padx=(0, 8), pady=(0, 14))
        button(a, "Tải về", self._get_esd, True, width=90).grid(row=1, column=3, padx=(0, 16), pady=(0, 14))
        label(a, "Microsoft không phát hành bộ cài tiếng Việt qua kênh này; chọn English rồi thêm gói tiếng Việt sau khi cài.",
              12, MUTED).grid(row=2, column=0, columnspan=4, sticky="w", padx=16, pady=(0, 12))

        b = card(self.body)
        b.pack(fill="x", pady=12)
        label(b, "Dán link trực tiếp", 14, weight="bold").grid(row=0, column=0, columnspan=3, sticky="w", padx=16, pady=(12, 6))
        self.v_url, self.v_sha = ctk.StringVar(), ctk.StringVar()
        label(b, "Link ISO / WIM / ESD", 12, MUTED).grid(row=1, column=0, padx=(16, 8), sticky="w")
        entry(b, self.v_url).grid(row=1, column=1, sticky="ew", pady=4)
        label(b, "SHA256 (nếu có)", 12, MUTED).grid(row=2, column=0, padx=(16, 8), sticky="w")
        entry(b, self.v_sha).grid(row=2, column=1, sticky="ew", pady=(4, 14))
        button(b, "Tải về", self._get_url, True, width=90).grid(row=1, column=2, padx=16)
        b.grid_columnconfigure(1, weight=1)

        c = card(self.body)
        c.pack(fill="x")
        label(c, "ISO chính thức của Microsoft · Enterprise / LTSC / Server", 14, weight="bold").grid(
            row=0, column=0, columnspan=3, sticky="w", padx=16, pady=(12, 6))
        self.cb_iso = combo(c, list(net.EVAL_ISO), width=330)
        self.cb_iso.grid(row=1, column=0, padx=(16, 8), sticky="w")
        button(c, "Tải ISO", self._get_eval, True, width=90).grid(row=1, column=1, sticky="w")
        row = ctk.CTkFrame(c, fg_color=CARD)
        row.grid(row=1, column=2, sticky="e", padx=12)
        label(row, "ISO Home/Pro (trình duyệt):", 12, MUTED).pack(side="left", padx=(0, 4))
        for t, u in net.LTSC_PAGES.items():
            button(row, t.replace("ISO ", ""), lambda u=u: webbrowser.open(u), width=110).pack(side="left", padx=4)
        c.grid_columnconfigure(2, weight=1)
        label(c, "Bản dùng thử 90 ngày, tiếng Anh, tải trực tiếp từ máy chủ Microsoft. Kích hoạt bằng key bản quyền "
                 "Enterprise/LTSC của bạn.", 12, MUTED).grid(row=2, column=0, columnspan=3, sticky="w", padx=16, pady=(6, 12))
        self._catalog(self.cb_prod.get())

    def _catalog(self, prod):
        self.esds = []

        def done(es):
            if self.page != "download" or self.cb_prod.get() != prod:
                return
            self.esds = es
            langs = list(dict.fromkeys(e.language for e in es))
            self.cb_lang.configure(values=langs)
            self.cb_lang.set(langs[0])
            self._esds(langs[0])

        def fail(m):
            if self.page == "download":
                for cb in (self.cb_lang, self.cb_esd):
                    cb.configure(values=["Không tải được danh sách"])
                    cb.set("Không tải được danh sách")
                self.error(m)
        self.task(lambda: net.microsoft_catalog(prod), done, fail)

    def _esds(self, lang):
        vals = [e.label for e in self.esds if e.language == lang]
        if vals:
            self.cb_esd.configure(values=vals)
            self.cb_esd.set(vals[0])

    def _folder(self, size):
        d = filedialog.askdirectory(parent=self, title="Chọn nơi lưu")
        if not d:
            return None
        import shutil
        free = shutil.disk_usage(d).free
        if size and free < size:
            self.error(f"Chỗ lưu chỉ còn {human(free)}, cần {human(size)}.")
            return None
        _, p = disks.by_letter(self.disks, Path(d).drive[:1])
        if p and p.fs == "FAT32" and size >= 4 << 30:
            self.error("Ổ này định dạng FAT32, không chứa được file lớn hơn 4 GB.")
            return None
        return Path(d)

    def _get_esd(self):
        e = next((x for x in self.esds if x.label == self.cb_esd.get() and x.language == self.cb_lang.get()), None)
        if not e:
            return self.error("Danh sách chưa sẵn sàng, hãy chờ hoặc kiểm tra mạng.")
        d = self._folder(e.size)
        if d:
            name = f"{e.product.replace(' ', '')}_{e.name.split('.')[0]}_{e.lang}_{'Business' if 'BUSINESS' in e.name else 'Consumer'}.esd"
            self._download(e.url, d / name, e.size, sha1=e.sha1)

    def _get_url(self):
        url, sha = self.v_url.get().strip(), self.v_sha.get().strip()
        if not url.lower().startswith(("http://", "https://")):
            return self.error("Link phải bắt đầu bằng http:// hoặc https://")
        if sha and (len(sha) != 64 or not all(c in "0123456789abcdefABCDEF" for c in sha)):
            return self.error("SHA256 phải gồm đúng 64 ký tự hex.")

        def done(r):
            d = self._folder(r[1])
            if d:
                self._download(url, d / r[0], r[1], sha256=sha or None)
        self.task(lambda: net.remote_name(url), done)

    def _get_eval(self):
        name = self.cb_iso.get()

        def done(r):
            url, fname, size = r
            d = self._folder(size)
            if d:
                self._download(url, d / fname, size)
        self.task(lambda: net.eval_iso(name), done)

    def _download(self, url, dst, size, **hashes):
        self._progress("Đang tải bộ cài", str(dst))
        self.busy = True
        self.l_step.configure(text=dst.name)
        info = lambda t: self.post(lambda x: self.l_pct.configure(text=x), t)

        def work():
            net.download(url, dst, lambda v: self.post(self.pbar.set, v / 100), info, self.stop.is_set,
                         size=size, **hashes)
            if dst.suffix.lower() in (".iso", ".wim", ".esd"):
                return wim.inspect(str(dst))

        def text(src):
            if src:
                self.source = src
                button(self.pbtns, "Cài bằng file này  →", self.install, True, width=200, height=42).pack(side="right")
            return f"Đã lưu: {dst}"
        self._simple(work, text)

    # ---- cứu hộ -------------------------------------------------------
    def rescue_page(self):
        self.page = "rescue"
        self.clear("Công cụ cứu hộ", "Dùng được cả trong Windows lẫn khi khởi động bằng USB WinPE")
        top = card(self.body)
        top.pack(fill="x", pady=(0, 12))
        label(top, "Windows cần xử lý").pack(side="left", padx=(16, 10), pady=12)
        self.cb_win = combo(top, ["Đang quét..."], width=420)
        self.cb_win.pack(side="left")
        self.wins = {}

        def done(ps):
            if self.page != "rescue":
                return
            self.wins = {f"{p.letter}: {p.label or 'Không tên'} ({human(p.size)})"
                         + (" · đang chạy" if p.letter == system_drive() and not in_winpe() else ""): p for p in ps}
            vals = list(self.wins) or ["Không tìm thấy Windows nào"]
            self.cb_win.configure(values=vals)
            self.cb_win.set(vals[0])
        self.task(rescue.windows_parts, done)
        grid = ctk.CTkFrame(self.body, fg_color=BG)
        grid.pack(fill="both", expand=True)
        pct = lambda v: self.post(self.set_pct, v)
        say = lambda t: self.post(self.say, t)
        tools = (
            ("Nạp lại boot", "Sửa lỗi không vào được Windows: tạo lại file khởi động và BCD, có sao lưu BCD cũ.",
             lambda p, f: rescue.fix_boot(p, say), False),
            ("Sao lưu dữ liệu cá nhân", "Chép Desktop, Documents, Downloads, ảnh, nhạc, video của mọi tài khoản ra ổ khác.",
             lambda p, f: rescue.backup_data(p, f, say), True),
            ("Sao lưu driver", "Xuất toàn bộ driver của hãng để dùng lại sau khi cài.",
             lambda p, f: rescue.backup_drivers(p, f, say, pct), True),
            ("Sửa file hệ thống", "Chạy DISM và SFC để sửa file Windows bị hỏng.",
             lambda p, f: rescue.repair_system(p, say, pct), False),
            ("Kiểm tra lỗi ổ đĩa", "Chạy chkdsk; Windows không chạy thì sửa luôn lỗi tìm thấy.",
             lambda p, f: rescue.check_disk(p, say, pct), False),
        )
        for i, (t, s, fn, folder) in enumerate(tools + (("Xem key Windows trong BIOS", "Key bản quyền hãng nạp sẵn theo máy.", None, False),)):
            c = card(grid)
            c.grid(row=i // 3, column=i % 3, sticky="nsew", padx=(0 if i % 3 == 0 else 12, 0), pady=(0 if i < 3 else 12, 0))
            grid.grid_columnconfigure(i % 3, weight=1, uniform="r")
            grid.grid_rowconfigure(i // 3, weight=1)
            label(c, t, 15, weight="bold").pack(anchor="w", padx=16, pady=(16, 4))
            label(c, s, 13, MUTED, wraplength=270).pack(anchor="w", padx=16)
            cmd = self._oem if fn is None else (lambda t=t, fn=fn, fo=folder: self._tool(t, fn, fo))
            button(c, "Xem" if fn is None else "Chạy", cmd, width=90).pack(side="bottom", anchor="w", padx=16, pady=16)

    def _oem(self):
        k = rescue.oem_key()
        if not k:
            return messagebox.showinfo(APP, "BIOS máy này không có key Windows nạp sẵn.", parent=self)
        self.clipboard_clear()
        self.clipboard_append(k)
        messagebox.showinfo(APP, f"Key OEM (đã chép vào clipboard):\n\n{k}", parent=self)

    def _tool(self, title, fn, folder):
        p = self.wins.get(self.cb_win.get())
        if not p:
            return self.error("Chưa chọn được bản Windows nào.")
        f = None
        if folder:
            f = filedialog.askdirectory(parent=self, title="Chọn nơi lưu")
            if not f:
                return
        elif not messagebox.askyesno(APP, f"{title} cho Windows trên {p.letter}:?", parent=self):
            return
        self._progress(title, f"Windows trên {p.letter}:", cancel=False)
        self.busy = True
        self.l_step.configure(text="Đang chạy...")
        self._simple(lambda: fn(p, f), lambda _: "")


def main():
    App().mainloop()
