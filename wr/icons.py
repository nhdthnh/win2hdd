"""Biểu tượng vẽ bằng Pillow (không phụ thuộc font emoji, vốn không có trong WinPE)."""
import math

from PIL import Image, ImageDraw

K = 4


def _new(s):
    im = Image.new("RGBA", (s * K, s * K), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im), s * K


def _done(im, s):
    return im.resize((s, s), Image.LANCZOS)


def _window(d, x, y, w, color):
    g = w * 0.08
    c = (w - g) / 2
    for i in (0, 1):
        for j in (0, 1):
            d.rectangle([x + i * (c + g), y + j * (c + g), x + i * (c + g) + c, y + j * (c + g) + c], fill=color)


def logo(s):
    im, d, n = _new(s)
    d.rounded_rectangle([0, 0, n - 1, n - 1], n * .2, fill="#1F6FC4")
    _window(d, n * .24, n * .24, n * .52, "white")
    return _done(im, s)


def install(s):
    im, d, n = _new(s)
    d.rounded_rectangle([n * .36, n * .22, n * .94, n * .94], n * .05, fill="#1F6FC4")
    _window(d, n * .52, n * .45, n * .28, "white")
    r, cx, cy = n * .27, n * .31, n * .33
    d.ellipse([cx - r - n * .03, cy - r - n * .03, cx + r + n * .03, cy + r + n * .03], fill="white")
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#38A3EA")
    d.ellipse([cx - r * .3, cy - r * .3, cx + r * .3, cy + r * .3], fill="white")
    return _done(im, s)


def _tile(s, bg):
    im, d, n = _new(s)
    d.rounded_rectangle([0, 0, n - 1, n - 1], n * .18, fill=bg)
    return im, d, n


def download(s):
    im, d, n = _tile(s, "#DCEFFC")
    c = "#1B7FC0"
    d.rectangle([n * .46, n * .26, n * .54, n * .54], fill=c)
    d.polygon([(n * .34, n * .48), (n * .66, n * .48), (n * .5, n * .65)], fill=c)
    d.rectangle([n * .3, n * .7, n * .7, n * .76], fill=c)
    return _done(im, s)


def gear(s):
    im, d, n = _tile(s, "#FBEFC6")
    c, m = "#B9770E", n / 2
    for i in range(8):
        a = math.pi * i / 4
        x, y, r = m + math.cos(a) * n * .22, m + math.sin(a) * n * .22, n * .065
        d.ellipse([x - r, y - r, x + r, y + r], fill=c)
    d.ellipse([m - n * .21, m - n * .21, m + n * .21, m + n * .21], fill=c)
    d.ellipse([m - n * .09, m - n * .09, m + n * .09, m + n * .09], fill="#FBEFC6")
    return _done(im, s)


def rescue(s):
    im, d, n = _tile(s, "#DDF3E4")
    c = "#1E8A4C"
    d.rounded_rectangle([n * .43, n * .26, n * .57, n * .74], n * .03, fill=c)
    d.rounded_rectangle([n * .26, n * .43, n * .74, n * .57], n * .03, fill=c)
    return _done(im, s)


if __name__ == "__main__":      # python -m wr.icons -> tạo app.ico cho PyInstaller
    logo(256).save("app.ico", sizes=[(x, x) for x in (16, 24, 32, 48, 64, 128, 256)])
