"""Kho phần mềm: tra bản mới nhất, tải về USB kèm kiểm tra SHA256, đưa vào bộ cài.

Nguồn: manifest công khai của winget (link hãng + SHA256), GitHub Releases, hoặc link trực tiếp.
Người dùng có thể thêm phần mềm riêng: đặt file vào Apps\\custom và khai báo trong apps.json cạnh exe.
"""
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path
from urllib.parse import quote, urlsplit

import yaml

from .net import download, get, get_json
from .util import Cancelled, ToolError, app_dir, load_json, log, res, run

GROUPS = ("Remote & trình duyệt", "Bộ gõ, giải nén & văn phòng", "Tiện ích & thư viện nền")
OFFICE = {
    "Microsoft 365 Apps (tài khoản cơ quan)": ("O365ProPlusRetail", "Current"),
    "Microsoft 365 Family/Personal": ("O365HomePremRetail", "Current"),
    "Office Home & Business 2024": ("HomeBusiness2024Retail", "Current"),
    "Office Home 2024": ("Home2024Retail", "Current"),
    "Office LTSC Pro Plus 2024 (Volume)": ("ProPlus2024Volume", "PerpetualVL2024"),
    "Office LTSC Pro Plus 2021 (Volume)": ("ProPlus2021Volume", "PerpetualVL2021"),
}
# Bộ chọn sẵn ở tab phần mềm (id không có trong catalog thì bỏ qua)
PRESETS = {
    "Tối thiểu": ["chrome", "7zip", "evkey", "vcredist"],
    "Thiết yếu": ["chrome", "zalo", "ultraviewer", "7zip", "evkey", "foxit", "onlyoffice", "vcredist", "vlc"],
}
SILENT = {"nullsoft": "/S", "inno": "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-",
          "burn": "/quiet /norestart", "msi": "/qn /norestart", "wix": "/qn /norestart"}
RAW = "https://raw.githubusercontent.com/microsoft/winget-pkgs/master/manifests/"
API = "https://api.github.com/repos/microsoft/winget-pkgs/contents/manifests/"


def store() -> Path:
    return app_dir() / "Apps"


def catalog() -> list:
    base = json.loads(res("apps.json").read_text(encoding="utf-8"))
    ids = {a["id"] for a in base}
    for a in load_json(app_dir() / "apps.json", []):
        if isinstance(a, dict) and re.fullmatch(r"[\w-]+", str(a.get("id", ""))) and a["id"] not in ids \
                and a.get("items"):
            base.append({"group": 2, "name": a["id"], **a})
    return base


def selected(opts) -> list:
    want = set(opts.get("apps", ()))
    return [a for a in catalog() if a["id"] in want]


def _ver(v):
    return [int(x) for x in re.findall(r"\d+", v)]


def resolve(item) -> dict:
    """Trả về {url, sha256, version, kind, args, exe, signer} cho bản mới nhất.

    signer: link cố định bị hãng ghi đè liên tục nên mã băm hay lỗi thời; khi đó bỏ mã băm và
    post.ps1 bắt buộc chữ ký số phải hợp lệ và đúng tên hãng trước khi chạy.
    """
    r = _resolve(item)
    r["signer"] = item.get("signer", "")
    if r["signer"]:
        r["sha256"] = ""
    return r


def _resolve(item) -> dict:
    if "url" in item:
        return {"url": item["url"], "sha256": item.get("sha256", ""), "version": "",
                "kind": item.get("kind", "exe"), "args": item.get("args", ""), "exe": ""}
    if "github" in item:
        rel = get_json(f"https://api.github.com/repos/{item['github']}/releases/latest")
        for a in rel["assets"]:
            if re.search(item["match"], a["name"]):
                dig = a.get("digest") or ""
                return {"url": a["browser_download_url"], "version": rel["tag_name"],
                        "sha256": dig[7:] if dig.startswith("sha256:") else "",
                        "kind": item.get("kind") or ("msi" if a["name"].endswith(".msi") else "exe"),
                        "args": item.get("args", ""), "exe": item.get("exe", "")}
        raise ToolError("Bản phát hành GitHub không có file phù hợp.")
    path = item["winget"]
    vers = [x["name"] for x in get_json(API + quote(path)) if x["type"] == "dir" and re.match(r"\d", x["name"])]
    if not vers:
        raise ToolError("Manifest winget không có phiên bản nào.")
    pid, last = path.split("/", 1)[1].replace("/", "."), None
    for ver in sorted(vers, key=_ver, reverse=True)[:4]:     # bản mới nhất có thể chỉ dành cho ARM64
        man = yaml.safe_load(get(RAW + quote(f"{path}/{ver}/{pid}.installer.yaml")).decode("utf-8"))
        try:
            return {**pick(man), "version": ver, **({"kind": item["kind"]} if "kind" in item else {})}
        except ToolError as e:
            last = e
    raise last


