# Screenshot mock tạo bằng Playwright

5 PNG được chụp từ ứng dụng chạy mock trên localhost bằng frontend/e2e/mock-flow.spec.ts, có nhãn MOCK trong ảnh. Không dùng ảnh người thật hoặc tài nguyên AWS; ảnh upload chỉ là canvas chữ/màu tổng hợp, danh sách là fixture giả từ repo. Không dùng các ảnh này để chứng minh deploy hay độ chính xác Rekognition.

Từ frontend, cài browser rồi chạy:

```powershell
$env:CAPTURE_PORTFOLIO_SHOTS = '1'
npm run test:e2e
```

Nếu máy đã có Chrome tương thích và không tải được Chromium: đặt PLAYWRIGHT_EXECUTABLE_PATH đến chrome.exe trước chạy. Test dùng profile tạm, không dùng profile cá nhân. Không chỉnh tên file thành ảnh demo AWS hoặc thay bằng dữ liệu thật trong Git.
