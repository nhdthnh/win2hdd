"""Phát hành bản mới lên GitHub Releases.

    python release.py "Ghi chú bản phát hành"

Đọc VERSION trong wr/__init__.py, đóng gói lại exe, gắn tag vX.Y.Z, đẩy lên GitHub, tạo Release
kèm WinRescue.exe. Token lấy từ Git Credential Manager (cùng tài khoản dùng để git push),
không ghi ra màn hình hay file.
"""
import hashlib
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from wr import VERSION                     # noqa: E402
from wr.update import ASSET, REPO          # noqa: E402

API = f"https://api.github.com/repos/{REPO}"


def git(*a, capture=True):
    r = subprocess.run(["git", *a], cwd=ROOT, capture_output=capture, text=True, encoding="utf-8")
    if r.returncode:
        sys.exit(f"git {' '.join(a)} lỗi:\n{r.stderr or r.stdout}")
    return (r.stdout or "").strip()


def token():
    r = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True)
    t = dict(x.split("=", 1) for x in r.stdout.splitlines() if "=" in x).get("password")
    if not t:
        sys.exit("Không lấy được thông tin đăng nhập GitHub. Hãy git push một lần để đăng nhập.")
    return t


def call(method, url, tok, data=None, ctype="application/json"):
    body = json.dumps(data).encode() if isinstance(data, dict) else data
    req = urllib.request.Request(url, body, method=method, headers={
        "Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json", "Content-Type": ctype,
        "User-Agent": "WinRescue-release"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        sys.exit(f"GitHub trả lỗi {e.code}: {e.read().decode(errors='replace')[:400]}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    notes = sys.argv[1] if len(sys.argv) > 1 else ""
    tag = f"v{VERSION}"
    if git("status", "--porcelain"):
        sys.exit("Còn thay đổi chưa commit. Hãy commit trước khi phát hành.")
    if tag in git("tag", "--list", tag).split():
        sys.exit(f"Tag {tag} đã có. Hãy tăng VERSION trong wr/__init__.py.")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "build.ps1"], cwd=ROOT)
    if r.returncode:
        sys.exit("Đóng gói lỗi.")
    exe = ROOT / "dist" / ASSET
    data = exe.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    git("tag", "-a", tag, "-m", f"WinRescue {VERSION}")
    git("push", "origin", "HEAD", tag, capture=False)
    tok = token()
    rel = call("POST", f"{API}/releases", tok, {"tag_name": tag, "name": f"WinRescue {VERSION}", "body": notes})
    up = rel["upload_url"].split("{")[0] + f"?name={ASSET}"
    a = call("POST", up, tok, data, "application/octet-stream")
    if a.get("digest") not in (None, f"sha256:{sha}"):
        sys.exit(f"Mã băm trên GitHub ({a.get('digest')}) khác file vừa đóng gói ({sha}).")
    print(f"Đã phát hành {tag}: {rel['html_url']}\nSHA256 {sha}")


if __name__ == "__main__":
    main()
