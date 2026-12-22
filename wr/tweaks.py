"""Danh sách tinh chỉnh hiển thị trên giao diện. Phần thực thi nằm trong payload/post.ps1 theo cùng id.

(id, nhãn, bật mặc định, cảnh báo)
"""
GROUPS = (
    ("Hệ thống & hiển thị", (
        ("netfx3", ".NET Framework 3.5", True, ""),
        ("legacy", "Legacy Components (DirectPlay)", False, ""),
        ("netshare", "Bật chia sẻ mạng LAN", True, ""),
        ("smb1", "SMB 1.0 / CIFS", False, "Giao thức cũ, là đường lây WannaCry. Chỉ bật khi có máy in/NAS đời cũ."),
        ("thispc", "Hiện This PC ngoài Desktop", True, ""),
        ("fileext", "Hiện đuôi mở rộng của file", True, ""),
        ("deskarrange", "Tự xếp biểu tượng Desktop", True, ""),
        ("classicmenu", "Menu chuột phải kiểu cũ (Win 11)", False, ""),
        ("timesync", "Đồng bộ giờ qua Internet", True, ""),
        ("vnformat", "Kiểu Việt Nam (ngày dd/MM, giờ 24h)", False, ""),
    )),
    ("Riêng tư & trợ lý ảo", (
        ("cortana", "Tắt Cortana", True, ""),
        ("copilot", "Gỡ Copilot & tắt tìm kiếm Bing", True, ""),
        ("meetnow", "Ẩn Meet Now / People / Teams", True, ""),
        ("suggest", "Tắt quảng cáo, gợi ý ở Start", True, ""),
        ("edgefre", "Bỏ qua Edge First Run", True, ""),
        ("telemetry", "Giảm thu thập dữ liệu", True, ""),
        ("spotlight", "Tắt Windows Spotlight", False, ""),
        ("uac", "Tắt hỏi UAC cho admin", False, "Phần mềm độc hại có thể chiếm quyền admin mà không cần hỏi."),
    )),
    ("Taskbar & ứng dụng", (
        ("debloat", "Gỡ ứng dụng rác có sẵn (Solitaire, Skype...)", True, ""),
        ("news", "Tắt News and Interests", True, ""),
        ("widgets", "Tắt Widgets (Win 11)", True, ""),
        ("taskleft", "Taskbar canh trái (Win 11)", False, ""),
        ("toast", "Tắt thông báo (Notification)", False, "Cảnh báo của Windows Security cũng sẽ không hiện."),
        ("onedrive", "Không cài OneDrive", False, ""),
        ("restore", "Bật System Restore cho ổ C:", True, ""),
    )),
    ("Hiệu năng & bảo mật", (
        ("power", "Không ngủ khi cắm sạc", False, ""),
        ("faststart", "Tắt Fast Startup", False, ""),
        ("hiperf", "Nguồn: hiệu năng cao", False, ""),
        ("gamemode", "Bật Game Mode", False, ""),
        ("gamedvr", "Tắt quay màn hình Game Bar", False, ""),
        ("mouseaccel", "Tắt tăng tốc chuột", False, ""),
        ("visualfx", "Giảm hiệu ứng để chạy nhanh", False, ""),
        ("autorun", "Chặn AutoRun từ USB", False, ""),
        ("pua", "Defender chặn phần mềm rác (PUA)", False, ""),
        ("bitlocker", "Chặn tự mã hóa ổ (BitLocker)", False, "Laptop bị mất có thể bị đọc dữ liệu."),
    )),
)
ALL = [t for _, g in GROUPS for t in g]
DEFAULT = [t[0] for t in ALL if t[2]]

# Gói tối ưu: chọn một lần, tự tích các tinh chỉnh phù hợp. (tên, mô tả, danh sách id)
_BASE = ["netfx3", "thispc", "fileext", "deskarrange", "timesync", "suggest", "edgefre", "restore"]
_CLEAN = ["cortana", "copilot", "meetnow", "telemetry", "debloat", "news", "widgets"]
PRESETS = (
    ("Không", "Giữ Windows như vừa cài", []),
    ("Cơ bản", "An toàn nhất, hợp máy giao cho người khác", _BASE),
    ("Văn phòng", "Dọn dẹp, tắt quảng cáo gợi ý, chia sẻ mạng LAN", _BASE + _CLEAN + ["netshare", "power"]),
    ("Gaming", "Hiệu năng cao, Game Mode", _BASE + _CLEAN + ["legacy", "power", "faststart", "hiperf", "gamemode",
                                                            "gamedvr", "mouseaccel"]),
    ("Bảo mật tối đa", "Giảm thu thập dữ liệu, chặn AutoRun và phần mềm rác",
     _BASE + _CLEAN + ["spotlight", "autorun", "pua"]),
    ("Tốc độ tối đa", "Gỡ ứng dụng thừa, giảm hiệu ứng, nguồn hiệu năng cao",
     _BASE + _CLEAN + ["power", "hiperf", "visualfx"]),
)
CUSTOM = "Tùy chỉnh"


def preset_of(ids) -> str:
    """Tên gói khớp đúng danh sách tinh chỉnh, hoặc 'Tùy chỉnh'."""
    s = set(ids)
    return next((n for n, _, t in PRESETS if set(t) == s), CUSTOM)
