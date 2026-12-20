# Vision Clicker – Update Server

Kho này dùng để phân phối bản cập nhật cho ứng dụng Vision Clicker trên Windows.

## Cấu trúc
- `version.txt`: phiên bản đang phát hành.
- `VisionClicker_update.zip`: gói cập nhật do ứng dụng tải về.
- GitHub Releases: nơi ứng dụng kiểm tra phiên bản mới nhất và tải gói cập nhật.

## Phát hành phiên bản
1. Cập nhật `version.txt` theo định dạng X.Y.Z.
2. Thay `VisionClicker_update.zip` bằng gói mới. ZIP phải chứa trực tiếp:
   - `vision_clicker.py`
   - `vision_clicker_updater.py`
   - `version.txt`
   - Có thể có `requirements.txt` và `README.txt`
3. Commit thay đổi `VisionClicker_update.zip` lên nhánh `main`.
4. GitHub Actions tự tạo Release có tag `vX.Y.Z` và đính kèm ZIP.

Không tải lên cấu hình cá nhân, mật khẩu, token hoặc dữ liệu riêng tư.
