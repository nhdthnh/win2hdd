"""Đọc danh sách phiên bản trong WIM/ESD/ISO mà không cần DISM hay quyền admin."""
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .iso import Iso
from .util import ToolError

ARCH = {"0": "x86", "5": "arm", "9": "amd64", "12": "arm64"}


@dataclass
class Image:
    index: int
    name: str
    edition: str
    arch: str
    build: str
    lang: str
    size: int
    kind: str   # Client, Server, WindowsPE...

    @property
    def label(self):
        bits = [b for b in (self.arch.replace("amd64", "x64"), self.build, self.lang) if b]
        return f"{self.index}. {self.name}  ({' · '.join(bits)})"


def parse(f) -> list:
    f.seek(0)
    h = f.read(208)
    if len(h) < 208 or h[:8] != b"MSWIM\0\0\0":
        raise ToolError("File không phải định dạng WIM/ESD hợp lệ.")
    if struct.unpack_from("<H", h, 42)[0] != 1:
        raise ToolError("WIM chia nhỏ (.swm) chưa được hỗ trợ. Hãy dùng ISO gốc.")
    size = int.from_bytes(h[72:79], "little")
    off = struct.unpack_from("<Q", h, 80)[0]
    if h[79] & 4 or size > 64 << 20:
        raise ToolError("WIM có phần mô tả bất thường, không đọc được.")
    f.seek(off)
    raw = f.read(size)
    if len(raw) != size:
        raise ToolError("File ảnh bị thiếu dữ liệu ở cuối (tải/chép chưa xong?).")
    try:
        root = ET.fromstring(raw.decode("utf-16").replace("\0", ""))
    except (ET.ParseError, UnicodeDecodeError):
        raise ToolError("Không đọc được mô tả phiên bản trong file ảnh.")
    out = []
    for im in root.iter("IMAGE"):
        def g(p):
            return (im.findtext(p) or "").strip()
        build = ".".join(x for x in (g("WINDOWS/VERSION/BUILD"), g("WINDOWS/VERSION/SPBUILD")) if x)
        out.append(Image(int(im.get("INDEX", "0")),
                         g("DISPLAYNAME") or g("NAME") or f"Image {im.get('INDEX')}",
                         g("WINDOWS/EDITIONID"), ARCH.get(g("WINDOWS/ARCH"), ""), build,
                         g("WINDOWS/LANGUAGES/DEFAULT") or g("WINDOWS/LANGUAGES/LANGUAGE"),
                         int(g("TOTALBYTES") or 0), g("WINDOWS/INSTALLATIONTYPE")))
    return out


def _is_os(i: Image) -> bool:
    return i.edition.lower() not in ("", "windowspe") and i.kind.lower() != "windowspe"


@dataclass
class Source:
    path: str
    kind: str            # iso | wim
    inner: str           # đường dẫn trong ISO
    images: list         # các bản Windows cài được
    all_images: list
    size: int            # dung lượng install.wim/esd

    @property
    def ext(self):
        return Path(self.inner or self.path).suffix.lower()


def inspect(path: str) -> Source:
    p = Path(path)
    if not p.is_file():
        raise ToolError(f"Không thấy file: {path}")
    if p.suffix.lower() == ".iso":
        with Iso(p) as iso:
            for n in ("sources/install.wim", "sources/install.esd",
                      "x64/sources/install.wim", "x64/sources/install.esd"):
                if n in iso.files:
                    imgs, size, inner = parse(iso.open(n)), iso.size(n), n
                    break
            else:
                if any(x.endswith("install.swm") for x in iso.files):
                    raise ToolError("ISO dùng install.swm chia nhỏ, chưa được hỗ trợ.")
                raise ToolError("ISO này không có sources\\install.wim hoặc install.esd — "
                                "không phải bộ cài Windows.")
        src = Source(str(p), "iso", inner, [], imgs, size)
    else:
        with open(p, "rb") as f:
            imgs = parse(f)
        src = Source(str(p), "wim", "", [], imgs, p.stat().st_size)
    src.images = [i for i in src.all_images if _is_os(i)]
    if not src.images:
        raise ToolError("File ảnh không chứa bản Windows nào cài được.")
    return src


def boot_index(f) -> int:
    """Chỉ số image được đánh dấu khởi động trong boot.wim (0 nếu không có)."""
    f.seek(120)
    return struct.unpack("<I", f.read(4))[0]
