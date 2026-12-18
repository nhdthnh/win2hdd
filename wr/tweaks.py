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
        ("classicmenu", "Menu chuột phải kiểu cũ (Win 11)", False, ""),
        ("power", "Không tự ngủ khi cắm điện", False, ""),
    )),
    ("Riêng tư & trợ lý ảo", (
        ("cortana", "Tắt Cortana", True, ""),
        ("copilot", "Tắt Copilot & tìm kiếm Bing", True, ""),
        ("meetnow", "Ẩn Meet Now / People / Teams", True, ""),
        ("suggest", "Tắt quảng cáo, gợi ý ở Start", True, ""),
        ("edgefre", "Bỏ qua Edge First Run", True, ""),
        ("telemetry", "Giảm thu thập dữ liệu", True, ""),
        ("spotlight", "Tắt Windows Spotlight", False, ""),
        ("uac", "Tắt hỏi UAC cho admin", False, "Phần mềm độc hại có thể chiếm quyền admin mà không cần hỏi."),
    )),
    ("Taskbar & bảo mật", (
        ("debloat", "Gỡ ứng dụng rác có sẵn (Solitaire, Skype...)", True, ""),
        ("news", "Tắt News and Interests", True, ""),
        ("widgets", "Tắt Widgets (Win 11)", True, ""),
        ("taskleft", "Taskbar canh trái (Win 11)", False, ""),
        ("toast", "Tắt thông báo (Notification)", False, "Cảnh báo của Windows Security cũng sẽ không hiện."),
        ("onedrive", "Gỡ OneDrive", False, ""),
        ("faststart", "Tắt Fast Startup", False, ""),
        ("restore", "Bật System Restore cho ổ C:", True, ""),
        ("bitlocker", "Tắt BitLocker tự động", False, "Laptop bị mất có thể bị đọc dữ liệu."),
    )),
)
ALL = [t for _, g in GROUPS for t in g]
DEFAULT = [t[0] for t in ALL if t[2]]
