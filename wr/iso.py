"""Đọc file trong ISO mà không cần mount (chạy được cả trong WinPE).

Hỗ trợ UDF (mọi ISO Windows của Microsoft) và ISO9660/Joliet (ISO tự đóng gói).
"""
import io
import struct

from .util import SafeReader, ToolError

S = 2048


class Part(io.RawIOBase):
    """Luồng chỉ đọc, ghép từ nhiều đoạn (offset, length) của file gốc."""

    def __init__(self, f, extents, size):
        self.f, self.ext, self.size, self.pos = f, extents, size, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off + (0 if whence == 0 else self.pos if whence == 1 else self.size)
        return self.pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        n = max(0, min(n, self.size - self.pos))
        out, base = [], 0
        for off, length in self.ext:
            if n <= 0:
                break
            if self.pos < base + length:
                inner = self.pos - base
                take = min(n, length - inner)
                if off is None:
                    data = b"\0" * take
                else:
                    self.f.seek(off + inner)
                    data = self.f.read(take)
                    if len(data) != take:
                        raise ToolError("File ISO bị thiếu dữ liệu (tải chưa xong hoặc hỏng).")
                out.append(data)
                self.pos += take
                n -= take
            base += length
        return b"".join(out)


class Iso:
    """files: {'sources/install.wim': (extents, size)}; khóa viết thường."""

    def __init__(self, path):
        self.f = SafeReader(path)
        self.files = {}
        try:
            if not self._udf():
                self._iso9660()
        except (struct.error, IndexError):
            self.f.close()
            raise ToolError("Không đọc được cấu trúc file ISO (file hỏng?).")
        if not self.files:
            self.f.close()
            raise ToolError("File không phải ISO hợp lệ hoặc ISO rỗng.")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.f.close()

    def open(self, name) -> Part:
        ext, size = self.files[name.lower()]
        return Part(self.f, ext, size)

    def size(self, name):
        return self.files[name.lower()][1]

    def _sec(self, n, count=1):
        self.f.seek(n * S)
        return self.f.read(count * S)

    # ---- UDF -----------------------------------------------------------
    def _udf(self):
        a = self._sec(256)
        if len(a) < S or struct.unpack_from("<H", a)[0] != 2:
            return False
        length, loc = struct.unpack_from("<II", a, 16)
        self.pstart = fsd = None
        for i in range(length // S):
            d = self._sec(loc + i)
            tag = struct.unpack_from("<H", d)[0]
            if tag == 5 and self.pstart is None:
                self.pstart = struct.unpack_from("<I", d, 188)[0]
            elif tag == 6:
                fsd = struct.unpack_from("<I", d, 252)[0]
                if d[440] != 1:   # loại partition map: chỉ hỗ trợ kiểu 1
                    return False
            elif tag == 8:
                break
        if self.pstart is None or fsd is None:
            return False
        d = self._sec(self.pstart + fsd)
        if struct.unpack_from("<H", d)[0] != 256:
            return False
        root = struct.unpack_from("<I", d, 404)[0]
        self._udf_dir(root, "", 0)
        return bool(self.files)

    def _udf_entry(self, lbn):
        d = self._sec(self.pstart + lbn)
        tag = struct.unpack_from("<H", d)[0]
        if tag == 261:
            lea, lad = struct.unpack_from("<II", d, 168)
            base = 176
        elif tag == 266:
            lea, lad = struct.unpack_from("<II", d, 208)
            base = 216
        else:
            raise ToolError("Cấu trúc UDF không hợp lệ.")
        kind = struct.unpack_from("<H", d, 34)[0] & 7
        size = struct.unpack_from("<Q", d, 56)[0]
        start = base + lea
        if kind == 3:
            return [((self.pstart + lbn) * S + start, size)], size
        step = 8 if kind == 0 else 16
        ext, ads, left = [], d[start:start + lad], size
        while ads and left > 0:
            nxt = None
            for i in range(0, len(ads) - step + 1, step):
                raw, pos = struct.unpack_from("<II", ads, i)
                typ, n = raw >> 30, raw & 0x3FFFFFFF
                if n == 0:
                    break
                if typ == 3:
                    nxt = pos
                    break
                n = min(n, left)
                ext.append(((self.pstart + pos) * S if typ == 0 else None, n))
                left -= n
                if left <= 0:
                    break
            if nxt is None:
                break
            c = self._sec(self.pstart + nxt)
            ads = c[24:24 + struct.unpack_from("<I", c, 20)[0]]
        return ext, size

    def _udf_dir(self, lbn, prefix, depth):
        if depth > 12:
            return
        ext, size = self._udf_entry(lbn)
        data = Part(self.f, ext, size).read()
        i = 0
        while i + 38 <= len(data):
            if struct.unpack_from("<H", data, i)[0] != 257:
                break
            flags, ln = data[i + 18], data[i + 19]
            child = struct.unpack_from("<I", data, i + 24)[0]
            liu = struct.unpack_from("<H", data, i + 36)[0]
            raw = data[i + 38 + liu:i + 38 + liu + ln]
            i += (38 + liu + ln + 3) & ~3
            if flags & 0x0C or not raw:   # đã xóa hoặc là ".."
                continue
            name = raw[1:].decode("utf-16-be" if raw[0] == 16 else "latin-1", "replace")
            path = (prefix + name).lower()
            if flags & 2:
                self._udf_dir(child, path + "/", depth + 1)
            else:
                self.files[path] = self._udf_entry(child)

    # ---- ISO9660 / Joliet ---------------------------------------------
    def _iso9660(self):
        best, joliet = None, False
        for n in range(16, 64):
            d = self._sec(n)
            if d[1:6] != b"CD001" or d[0] == 255:
                break
            if d[0] == 1 and best is None:
                best = d[156:190]
            elif d[0] == 2 and d[88:91] in (b"%/@", b"%/C", b"%/E"):
                best, joliet = d[156:190], True
        if best is None:
            return
        self._iso_dir(struct.unpack_from("<I", best, 2)[0],
                      struct.unpack_from("<I", best, 10)[0], "", joliet, 0)

    def _iso_dir(self, lba, size, prefix, joliet, depth):
        if depth > 12:
            return
        self.f.seek(lba * S)
        data, i, multi = self.f.read(size), 0, {}
        while i < len(data):
            n = data[i]
            if n == 0:
                i = (i // S + 1) * S
                continue
            r = data[i:i + n]
            i += n
            at, sz = struct.unpack_from("<I", r, 2)[0], struct.unpack_from("<I", r, 10)[0]
            raw = r[33:33 + r[32]]
            if raw in (b"\0", b"\1"):
                continue
            name = raw.decode("utf-16-be" if joliet else "latin-1", "replace").split(";")[0].rstrip(".")
            path = (prefix + name).lower()
            if r[25] & 2:
                self._iso_dir(at, sz, path + "/", joliet, depth + 1)
            else:
                ext, total = multi.pop(path, ([], 0))
                ext, total = ext + [(at * S, sz)], total + sz
                if r[25] & 0x80:      # file nhiều đoạn (>4GB)
                    multi[path] = (ext, total)
                else:
                    self.files[path] = (ext, total)
