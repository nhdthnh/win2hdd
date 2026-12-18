"""Tải file có nối tiếp (resume), kiểm tra mã băm; tra catalog ESD chính hãng của Microsoft."""
import hashlib
import json
import os
import re
import ssl
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .util import Cancelled, ToolError, human, log, run

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) WinRescue/1.0"
MCT = {"Windows 11": "https://go.microsoft.com/fwlink/?LinkId=2156292",
       "Windows 10": "https://go.microsoft.com/fwlink/?LinkId=841361"}
# Link ISO trực tiếp của Microsoft Evaluation Center (bản tiếng Anh, x64, dùng thử 90 ngày).
# Trang tải ISO Windows 11/10 thường chặn tải tự động nên chỉ mở bằng trình duyệt.
EVAL_ISO = {
    "Windows 11 Enterprise 24H2": 2289031,
    "Windows 11 Enterprise LTSC 2024": 2289029,
    "Windows 11 IoT Enterprise LTSC 2024": 2270353,
    "Windows 10 Enterprise 22H2": 2208844,
    "Windows 10 Enterprise LTSC 2021": 2195404,
    "Windows Server 2022": 2195280,
}
LTSC_PAGES = {
    "ISO Windows 11": "https://www.microsoft.com/software-download/windows11",
    "ISO Windows 10": "https://www.microsoft.com/software-download/windows10ISO",
}


def _ctx():
    c = ssl.create_default_context()
    try:   # Windows mới cài/WinPE thường thiếu chứng chỉ gốc
        import certifi
        c.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return c


def opener(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=_ctx())
    except urllib.error.HTTPError:
        raise
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ToolError(f"Không kết nối được {urllib.parse.urlsplit(url).netloc or url}: "
                        f"{getattr(e, 'reason', e)}")


def get(url) -> bytes:
    try:
        with opener(url) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise ToolError(f"Máy chủ {urllib.parse.urlsplit(url).netloc} trả lỗi {e.code}.")


def get_json(url):
    return json.loads(get(url).decode("utf-8"))


def file_hash(path, algo, on_pct=None, cancel=None):
    h, total, done = hashlib.new(algo), os.path.getsize(path), 0
    with open(path, "rb") as f:
        while b := f.read(4 << 20):
            if cancel and cancel():
                raise Cancelled()
            h.update(b)
            done += len(b)
            if on_pct:
                on_pct(done * 100 / max(total, 1))
    return h.hexdigest().lower()


def eval_iso(name):
    """(link thật, tên file, dung lượng) của ISO dùng thử; chỉ chấp nhận file .iso trên máy chủ Microsoft."""
    url = f"https://go.microsoft.com/fwlink/?linkid={EVAL_ISO[name]}&clcid=0x409&culture=en-us&country=us"
    try:
        with opener(url, {"Range": "bytes=0-0"}) as r:
            final = r.geturl()
            rng = r.headers.get("Content-Range", "").rsplit("/", 1)[-1]
            size = int(rng) if rng.isdigit() else int(r.headers.get("Content-Length") or 0)
    except urllib.error.HTTPError as e:
        raise ToolError(f"Microsoft trả lỗi {e.code} cho {name}.")
    u = urllib.parse.urlsplit(final)
    fname = urllib.parse.unquote(u.path.rsplit("/", 1)[-1])
    if not (u.hostname or "").endswith(".microsoft.com") or not fname.lower().endswith(".iso") or size < 1 << 30:
        raise ToolError(f"Microsoft đã đổi link tải {name}. Hãy cập nhật tool lên bản mới hơn.")
    return final, fname, size


def remote_name(url):
    """Tên file và dung lượng thật sau chuyển hướng."""
    try:
        with opener(url, {"Range": "bytes=0-0"}) as r:
            cd = r.headers.get("Content-Disposition", "")
            m = re.search(r"filename\*=UTF-8''([^;]+)|filename=\"?([^\";]+)", cd)
            name = urllib.parse.unquote((m[1] or m[2]) if m else
                                        urllib.parse.urlsplit(r.geturl()).path.rsplit("/", 1)[-1])
            rng = r.headers.get("Content-Range", "")
            size = int(rng.rsplit("/", 1)[-1]) if rng.rsplit("/", 1)[-1].isdigit() else \
                int(r.headers.get("Content-Length") or 0)
            if "text/html" in r.headers.get("Content-Type", ""):
                raise ToolError("Link này mở ra trang web chứ không phải file tải trực tiếp.")
    except urllib.error.HTTPError as e:
        raise ToolError(f"Link trả lỗi {e.code} (hết hạn hoặc sai).")
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "download.bin", size


