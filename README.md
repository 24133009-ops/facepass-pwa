# FacePass PWA

[![Portfolio CI](https://github.com/24133009-ops/facepass-pwa/actions/workflows/ci.yml/badge.svg)](https://github.com/24133009-ops/facepass-pwa/actions/workflows/ci.yml)

Đồ án AWS hỗ trợ giảng viên điểm danh từ ảnh lớp, duyệt lại các trường hợp không chắc chắn và gửi cảnh báo vắng học. Frontend React PWA kết hợp backend SAM serverless; Rekognition xử lý khuôn mặt, còn quyết định điểm danh cuối cùng thuộc giảng viên. Có chế độ mock để thử toàn bộ luồng mà không cần tài khoản AWS.

## Tính năng

- Đăng nhập Cognito, xử lý mật khẩu tạm `NEW_PASSWORD_REQUIRED`; token/challenge chỉ trong memory.
- Quản lý lớp, danh sách sinh viên và import CSV; phân quyền theo chủ lớp.
- Ghi danh 2–3 ảnh với consent, kiểm tra chất lượng và phát hiện mặt đã thuộc hồ sơ khác.
- Quét 1–4 ảnh lớp, crop từng mặt, gộp điểm tốt nhất; cờ nhận dạng gần nhau/trùng mặt buộc duyệt trực quan.
- Chốt điểm danh có khóa/digest và audit sửa tay; mail lưu checkpoint, retry riêng cho pending/failed.
- Xuất CSV UTF-8 BOM/chống formula injection; PWA chỉ cache tài nguyên tĩnh, không cache API/ảnh sinh trắc.
- Thu hồi dữ liệu khuôn mặt, giữ điểm danh thủ công; lifecycle/TTL cho dữ liệu tạm và log retention cấu hình được.

## Kiến trúc

```mermaid
flowchart LR
    Browser[React PWA] --> CDN[CloudFront + security headers]
    CDN --> Static[S3 frontend private / OAC]
    Browser --> Cognito[Cognito]
    Browser -->|JWT| API[HTTP API Gateway]
    API --> Lambda[4 Lambda Python 3.12]
    Browser -->|Presigned POST| Temp[S3 ảnh tạm]
    Lambda --> Temp
    Lambda --> Rek[Rekognition]
    Lambda --> DB[(DynamoDB)]
    Lambda --> SSM[SSM SecureString]
    Lambda --> Mail[Gmail SMTP / STARTTLS]
```

CloudFront phục vụ frontend S3; bản hiện tại **không có proxy /api**. Build production cần đặt `VITE_API_URL` bằng output API Gateway và cấu hình Cognito client ID. Xem [kiến trúc và quyết định thiết kế](docs/ARCHITECTURE.md).

```mermaid
flowchart TD
    Upload[Upload 1–4 ảnh] --> Detect[DetectFaces / crop / search]
    Detect -->|AWS lỗi / ảnh không mặt| Fail[Báo lỗi, không kết luận vắng]
    Detect --> Merge[Gộp identity / đánh dấu nghi vấn]
    Merge --> Review[Giảng viên duyệt ảnh / phân loại]
    Review -->|Đủ roster, hết uncertain, đủ cờ đã duyệt| Confirm[Khóa digest / audit / lưu điểm danh]
    Confirm --> Mail[Gửi mail có checkpoint / pending khi thiếu thời gian]
    Mail --> History[Lịch sử / retry riêng / CSV]
```

## Tech stack

React 18, TypeScript, Vite 7, Tailwind CSS 3, Framer Motion; SAM, Lambda Python 3.12/x86_64, Rekognition, DynamoDB on-demand, S3, Cognito, CloudFront, SSM và Gmail SMTP. Kiểm thử: pytest/coverage, Ruff, Vitest/React Testing Library, Playwright; hạ tầng: SAM/cfn-lint; security: Gitleaks, pip-audit, npm audit. Phiên bản cài được ghim ở requirements/lockfile; [nguồn phiên bản đã kiểm tra](docs/HARDENING_SOURCES.md).

## Ảnh chụp ứng dụng

Các ảnh sau **chạy ở mock mode**, chụp bằng Playwright từ ứng dụng thật. Dữ liệu fixture giả; ảnh upload là chữ/màu do canvas sinh, không có ảnh người thật; không phải demo AWS hay kết quả nhận diện thực.

| Đăng nhập mock | Danh sách lớp mock |
| --- | --- |
| ![Đăng nhập — mock mode](docs/screenshots/01-login-mock.png) | ![Lớp học — mock mode](docs/screenshots/02-classes-mock.png) |

| Consent/ghi danh mock | Duyệt điểm danh mock |
| --- | --- |
| ![Ghi danh — mock mode](docs/screenshots/03-enrollment-mock.png) | ![Review — mock mode](docs/screenshots/04-review-mock.png) |

![Lịch sử — mock mode](docs/screenshots/05-history-mock.png)

Tái tạo: `$env:CAPTURE_PORTFOLIO_SHOTS='1'`, rồi chạy `npm run test:e2e` trong frontend. Test chặn HTTPS ngoài localhost. Nếu download Chromium bị hạn chế, có thể đặt `PLAYWRIGHT_EXECUTABLE_PATH` đến Chrome tương thích đã cài; luôn dùng profile tạm.

## Chạy thử local không AWS

Cần Git và Node LTS. Mock có sẵn trong `frontend/.env.development` (`VITE_USE_MOCK=true`); không cần credential.

```powershell
git clone https://github.com/24133009-ops/facepass-pwa.git
Set-Location facepass-pwa/frontend
npm ci
npm run dev
```

Mở URL localhost Vite in ra, dùng dữ liệu đăng nhập giả hiển thị trong mục demo. Chế độ mock không gửi ảnh/mail lên AWS và không chứng minh AI chính xác.

Kiểm thử frontend:

```powershell
npm run lint
npm run typecheck
npm test
npx playwright install chromium
npm run test:e2e
```

Backend (PowerShell từ repo, Python 3.12):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/src/requirements.txt -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m ruff check backend scripts
.\.venv\Scripts\python.exe -m pytest --cov=backend/src --cov-report=term-missing
sam validate --lint --template-file backend/template.yaml --region ap-southeast-1
```

Không dùng `scripts/check.ps1` cũ làm gate Python 3.12: script đó vẫn chọn Python 3.14 và build dist. Trên Windows nếu dist/cache bị khóa, dùng thư mục build mới; Playwright config đã tạo output riêng mỗi lượt. Kết quả local và sự cố công cụ được ghi trong [tiến độ hardening](docs/HARDENING_PROGRESS.md). Badge CI phản ánh GitHub sau push; local pass không đồng nghĩa CI từ xa đã xanh.

## Kết quả đánh giá

**Chưa đo trên lớp thật.** Chưa công bố precision/recall/FAR/FRR, latency hoặc chi phí AWS. Không dùng số test, similarity hay số liệu mock làm accuracy.

[Quy trình đánh giá](docs/EVALUATION_PROTOCOL.md) có dataset ngoài Git, mẫu âm chưa ghi danh, ground truth, điều kiện chụp và threshold sweep 70–99. Công cụ `scripts/evaluate_recognition.py --mock` tự kiểm offline; chế độ AWS thật chỉ chạy khi người vận hành chủ động cho phép, có consent/ngân sách và profile riêng. Báo cáo chỉ chứa số tổng hợp; không ảnh/tên/ID người tham gia.

## Bảo mật và quyền riêng tư

JWT/ownership, bucket private/SSE-S3/deny HTTP, upload JPEG có MIME/magic/size check, purge best effort, S3 lifecycle và TTL phiên tạm. Giảng viên duyệt cờ và quyết định điểm danh, ghi audit trong DynamoDB. CSP/HSTS/nosniff/chống nhúng iframe ở CloudFront; token không lưu browser storage. Xem [PRIVACY](docs/PRIVACY.md), [consent form](docs/templates/consent-form.md), [threat model](docs/THREAT_MODEL.md) và [báo lỗi bảo mật](SECURITY.md).

## Giới hạn đã biết

- Không Face Liveness/GPS enforcement; ảnh in/màn hình và giảng viên cố tình chốt sai vẫn là rủi ro. [Lộ trình Liveness](docs/LIVENESS_ROADMAP.md) chỉ là tài liệu.
- Kiểm mặt trùng trước index không tạo giao dịch xuyên Rekognition/DynamoDB; hai ghi danh đồng thời ở hai hồ sơ vẫn cần đối soát. Lỗi commit/index chưa rõ kết quả có thể khóa hồ sơ để xử lý thủ công.
- Tối đa 4 ảnh/60 mặt phát hiện, Lambda 25 giây; không có queue xử lý lớp lớn. Chưa đo tải/độ chính xác trên lớp thật.
- SMTP accept không chứng minh thư đã vào Inbox; mất checkpoint sau gửi có cửa sổ trùng. delivery_unknown không tự retry.
- Purge/lifecycle/TTL có độ trễ và có thể lỗi; không bảo đảm ảnh biến mất tức thì. Lịch sử đã chốt, CSV/hộp thư chưa có cơ chế xóa toàn bộ tự động; thời hạn học vụ cần nhóm/trường chốt.
- CSP ApiConnectOrigin mặc định giới hạn API Gateway Singapore nhưng còn wildcard; cần thu hẹp về API origin cụ thể sau deploy đầu. Log group cũ cần adopt/import trước thêm resource cùng tên.
- CI GitHub, vận hành AWS bản hardening và toàn bộ nghĩa vụ pháp lý chưa được xác nhận bằng test local. Không tuyên bố chứng nhận tuân thủ hay chính xác tuyệt đối.
- Audit npm hiện còn 4 advisory moderate trong chuỗi Workbox/glob/minimatch; gate high/critical pass. Theo dõi bản vá, không force-update qua major chỉ để giấu cảnh báo.

## Tài liệu

- [Kiểm toán ban đầu](docs/AUDIT.md) · [tiến độ/gate từng phase](docs/HARDENING_PROGRESS.md)
- [Kiến trúc](docs/ARCHITECTURE.md) · [threat model](docs/THREAT_MODEL.md) · [quyền riêng tư](docs/PRIVACY.md)
- [Đánh giá](docs/EVALUATION_PROTOCOL.md) · [demo và thực nghiệm sau deploy](docs/DEMO_EVALUATION.md)
- [Runbook hiện hành](docs/DEPLOY.md) · [deployment chi tiết kế thừa](docs/DEPLOYMENT.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md) · [cleanup](docs/CLEANUP.md)
- [Câu hỏi bảo vệ](docs/QA_AWS_BAO_VE.md) · [nguồn chính thống](docs/HARDENING_SOURCES.md)

Giấy phép mã nguồn: [MIT](LICENSE); chủ sở hữu cần điền tên ở LICENSE trước phát hành công khai. Giấy phép không cấp quyền dùng dữ liệu người tham gia hay credential.