def pick(man) -> dict:
    """Chọn bộ cài phù hợp nhất (x64, tiếng Anh, toàn máy) từ manifest winget."""
    def score(i):
        loc = i.get("InstallerLocale", man.get("InstallerLocale", "")) or "en"
        return ({"x64": 0, "neutral": 1, "x86": 2}.get(i.get("Architecture"), 9),
                not loc.lower().startswith("en"),
                i.get("Scope", man.get("Scope", "machine")) != "machine")
    ok = [i for i in man["Installers"]
          if i.get("Architecture") in ("x64", "x86", "neutral")
          and i.get("InstallerType", man.get("InstallerType")) not in ("msix", "appx", "pwa", "msstore")]
    if not ok:
        raise ToolError("Không có bộ cài cho Windows x64.")
    i = min(ok, key=score)
    typ = i.get("InstallerType", man.get("InstallerType", "exe"))
    sw = {**(man.get("InstallerSwitches") or {}), **(i.get("InstallerSwitches") or {})}
    args = " ".join(x for x in (sw.get("Silent") or SILENT.get(typ, ""), sw.get("Custom", "")) if x)
    exe = ""
    if typ == "zip":
        nested = i.get("NestedInstallerFiles") or man.get("NestedInstallerFiles") or [{}]
        exe = nested[0].get("RelativeFilePath", "")
    kind = "msi" if typ in ("msi", "wix") else "zip" if typ == "zip" else "exe"
    return {"url": i["InstallerUrl"], "sha256": i["InstallerSha256"].lower(), "kind": kind,
            "args": args, "exe": exe.replace("\\", "/")}


def _item_dir(app, n) -> Path:
    return store() / app["id"] / str(n)


def cached(app) -> list:
    """Danh sách meta đã tải đủ của app; rỗng nếu thiếu."""
    out = []
    for n, it in enumerate(app["items"]):
        if "file" in it:             # phần mềm riêng của người dùng
            f = (app_dir() / it["file"]).resolve()
            if app_dir() not in f.parents or not f.is_file():
                return []
            kind = it.get("kind") or ("msi" if f.suffix.lower() == ".msi" else
                                      "zip" if f.suffix.lower() == ".zip" else "exe")
            out.append({"path": str(f), "kind": kind, "args": it.get("args", ""), "exe": it.get("exe", "")})
            continue
        m = load_json(_item_dir(app, n) / "meta.json", None)
        f = _item_dir(app, n) / m["file"] if m else None
        if not f or not f.is_file() or f.stat().st_size != m["size"]:
            return []
        out.append({**m, "path": str(f)})
    return out


def fetch_app(app, pct=None, cancel=None, refresh=False, info=None):
    if cached(app) and not refresh:
        return
    for n, it in enumerate(app["items"]):
        if "file" in it:
            if not cached(app):
                raise ToolError(f"Không thấy file {it['file']} cạnh tool.")
            continue
        d, old = _item_dir(app, n), {}
        r = resolve(it)
        old = load_json(d / "meta.json", {})
        if all(old.get(x) == r[x] for x in ("url", "sha256", "version")) and (d / old["file"]).is_file():
            continue
        name = re.sub(r"[^\w.+-]", "_", urlsplit(r["url"]).path.rsplit("/", 1)[-1]) or "setup.exe"
        f = download(r["url"], d / name, on_pct=pct, on_info=info, cancel=cancel, sha256=r["sha256"] or None)
        if r["signer"]:
            r["verified"] = signed_by(f, r["signer"])
        if old.get("file") and old["file"] != name:
            (d / old["file"]).unlink(missing_ok=True)
        (d / "meta.json").write_text(json.dumps({**r, "file": name, "size": f.stat().st_size}), "utf-8")