def download(url, dst, on_pct=None, on_info=None, cancel=None, sha1=None, sha256=None, size=0):
    """Tải vào dst.part rồi đổi tên. Tự nối tiếp khi rớt mạng (tối đa 6 lần liên tiếp không tiến triển)."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part, fails, total = dst.with_name(dst.name + ".part"), 0, size
    while True:
        have = part.stat().st_size if part.exists() else 0
        if total and have >= total:
            break
        start = have
        try:
            with opener(url, {"Range": f"bytes={have}-"} if have else None) as r:
                if have and r.status != 206:
                    have = 0                       # máy chủ không hỗ trợ nối tiếp
                n = int(r.headers.get("Content-Length") or 0)
                total = have + n if n else total
                t0, got0 = time.time(), have
                with open(part, "ab" if have else "wb") as f:
                    while b := r.read(1 << 20):
                        if cancel and cancel():
                            raise Cancelled()
                        f.write(b)
                        have += len(b)
                        dt = time.time() - t0
                        if on_pct and total:
                            on_pct(have * 100 / total)
                        if on_info and dt > 0.5:
                            on_info(f"{human(have)} / {human(total)} · {human((have - got0) / dt)}/s")
            if not total or have >= total:
                break
            raise OSError("kết nối bị ngắt giữa chừng")
        except urllib.error.HTTPError as e:
            if e.code == 416 and start:
                part.unlink()
                continue
            raise ToolError(f"Máy chủ trả lỗi {e.code}: {url}")
        except (OSError, ToolError) as e:
            now = part.stat().st_size if part.exists() else 0
            fails = 0 if now > start else fails + 1
            log(f"Tải gián đoạn ({e}), thử lại")
            if fails >= 6:
                raise ToolError(f"Mất kết nối khi tải. File dở được giữ lại, bấm tải lại để nối tiếp.\n{e}")
            for _ in range(20):
                if cancel and cancel():
                    raise Cancelled()
                time.sleep(0.2)
    for algo, want in (("sha1", sha1), ("sha256", sha256)):
        if want:
            if on_info:
                on_info("Đang kiểm tra mã băm...")
            if file_hash(part, algo, on_pct, cancel) != want.lower():
                part.unlink()
                raise ToolError("File tải về sai mã băm nên đã bị xóa. Hãy tải lại.")
    os.replace(part, dst)
    return dst


# ---- Catalog Media Creation Tool ---------------------------------------
@dataclass
class Esd:
    product: str
    name: str
    lang: str
    language: str
    family: str     # Consumer (Home/Pro/Education) hoặc Business (Pro/Enterprise/Education)
    size: int
    sha1: str
    url: str

    @property
    def label(self):
        build = ".".join(self.name.split(".")[:2])
        return f"{self.product} · {build} · {self.family} · {human(self.size)}"


def microsoft_catalog(product) -> list:
    with tempfile.TemporaryDirectory(prefix="wr_mct_") as td:
        cab = Path(td) / "products.cab"
        cab.write_bytes(get(MCT[product]))
        out = Path(td) / "x"
        out.mkdir()
        run(["expand", cab, "-F:*", out])
        xml = next((f for f in out.iterdir() if f.is_file()), None)
        if not xml:
            raise ToolError("Catalog của Microsoft rỗng hoặc đã đổi định dạng.")
        root = ET.fromstring(xml.read_bytes())
    seen = {}
    for f in root.iter("File"):
        g = lambda k: (f.findtext(k) or "").strip()
        name, url = g("FileName"), g("FilePath")
        if g("Architecture").lower() != "x64" or name in seen or "CHINA" in name:
            continue
        host = urllib.parse.urlsplit(url).hostname or ""
        if not host.endswith(".microsoft.com") or len(g("Sha1")) != 40:
            continue
        fam = "Doanh nghiệp (Pro/Enterprise/Education)" if "BUSINESS" in name else "Home/Pro/Education"
        seen[name] = Esd(product, name, g("LanguageCode"), g("Language"), fam, int(g("Size") or 0),
                         g("Sha1"), url)
    if not seen:
        raise ToolError("Không tìm thấy bản x64 nào trong catalog của Microsoft.")
    return sorted(seen.values(), key=lambda e: (e.lang != "en-us", e.language, "BUSINESS" in e.name))
