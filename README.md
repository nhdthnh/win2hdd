# WinRescue 1Click

Cài lại Windows 10/11 ngay từ ổ cứng (không cần USB boot), kèm bộ công cụ cứu hộ. Một file exe portable, miễn phí.

## Dùng

Chép `dist\WinRescue.exe` vào USB và chạy bằng quyền Administrator. Tool tự tạo cạnh exe: `Apps\`
(kho phần mềm offline). Nhật ký `Apps\WinRescue.log` chỉ có khi cài Windows hoặc gặp lỗi.

Cấu hình lưu ngay trong `WinRescue.exe` (luồng phụ NTFS), đi theo khi chép giữa các ổ NTFS. Chép đè bản mới hoặc
gửi qua mạng thì cấu hình về mặc định. USB FAT32/exFAT không hỗ trợ nên tool dùng `Apps\settings.json`.

| Tình huống | Cách làm |
|---|---|
| Windows còn chạy, muốn cài lại ổ C: | Cài lại Windows → chọn ISO → chọn C: → khởi động lại khi được nhắc |
| Windows hỏng, SSD mới | Boot USB WinPE → chạy tool → chọn phân vùng, hoặc bật "xóa cả ổ" |
| Không vào được Windows | Boot USB WinPE → Công cụ cứu hộ → Nạp lại boot |

### Cách cài

| Cách | Giữ lại | Ghi chú |
|---|---|---|
| Sửa / nâng cấp Windows | Ứng dụng, dữ liệu, tài khoản | Chạy `setup.exe /auto upgrade` của ISO; cần ISO cùng ngôn ngữ, build bằng hoặc mới hơn |
| Cài lại, giữ tài khoản, dữ liệu | Dữ liệu, tài khoản | `setup.exe /auto dataonly`; ứng dụng bị gỡ |
| Cài sạch, giữ bản cũ | Windows cũ trong `Windows.old` | Không format: chuyển Windows, Program Files, ProgramData, Users vào `Windows.old` rồi bung bản mới |
| Cài sạch hoàn toàn | Driver (tùy chọn nhóm) | Format phân vùng đích |

Hai cách đầu chỉ dùng được khi đang chạy Windows và cần file ISO; tối ưu và phần mềm cài sau chỉ áp dụng cho hai
cách cài sạch. Trước khi cài, tool kiểm tra: cắm sạc, đủ RAM, chỗ chép tạm, Windows không chờ khởi động lại, Secure
Boot cho phép khởi động WinPE. Hàng bắt buộc chưa đạt thì không cho cài. Chuẩn bị xong, tool đếm ngược 30 giây rồi tự
khởi động lại; bấm **Hủy cài** để trả máy về như cũ.

**Gói tối ưu** (Không, Cơ bản, Văn phòng, Gaming, Bảo mật tối đa, Tốc độ tối đa) tự tích các tinh chỉnh phù hợp.
**Chọn gói driver** để chỉ mang theo một số nhóm (ổ cứng luôn được giữ). **Lưu cấu hình...** ghi toàn bộ lựa chọn vào
`Apps\profiles\<tên>.json` trên USB để nạp lại cho máy khác.

## Thử trên máy ảo

1. Tạo VM: firmware UEFI, 4 GB RAM, ổ 60 GB trở lên. **Chụp snapshot** trước mỗi lần thử.
2. Cài sẵn Windows 10/11 trong VM rồi chép exe và file ISO vào **trong** VM.
3. Thử cài lại C: với vùng đệm "Tự tạo", rồi thử với một phân vùng D: riêng.
4. Thử hủy ở màn hình "Sẵn sàng" để kiểm tra máy được trả về như cũ.

Khi lỗi, lấy: `Apps\WinRescue.log` cạnh exe, `<ổ đệm>:\WRSETUP\<mã>\engine.log` và `dism.log`, `C:\WRLogs\post.log`.

## Nguyên tắc an toàn

- Mọi kiểm tra chạy trước khi format. Hủy hoặc lỗi trước bước đó thì máy được hoàn nguyên.
- WinPE chỉ được khởi động một lần; hỏng giữa chừng thì lần sau máy vào lại Windows cũ.
- Đích và phân vùng boot được nhận bằng file đánh dấu, không đoán theo ký tự ổ đĩa.

## Giới hạn

- Chỉ Windows 10/11 x64 (x86 khi Legacy). Không hỗ trợ ARM, `install.swm`.
- Không kèm công cụ kích hoạt. Office, WinRAR cần bản quyền của người dùng.
- Token Telegram và mật khẩu lưu **không mã hóa** nếu bật "Nhớ mật khẩu và token trên USB".

## Thêm phần mềm riêng

Đặt file vào `Apps\custom\` và tạo `apps.json` cạnh exe:

```json
[{"id": "mayin", "name": "Driver máy in", "group": 2,
  "items": [{"file": "Apps/custom/printer.exe", "args": "/S"}]}]
```

## Tự build

`powershell -ExecutionPolicy Bypass -File build.ps1` (cần Python 3.12).

## Cập nhật

Khi có mạng, tool tự kiểm tra [GitHub Releases](https://github.com/nhdthnh/win2hdd/releases) lúc mở. Có bản mới thì góc
trên bên phải hiện nút **Cập nhật**: tool tải `WinRescue.exe` mới, đối chiếu SHA256 do GitHub tính, thay file, giữ
nguyên cấu hình rồi tự mở lại.

Phát hành bản mới (người bảo trì): tăng `VERSION` trong `wr/__init__.py`, commit, rồi chạy
`python release.py "ghi chú"`.