def sha256(path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def signed_by(path, signer) -> bool:
    """Kiểm chữ ký số ngay lúc tải, vì máy vừa cài xong có thể chưa có mạng để xác minh chứng chỉ."""
    out = run(["powershell", "-NoProfile", "-Command",
               f"$s = Get-AuthenticodeSignature -LiteralPath '{str(path).replace(chr(39), chr(39) * 2)}'; "
               "\"$($s.Status)|$($s.SignerCertificate.Subject)\""], check=False) if shutil.which("powershell") else ""
    if "HashMismatch" in out or ("Valid|" in out and f"O={signer}" not in out):
        Path(path).unlink(missing_ok=True)
        raise ToolError(f"Chữ ký số không phải của {signer}.")
    return "Valid|" in out


def fetch(opts, step, pct, cancel):
    """Tải những phần mềm còn thiếu. Lỗi mạng không chặn việc cài Windows."""
    for a in selected(opts):
        if not cached(a):
            step(f"Tải {a['name']}")
            try:
                fetch_app(a, pct, cancel)
            except Cancelled:
                raise
            except Exception as e:
                log(f"Không tải được {a['id']}: {e}")
                step(f"Bỏ qua {a['name']} (không tải được), sẽ thử lại bằng winget sau khi cài")


def office_xml(opts, src="") -> str:
    prod, chan = OFFICE.get(opts.get("office", ""), next(iter(OFFICE.values())))
    path = f' SourcePath="{src}"' if src else ""
    apps = "".join(f'<ExcludeApp ID="{x}"/>' for x in
                   ("Access", "Groove", "Lync", "OneDrive", "Publisher", "Teams"))
    return (f'<Configuration><Add OfficeClientEdition="64" Channel="{chan}"{path}>'
            f'<Product ID="{prod}"><Language ID="en-us"/>{apps}</Product></Add>'
            '<Display Level="None" AcceptEULA="TRUE"/>'
            '<Property Name="FORCEAPPSHUTDOWN" Value="TRUE"/></Configuration>')


def stage(opts, post: Path, job_id: str):
    """Chép phần mềm đã tải vào bộ cài và ghi config.json cho post.ps1."""
    items = []
    for a in selected(opts):
        metas, out = cached(a), []
        d = post / "apps" / a["id"]
        for n, m in enumerate(metas):
            d.mkdir(parents=True, exist_ok=True)
            name = f"{n}_{Path(m['path']).name}"
            if m["kind"] == "zip":
                name = f"{n}"
                _unzip(m["path"], d / name)
            else:
                shutil.copy(m["path"], d / name)
            if m["kind"] == "odt":
                (d / "config.xml").write_text(office_xml(opts), "utf-8")
            out.append({"file": f"apps\\{a['id']}\\{name}", "kind": m["kind"], "args": m["args"],
                        "exe": m.get("exe", "").replace("/", "\\"), "signer": m.get("signer", ""),
                        "verified": bool(m.get("verified") or (
                            m.get("signer") and signed_by(m["path"], m["signer"]))),
                        "hash": "" if m["kind"] == "zip" else sha256(m["path"])})
        items.append({"id": a["id"], "name": a["name"], "winget": a.get("winget_id", ""),
                      "startup": bool(a.get("startup")), "items": out})
    cfg = {"job": job_id, "computer": opts.get("computer", ""), "tweaks": list(opts.get("tweaks", ())), "apps": items,
           "title": opts.get("mode_title", ""), "preset": opts.get("preset", ""),
           "telegram_token": opts.get("telegram_token", ""), "telegram_chat": opts.get("telegram_chat", ""),
           "remote_password": opts.get("remote_password", "") if "rustdesk" in opts.get("apps", ()) else "",
           "autologon": not opts.get("password"),
           "reboot": bool(opts.get("reboot_after", True)), "keep_stage": bool(opts.get("keep_stage"))}
    post.mkdir(parents=True, exist_ok=True)
    (post / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), "utf-8-sig")


def _unzip(src, dst: Path):
    with zipfile.ZipFile(src) as z:
        for i in z.infolist():
            p = (dst / i.filename).resolve()
            if dst.resolve() not in p.parents and p != dst.resolve():
                raise ToolError(f"File nén có đường dẫn bất thường: {i.filename}")
        z.extractall(dst)
