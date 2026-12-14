# FacePass PWA

[![Portfolio CI](https://github.com/24133009-ops/facepass-pwa/actions/workflows/ci.yml/badge.svg)](https://github.com/24133009-ops/facepass-pwa/actions/workflows/ci.yml)

Đồ án AWS hỗ trợ giảng viên điểm danh từ ảnh lớp, duyệt kết quả nhận diện và gửi cảnh báo vắng học. React PWA kết hợp backend SAM serverless; Rekognition tìm khuôn mặt, giảng viên quyết định điểm danh cuối cùng. Có chế độ mock để thử luồng mà không cần AWS.

README là tài liệu chính của dự án, gộp hướng dẫn kiến trúc, vận hành, đánh giá và quyền riêng tư. `docs/` chỉ giữ screenshot và dữ liệu mẫu. **Kiểm thử local không xác nhận bản trên AWS đã deploy thành công hoặc nhận diện chính xác trên lớp thật.**

**Mục lục:** [Tính năng](#features) · [Ảnh ứng dụng](#screenshots) · [Kiến trúc](#architecture) · [Chạy & kiểm thử](#local) · [Deploy](#deployment) · [Đánh giá](#evaluation) · [Bảo mật & giới hạn](#privacy) · [Xử lý lỗi](#troubleshooting) · [Dọn AWS](#cleanup) · [Bảo vệ đồ án](#qa) · [Nguồn](#sources)

<a id="features"></a>
## Tính năng

- Cognito đăng nhập/đổi mật khẩu tạm; token và challenge chỉ trong memory, reload mất phiên.
- Quản lý lớp, sinh viên, import CSV; kiểm tra quyền sở hữu lớp ở backend.
- Ghi danh 2–3 ảnh có consent; kiểm tra chất lượng, index từng ảnh và kiểm tra mặt đã thuộc hồ sơ khác.
- Điểm danh từ 1–4 ảnh: detect, crop từng mặt, search và gộp điểm cao nhất. Trường hợp mơ hồ/trùng mặt phải được giảng viên duyệt.
- Confirm có khóa/digest, audit sửa tay; mail có checkpoint và retry riêng. Xuất CSV UTF-8 BOM, chống formula injection.
- PWA chỉ cache tài nguyên tĩnh; API/ảnh sinh trắc dùng NetworkOnly. Có thu hồi dữ liệu khuôn mặt, lifecycle ảnh và TTL dữ liệu tạm.

<a id="screenshots"></a>
## Ảnh ứng dụng

Ảnh chụp từ ứng dụng thật ở **mock mode**, dữ liệu fixture giả. Ảnh upload do canvas sinh, không có người thật; đây không phải bằng chứng deploy hay nhận diện AWS.

| Đăng nhập | Danh sách lớp |
| --- | --- |
| ![Đăng nhập mock](docs/screenshots/01-login-mock.png) | ![Lớp học mock](docs/screenshots/02-classes-mock.png) |

| Ghi danh và consent | Duyệt điểm danh |
| --- | --- |
| ![Ghi danh mock](docs/screenshots/03-enrollment-mock.png) | ![Review mock](docs/screenshots/04-review-mock.png) |

<details>
<summary>Lịch sử và cách tái tạo screenshot</summary>

![Lịch sử mock](docs/screenshots/05-history-mock.png)

Trong `frontend/`, đặt `$env:CAPTURE_PORTFOLIO_SHOTS='1'` rồi chạy `npm run test:e2e`. Test chặn HTTPS ngoài localhost, chỉ dùng dữ liệu giả.

</details>

<a id="architecture"></a>
## Kiến trúc và luồng xử lý

```mermaid
flowchart LR
    Browser[React PWA] --> CDN[CloudFront / OAC / security headers]
    CDN --> Static[S3 frontend private]
    Browser --> Cognito[Cognito User Pool]
    Browser -->|JWT| API[HTTP API Gateway]
    API --> Lambda[4 Lambda HTTP Python 3.12 / x86_64]
    Browser -->|Presigned POST JPEG| Photos[S3 ảnh tạm private]
    Lambda --> Photos
    Lambda -->|Manifest sau khi upload đủ ảnh| Jobs[S3 scan-jobs JSON]
    Jobs --> Worker[Lambda scan thứ 5 / tối đa 120 giây]
    Worker --> Rek
    Worker --> DB
    Lambda --> Rek[Rekognition collection theo lớp]
    Lambda --> DB[(DynamoDB: Classes / Students / Attendance / Sessions)]
    Lambda --> SSM[SSM SecureString]
    Lambda --> Mail[Gmail SMTP / STARTTLS]
```

CloudFront hiện chỉ phục vụ S3, **không proxy `/api`**. Build production phải đặt `VITE_API_URL` bằng output `ApiUrl` và cấu hình Cognito client ID. Nguồn: [template SAM](backend/template.yaml), [API client](frontend/src/services/api.ts).

Trong Learner Lab không được cấp quyền CloudFront, bộ sinh template hỗ trợ `--hosting api-gateway`: thêm Lambda tĩnh thứ sáu để phục vụ asset từ **bucket frontend vẫn private** qua HTTPS của HTTP API. Bốn route GET/HEAD tĩnh công khai; 15 route nghiệp vụ vẫn dùng Cognito JWT. Handler chỉ đọc allowlist asset, có CSP/HSTS, không đọc bucket ảnh hoặc fallback HTML cho API/SW thiếu file. Đây là phương án demo Lab, có thêm chi phí API/Lambda và cold start so với CDN; template tài khoản cá nhân vẫn giữ CloudFront. Xem [bộ sinh](scripts/prepare_lab_template.py), [static handler](backend/src/handlers/static_handler.py).

**Ghi danh:** xác minh chủ lớp, sinh viên và consent → cấp POST riêng cho từng ảnh → upload đủ 2–3 ảnh → khóa hồ sơ → kiểm đúng một mặt/chất lượng → index từng ảnh → lưu face IDs/receipt → purge ảnh best effort trong `finally`. Lỗi rõ kết quả rollback các vector mới đã biết; lỗi chưa rõ kết quả giữ trạng thái `processing/reconcile` để đối soát, không index lặp mù. Xem [enrollment handler](backend/src/handlers/enrollment_handler.py), [Rekognition](backend/src/common/rekognition.py), [operations](backend/src/common/operations.py).

```mermaid
flowchart TD
    Upload[Upload đủ 1–4 ảnh] --> Queue[POST scan / ghi manifest / trả 202]
    Queue --> Worker[S3 event / claim session có điều kiện]
    Worker --> Detect[DetectFaces / crop thêm 20% / search]
    Detect -->|AWS lỗi hoặc ảnh không có mặt| Fail[Báo lỗi, không kết luận vắng]
    Detect --> Merge[Gộp identity / đánh dấu nghi vấn]
    Merge --> Review[Giảng viên duyệt ảnh / quyết định present hoặc absent]
    Review -->|Đủ roster / hết uncertain / đã duyệt cờ| Confirm[Khóa digest / audit / lưu attendance]
    Confirm --> Mail[Gửi mail có checkpoint]
    Mail --> History[Lịch sử / retry pending hoặc failed / CSV]
```

Frontend poll `GET .../attendance/{sessionId}/result` bằng ID do server trả, không dùng ID upload để confirm. Event S3 chỉ nghe `scan-jobs/*.json`, không quét ngay khi từng JPEG vừa lên; tránh kết luận vắng trước khi đủ batch. Trạng thái `queued/scanning` trả 202, `scan_failed` trả lỗi; không biến lỗi AWS thành danh sách vắng. Nếu tiến trình bị kill/timeout trước checkpoint, lượt quét có thể kẹt và cần kiểm tra vận hành hoặc tạo lượt mới; chưa có cơ chế tự thu hồi scan lease. Xem [worker](backend/src/handlers/attendance_photo_handler.py), [attendance](backend/src/common/attendance.py), [result API](backend/src/handlers/attendance_handler.py).

Ngưỡng mặc định: search 80, present ≥90; match dưới 90 cần review. Sinh viên chưa có mẫu hợp lệ cần điểm danh thủ công. Session confirm được namespace theo lớp/upload ID; dữ liệu tên/email/actor/similarity lấy từ server. Confirm cần đủ roster, không trùng/uncertain; khóa digest giữ nguyên quyết định khi retry. Lưu attendance trước gửi mail; `sent` nghĩa SMTP đã accept, không đảm bảo Inbox. Xem [attendance](backend/src/common/attendance.py), [DynamoDB](backend/src/common/dynamodb.py), [mailer](backend/src/common/mailer.py).

| Quyết định | Lý do và đánh đổi |
| --- | --- |
| SAM/serverless | Giảm quản trị máy chủ; vẫn có cold start, quota, timeout và chưa đo ưu thế chi phí thực tế. |
| Presigned POST | Ảnh không đi qua API Gateway; giới hạn key/type/size/expiry. URL còn hiệu lực vẫn có thể replay vào cùng key. |
| Rekognition | Không tự huấn luyện model; phải đánh giá độc lập, similarity không phải accuracy. |
| Gmail + SSM | Phù hợp phạm vi đồ án; có giới hạn nhà cung cấp, không exactly-once. Chưa triển khai SES/queue. |
| Review và audit | Lưu actor/time/changes/flags; không có audit WORM, không ngăn giảng viên cố tình chốt sai. |
| TTL dữ liệu tạm | Không tự xóa lịch sử đã chốt; thời hạn học vụ phải được nhóm/trường quyết định. |

Stack: React 18, TypeScript, Vite 7, Tailwind CSS 3, Framer Motion; Lambda Python 3.12/x86_64, Pillow, boto3; DynamoDB on-demand, S3, Cognito, CloudFront, Rekognition, SSM, Gmail SMTP. Phiên bản cụ thể ở [package](frontend/package.json), [lockfile](frontend/package-lock.json), [runtime requirements](backend/src/requirements.txt) và [Pillow layer](backend/layers/pillow/requirements.txt).

<a id="local"></a>
## Chạy local không cần AWS

Cần Git và Node LTS. Mock được bật trong `frontend/.env.development`; không cần credential AWS.

```powershell
git clone https://github.com/24133009-ops/facepass-pwa.git
Set-Location facepass-pwa/frontend
npm ci
npm run dev
```

Mở URL localhost Vite in ra. Tài khoản **giả** hiển thị trên màn hình: `teacher@example.com` / `Teacher@123`; thử đổi mật khẩu tạm với `newteacher@example.com` / `TempPass@123`. Mock không gửi ảnh/mail lên AWS và không chứng minh độ chính xác AI.

<a id="testing"></a>
## Kiểm thử và tình trạng đã xác minh

Các kiểm tra AWS trong bảng dưới thực hiện ngày **13/12/2026**, bản ứng dụng trên AWS từ commit **`00093e6`**, stack `facepass-lab-dev`, vùng `us-east-1`. Các commit tài liệu/công cụ kiểm tra tiếp sau không thay đổi mã backend/frontend của bản ứng dụng này.

**[Mở FacePass HTTPS trên AWS Lab](https://zrtv8d54vd.execute-api.us-east-1.amazonaws.com)**. Bản này dùng API Gateway/Lambda phục vụ S3 private; không phải CloudFront. Cần tài khoản giảng viên do quản trị cấp. Link phụ thuộc trạng thái Lab và tài nguyên chưa bị dọn/reset.

**Kiểm tra lại ngày 14/12/2026:** từ máy kiểm tra, HTTPS tới `/` và `/api/classes` timeout trong bước TLS; DNS vẫn phân giải được, TLS tới AWS STS hoạt động. Thử địa chỉ lấy qua DNS công khai khác vẫn timeout, chưa xác minh từ mạng khác. Phiên CLI Lab trả `ExpiredToken`, nên chưa kiểm tra lại được trạng thái stack. Chưa đủ bằng chứng kết luận tài nguyên bị xóa hay lỗi mã nguồn; phải khởi động Lab, cập nhật credential và chạy lại smoke trước buổi demo. Các kết quả AWS ngày 13/12 bên dưới là bằng chứng lịch sử, không phải bảo đảm link đang hoạt động.

| Hạng mục | Kết quả thực tế |
| --- | --- |
| Backend local, cập nhật 14/12 | Python **3.12.10 Windows x64**: **205 test pass, 1 skip** (Windows không cho tạo symlink), **95 subtest pass**, không lỗi. Coverage **80,61%** (1.118/1.387 dòng); Ruff pass. |
| Backend Linux, kiểm tra 14/12 | Snapshot commit **`267f6b4`**, Python **3.12.16 Linux x86_64**: **169 test + 55 subtest pass**, coverage **80,53%**; chạy không mạng, source chỉ đọc, credential giả. Đây là bản trước các test nghiệm thu mới. |
| GitHub Actions, 14/12 | Commit **`0fb5199`**: **4/4 job pass** — backend Python 3.12/coverage ≥80%, frontend lint/typecheck/test/build/E2E, infra ba template và security. [Kết quả CI theo đúng SHA](https://github.com/24133009-ops/facepass-pwa/actions/runs/49240145532). SAM CLI được cài trong venv riêng vì yêu cầu cfn-lint <1.59; cfn-lint độc lập vẫn ghim 1.61.0, hai môi trường đều chạy `pip check`. |
| Frontend | **28 Vitest test**, lint/typecheck pass trong lần tích hợp; build production cấu hình AWS thật pass. Giao diện nguồn không đổi trong lần deploy Lab. |
| E2E mock | **3 test pass**: CSP, luồng mock, không cache API/ảnh. Đây không phải số lượt nhận diện thật. |
| Artifact Lambda | SAM build Linux x86_64 bằng image ghim digest; cả **6 handler** cold-import pass trên Linux Python 3.12.16 với mạng tắt. |
| Hạ tầng AWS | Stack **UPDATE_COMPLETE**; **15 route nghiệp vụ JWT**, 4 route static công khai; hai bucket chặn public, CORS ảnh chỉ đúng origin HTTPS. |
| HTTPS smoke | **14/14 pass**: web, CSP/HSTS/nosniff/chống iframe, SW/manifest đúng định dạng, SHA/API khớp và năm GET không token trả 401. [Script](scripts/smoke_aws.py). |
| Auth/owner/lỗi nhận diện AWS thật | **16/16 pass**: hai tài khoản QA hoàn tất password challenge, owner khác bị 403, upload ảnh JPEG đen → S3 job → lỗi không mặt 422; confirm lượt lỗi bị 409. Fixture và user QA đã dọn. [Script](scripts/verify_aws_flow.py). |
| Browser production | Chrome tải PWA thật, SW activated, offline vẫn có tài nguyên tĩnh; API/ảnh thử không được cache. UI hoàn tất NEW_PASSWORD_REQUIRED qua Cognito thật và gọi API có JWT trả 200; localStorage/sessionStorage trống; reload yêu cầu đăng nhập lại. |
| Mail qua Lambda | **7/7 pass** với session thủ công tổng hợp: SSM SecureString, confirm → Gmail accept, recipient lấy server, confirm lặp giữ checkpoint, retry mail sent bị chặn, CSV có BOM; đã dọn fixture. Người nhận đã xác nhận nhận cả mail Cognito và mail DEMO. [Script](scripts/verify_aws_mail.py). |
| Dependency | pip check/Ruff pass; pip-audit runtime trong Linux không thấy lỗ hổng đã biết. npm còn **4 moderate, 0 high/critical**; chưa có bản vá trong dependency major tương thích, không ép downgrade PWA. |

**Giới hạn bằng chứng:** ảnh đen chỉ kiểm đường lỗi, fixture mail được seed thủ công và ghi rõ DEMO; chúng không chứng minh nhận đúng khuôn mặt hay luồng ảnh người thật → confirm → mail. Chưa nghiệm thu camera thật trên bản Lab mới, index 2–3 ảnh người thật, gộp 1–4 ảnh lớp thật hoặc accuracy/latency/chi phí thực nghiệm. Bộ chạy và checklist cho nhóm đã được chuẩn bị, chưa có bộ ảnh thật để thực thi. CI GitHub trên commit mới nhất cần xem kết quả theo đúng SHA; workflow yêu cầu coverage backend tối thiểu 80%. Kết quả lịch sử 07/12 là 129 test backend + 10 subtest và coverage 79%; không dùng coverage cũ làm coverage hiện tại.

Các báo cáo JSON và screenshot kiểm tra nằm trong `backend/.aws-sam/` được Git ignore (`aws-smoke.json`, `flow-check.json`, `mail-check.json`, `browser-check.json`, `browser-auth-check.json`); không commit token/password/CSV chứa email hay ảnh sinh trắc. Các test backend cũ được giữ; workflow ở [ci.yml](.github/workflows/ci.yml).

<details>
<summary>Chạy lại kiểm tra AWS có chủ đích</summary>

Các lệnh sau gọi AWS thật và có thể tạo phí nhỏ. Flow probe dùng user/lớp/ảnh đen tạm và dọn đúng lượt. Mail probe seed một session demo thủ công, trực tiếp invoke Lambda với context kiểm thử, **không kiểm JWT ở lần invoke này**; JWT/owner isolation được kiểm riêng trong flow probe. Chỉ dùng email nhận thử đã đồng ý; thư có chữ DEMO, không phải thông báo học vụ thật.

```powershell
py -3.12 scripts/smoke_aws.py --web-url https://zrtv8d54vd.execute-api.us-east-1.amazonaws.com --api-url https://zrtv8d54vd.execute-api.us-east-1.amazonaws.com --expected-commit 00093e656986f0821d669b49a3f61c44e1b16003
py -3.12 scripts/verify_aws_flow.py --allow-aws --profile '<AWS_PROFILE>' --region us-east-1 --stack-name facepass-lab-dev
py -3.12 scripts/verify_aws_mail.py --allow-aws --profile '<AWS_PROFILE>' --region us-east-1 --stack-name facepass-lab-dev --recipient '<EMAIL_TEST_OWNED>'
```

Probe không tự retry nếu kết quả gửi chưa rõ; giữ checkpoint processing/delivery_unknown để đối soát. `sent` là SMTP accept; xác nhận Inbox/Spam là bước độc lập của người nhận. Sau khi thay App Password, redeploy Lambda theo quy trình được rà soát để các container đọc lại SSM, vì credential mail đang cache theo container.

</details>

<details>
<summary>Lệnh kiểm tra local</summary>

Trong `frontend/`:

```powershell
npm run lint
npm run typecheck
npm test
npx playwright install chromium
npm run test:e2e
```

Từ gốc repo, với Python 3.12 và SAM CLI:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/src/requirements.txt -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m ruff check backend scripts
.\.venv\Scripts\python.exe -m pytest --cov=backend/src --cov-report=term-missing
sam validate --lint --template-file backend/template.yaml --region ap-southeast-1
.\.venv\Scripts\cfn-lint.exe backend/template.yaml
.\.venv\Scripts\python.exe scripts/check_evaluation_files.py
.\.venv\Scripts\python.exe scripts/check_docs_links.py
```

Dùng các lệnh riêng ở trên hoặc workflow CI để kiểm tra đúng Python 3.12. Windows có thể khóa dist/cache: dùng thư mục build mới; Playwright đã tạo output riêng mỗi lượt. Khi không tải được Chromium, có thể đặt `PLAYWRIGHT_EXECUTABLE_PATH` tới Chrome tương thích đã cài; dùng profile tạm.

</details>

<a id="deployment"></a>
## Deploy AWS — Learner Lab hoặc tài khoản cá nhân

<details>
<summary>Runbook deploy và checklist nghiệm thu AWS</summary>

Đây là runbook tái lập. Bản Lab đã có biên bản kiểm tra ở mục trên; CloudFront trên tài khoản cá nhân vẫn chưa triển khai/xác minh. Không gửi key/token qua chat, không commit credential. Chỉ chạy lệnh tạo tài nguyên sau khi chọn đúng account/region/stack và kiểm tra ngân sách.

### 1. Chọn môi trường, đăng nhập và chuẩn bị mail

- Cần AWS CLI, SAM CLI, Docker đang chạy, Python 3.12, Node/npm. Dùng commit sạch đã kiểm thử; đối chiếu SHA với kết quả CI GitHub trước khi deploy.
- **Learner Lab:** khởi động lab, dùng đúng region và quyền mà lab cấp; ví dụ lệnh dưới dùng `us-east-1`, chưa xác minh lab cụ thể cho phép toàn bộ dịch vụ. Cấu hình credential phiên mới trực tiếp vào profile AWS CLI theo AWS Details → AWS CLI, hoặc dùng `aws login` nếu phiên Console hỗ trợ. Không dùng credential đã lộ trong chat.
- **Cá nhân:** dùng profile riêng và vùng `ap-southeast-1`, bật cảnh báo ngân sách. Budget mặc định 5 USD/tháng, ACTUAL >80%; đây là cảnh báo, không chặn chi tiêu. Không deploy bằng root.
- Trong Console **đúng region**, tạo hai SSM **SecureString**: `/facepass/gmail/username` = `<GMAIL_USERNAME>` và `/facepass/gmail/app_password` = `<GMAIL_APP_PASSWORD>`. Gmail/App Password phải do chủ tài khoản chuẩn bị; không đưa giá trị vào command line/Git. Metadata tồn tại chưa chứng minh quyền decrypt hay SMTP hoạt động.
- Chốt consent, người nhận mail demo, chính sách lưu/xóa và dữ liệu có đồng ý trước khi chạy thật.

Chạy từ gốc repo, thay placeholder trước khi chạy. Kiểm tra account trong cửa sổ riêng, không chia sẻ nguyên kết quả STS:

```powershell
$PROFILE = '<AWS_PROFILE>'
$REGION = 'us-east-1'
$STACK_NAME = '<STACK_NAME>'
$identity = aws sts get-caller-identity --profile "$PROFILE" --region "$REGION" --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Chưa đăng nhập AWS hợp lệ.' }
if ($identity.Account -ne '<AWS_ACCOUNT_ID>') { throw 'Sai tài khoản AWS.' }
if ($identity.Arn -like '*:root') { throw 'Không deploy bằng root.' }
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\preflight.ps1 -Profile "$PROFILE" -Region "$REGION"
if ($LASTEXITCODE -ne 0) { throw 'Preflight FAIL; dừng để xử lý.' }
```

[Preflight](scripts/preflight.ps1) kiểm Python đúng 3.12, tools/Docker/STS/SSM metadata/hygiene bằng profile và region truyền rõ. `-SkipAws` chỉ xác minh local, không phải AWS pass.

### 2. Build, rà changeset rồi triển khai

[Template gốc](backend/template.yaml) tạo Cognito, HTTP API/JWT/CORS/throttling, bốn bảng DynamoDB, hai bucket private, CloudFront/OAC/security headers, **năm Lambda**, Pillow layer, execution roles, năm log groups và budget có điều kiện. Collection Rekognition được tạo khi thêm lớp, không thuộc CloudFormation.

[Script Lab](scripts/prepare_lab_template.py) sinh template trong `backend/.aws-sam/` được Git ignore: các function dùng **LabRole có sẵn**, bỏ Policies sinh IAM role, budget mặc định tắt. `--hosting cloudfront` giữ năm function; `--hosting api-gateway` dùng sáu function và bỏ các resource CloudFront, giữ cả hai bucket private. Không sửa template gốc hoặc ghi account/role ARN vào mã nguồn. CloudFormation vẫn phải cấp quyền invoke cho S3/API; quyền tạo tài nguyên phải được kiểm bằng changeset/deploy thực tế.

[Script triển khai](scripts/deploy.ps1) yêu cầu working tree sạch; kiểm danh tính, preflight và LabRole; validate rồi build container Python 3.12/x86_64 bằng image ghim digest. Mặc định chỉ chuẩn bị changeset; có thể upload artifact tạo phí nhỏ, chưa tạo toàn bộ ứng dụng:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\deploy.ps1 -Target LearnerLab -Hosting ApiGateway -Profile "$PROFILE" -Region "$REGION" -StackName "$STACK_NAME" -Stage dev
```

Rà CloudFormation changeset trong đúng account/region: resource/IAM, thay thế hoặc xóa dữ liệu, tên stack/Stage, budget và các lỗi quyền. Không xóa log groups/dữ liệu để ép deploy. Chỉ thực thi sau khi rà:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\deploy.ps1 -Target LearnerLab -Hosting ApiGateway -Profile "$PROFILE" -Region "$REGION" -StackName "$STACK_NAME" -Stage dev -Execute
```

Tài khoản cá nhân dùng `-Target Personal -Region ap-southeast-1 -Stage prod -BudgetEmail '<BUDGET_ALERT_EMAIL>'`, trước hết cũng chạy không `-Execute`. Template dùng tên bucket theo AccountId/Stage nhưng không có region: cùng Stage ở hai vùng có thể trùng tên. SSM path không có Stage nên có thể dùng chung mail credential. Không dùng samconfig cũ để đoán môi trường.

Mặc định preflight vẫn bắt buộc hai SSM SecureString. Nếu chủ động triển khai hạ tầng trước khi có Gmail, truyền **`-AllowMissingMail`**: chỉ cho phép thiếu parameter và in trạng thái mail chưa cấu hình; vẫn dừng nếu sai kiểu SecureString, lỗi quyền SSM hoặc lỗi AWS khác. Không tạo giá trị mail giả. Nghiệm thu gửi/nhận thư phải hoàn tất riêng sau khi chủ Gmail cấu hình thông tin thật trực tiếp qua Console.

### 3. Frontend công khai, outputs và tài khoản giảng viên

Sau `-Execute`, script đọc outputs, đối chiếu `ReleaseCommit` với Git SHA; build frontend với mock=false, đúng API/client ID/region và transport batch; ghi `_release.json`, sync **chỉ frontend bucket**, đặt cache-control cho index/SW/manifest, invalidation và chờ CloudFront. Script in **Frontend URL** dạng HTTPS; đó mới là link mở web ngoài localhost.

Với `-Hosting ApiGateway`, URL lấy từ `FrontendUrl`, không gọi CloudFront. Script cập nhật stack thêm một lần với `FrontendOrigin` và CSP API origin đúng output vừa tạo trước khi upload frontend; dùng parameter để tránh vòng phụ thuộc API/Lambda/S3. Handler đặt header cache cho asset và metadata; không cần invalidation CDN. `FrontendUrl` thay thế `DistributionId`/`CloudFrontDomain` trong outputs của template Lab này. Quyền JWT ở route nghiệp vụ không bị tắt khi mở các route asset. Cơ chế override authorizer theo route và response Lambda HTTP API theo [AWS SAM](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-property-function-httpapifunctionauth.html) và [HTTP API Lambda integration](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html), kiểm tra 13/12/2026.

CORS của phương án API-hosted chỉ dùng một `FrontendOrigin`: localhost trong bootstrap, thay bằng URL HTTPS thực khi cập nhật. Không thêm localhost lần nữa vào cùng danh sách vì CloudFormation kiểm tra `AllowedOrigins` không được trùng. Backend cũng từ chối confirm nếu lượt scan còn queued/scanning hoặc đã scan_failed, trước mọi ghi điểm danh/gửi mail.

CloudFront chỉ phục vụ S3, **không proxy `/api`**. Script override `frontend/.env.production` đang là `/api` bằng `ApiUrl`; API client tự nối `/api`. Không thêm `/api` vào output. `_release.json` chỉ chứa SHA, API URL công khai và thời gian build, không có secret. `--delete` xóa object đích thừa: script kiểm hai bucket khác nhau, vẫn phải chọn đúng stack trước khi chạy.

| Output | Dùng vào việc gì |
| --- | --- |
| `ApiUrl` | Build frontend và smoke API. |
| `UserPoolId` | Tạo tài khoản giảng viên trong Cognito Console. |
| `UserPoolClientId` | Build đăng nhập Cognito, public client không có secret. |
| `FrontendBucketName` | Upload dist, tuyệt đối không dùng bucket ảnh. |
| `PhotoBucketName` | Kiểm purge/lifecycle và dọn ảnh. |
| `DistributionId`, `CloudFrontDomain` | Invalidation và link HTTPS thật. |
| `ReleaseCommit` | Đối chiếu nguồn backend với `_release.json` frontend. |

Thu hẹp `ApiConnectOrigin` về origin API cụ thể bằng cập nhật stack được rà soát, giữ nguyên parameter còn lại. Cognito Console tại **region vừa deploy** → `UserPoolId` → tạo `<TEACHER_EMAIL>`, chỉ đánh verified khi đã kiểm email. Gửi mật khẩu tạm qua kênh riêng; kiểm `NEW_PASSWORD_REQUIRED`, không bỏ qua challenge. Pool chặn tự sign-up.

**Chạy máy local với AWS dùng chung của nhóm:** `cd frontend` rồi `npm ci` và `npm run dev:aws`. `.env.aws` chứa cấu hình public của stack nhóm ở Singapore và transport `legacy-s3`: giới hạn **một ảnh/lượt**, đợi S3 worker cũ qua GET result, không gọi POST scan chưa có trên stack đó. Đây vẫn là localhost, không phải deploy công khai và không chứng minh backend mới đã lên AWS. Bản deploy bằng script dùng transport batch 1–4 ảnh, không đổi giao diện đã chốt. Xem [API client](frontend/src/services/api.ts), [scan modal](frontend/src/components/attendance/AttendanceScanModal.tsx).

### 4. Nghiệm thu đúng bản release

[Smoke script](scripts/smoke_aws.py) chỉ GET HTTPS, **14 phép kiểm**: web, headers, SW/manifest không bị SPA fallback, SHA/API khớp và năm GET không token trả 401. Script deploy chạy nó sau upload; báo cáo trong `backend/.aws-sam/aws-smoke.json` (ignored). Smoke pass chưa xác minh đăng nhập, owner isolation, mail hoặc độ chính xác nhận diện.

- Mở URL CloudFront bằng máy/điện thoại khác; đăng nhập/challenge/logout/reload đúng, hai giảng viên không đọc lớp nhau (403). Đối chiếu SHA frontend/backend và CloudFormation outputs.
- Kiểm JWT trên đủ **15 route** trong [template](backend/template.yaml), gồm GET result mới; không coi năm GET smoke là bao phủ tất cả method.
- Tạo lớp → thêm/import roster → consent → index đủ 2–3 mẫu; đối chiếu vector/purge, không chỉ nhìn thông báo UI. Kiểm ghi danh lỗi giữa batch và revoke.
- Scan đủ 1–4 ảnh → POST trả 202 → S3 manifest → queued/scanning/result → review đủ roster/cờ → confirm bằng ID server. Ảnh không mặt, mơ hồ/trùng và lỗi AWS không được tự kết luận vắng. Kiểm event trùng không chạy lại batch.
- Confirm/retry song song cùng payload không reset checkpoint; dùng recipient server. Xác minh pending/failed/sent/delivery_unknown, gửi lại riêng, Inbox/Spam thực tế và CSV. SMTP accept chưa đồng nghĩa nhận Inbox.
- Cài PWA/camera trên điện thoại; offline chỉ có tài nguyên tĩnh, API/ảnh không vào SW cache. Không dùng screenshot mock/CloudTrail SearchFacesByImage đơn lẻ làm bằng chứng toàn luồng.
- Thực nghiệm ảnh đánh giá khác ảnh ghi danh, so một/nhiều ảnh cùng điều kiện và ground truth độc lập; ghi số lượt, lỗi, accuracy theo đúng đơn vị, latency và chi phí thật. Hạng mục thiếu bằng chứng ghi **chưa xác minh**.

</details>

<a id="evaluation"></a>
## Đánh giá nhận diện và thực nghiệm

**Chưa đo trên lớp thật.** Không dùng số test, similarity hay số liệu mock làm accuracy. So sánh một ảnh/nhiều ảnh trên cùng người, điều kiện và ground truth; chốt tiêu chí nghiệm thu trước khi xem kết quả. Công cụ nhận diện theo từng mặt và công cụ điểm danh theo từng sinh viên/lượt có đơn vị đo khác nhau, không trộn số liệu.

<details>
<summary>Bộ chạy nghiệm thu qua ứng dụng và checklist buổi họp</summary>

[Bộ chuẩn bị](scripts/prepare_acceptance.py) chỉ tạo cấu trúc thư mục, manifest và **19 ca kiểm thử đều `NOT_RUN`**, không tạo ảnh, consent hay kết quả đạt. Workspace đã chuẩn bị trên máy nằm ở `evaluation-data/meeting/acceptance.json` và `evaluation-results/meeting/meeting-checklist.csv`; cả hai nằm ngoài Git. Để chuẩn bị trên máy khác, chạy từ gốc repo:

```powershell
py -3.12 scripts/prepare_acceptance.py
```

Lệnh không ghi đè workspace đã có. Nhóm thực hiện lần lượt:

1. Xin đồng ý của từng người trong ảnh, kể cả người chưa ghi danh dùng làm mẫu âm. Gán ID giả `S001`, `S002`; chụp riêng 2–3 JPEG/người vào `evaluation-data/meeting/enrollment/<ID>/`. Manifest ban đầu có ba ảnh/người; bỏ đường dẫn ảnh thứ ba của `S001` để kiểm trường hợp hai ảnh, giữ `S002` ba ảnh. Mỗi ảnh ghi danh đúng một người, tối đa 5 MiB và 20 megapixel.
2. Chụp ảnh lớp riêng vào `classroom/01.jpg`…; không dùng lại ảnh ghi danh. Giữ cùng người/điều kiện khi so một ảnh với 2–4 ảnh. Điền `expectedPresent` cho **từng** run trước khi xem AI: ví dụ `["S001"]`, hoặc `[]` nếu thực sự không có ai trong roster. Có thể thêm `expectedUnknownCount` là số lượt phát hiện mặt chưa ghi danh kỳ vọng trên toàn bộ ảnh; cùng một người lặp ở nhiều ảnh được đếm nhiều lần, đây không phải số người duy nhất. Không đưa tên/email/mã sinh viên thật vào manifest.
3. Chỉ đổi `consentConfirmed` thành `true` sau khi đã có đồng ý. Chạy kiểm đầu vào offline; bộ chạy kiểm toàn bộ JPEG, đường dẫn và hash chống trùng/rò rỉ ảnh ghi danh sang ảnh điểm danh trước khi mở phiên AWS:

```powershell
py -3.12 scripts/verify_aws_recognition.py --validate-only --data-dir evaluation-data/meeting
```

Manifest mặc định cố ý để consent `false` và ground truth chưa điền; lệnh phải từ chối cho tới khi nhóm hoàn tất đầu vào. Lượt kiểm chuẩn bị ngày 14/12 đã từ chối đúng vì chưa có consent; không gọi AWS.

4. Khởi động Learner Lab, lưu credential mới vào profile `default`, xác nhận tài khoản và chạy lại smoke ở mục kiểm thử. Sau đó chạy [nghiệm thu qua API ứng dụng](scripts/verify_aws_recognition.py):

```powershell
py -3.12 scripts/verify_aws_recognition.py --allow-aws --profile default --region us-east-1 --stack-name facepass-lab-dev --data-dir evaluation-data/meeting
```

Bộ chạy tạo user QA/lớp/roster riêng, thực hiện Cognito challenge, upload từng ảnh và gọi API enroll/scan/result thật; kiểm số mẫu đã index và purge ảnh ghi danh. Mặc định không confirm/gửi mail. Để thử thêm confirm, mail DEMO và kiểm BOM của CSV, dùng **hộp thư thử đã đồng ý**:

```powershell
py -3.12 scripts/verify_aws_recognition.py --allow-aws --profile default --region us-east-1 --stack-name facepass-lab-dev --data-dir evaluation-data/meeting --confirm --recipient '<EMAIL_TEST_OWNED>' --export-csv
```

Chỉ tự confirm khi dự đoán khớp ground truth, không có `uncertain` hay cờ cần duyệt. Trường hợp cần người duyệt được ghi rõ và bỏ qua confirm; phải thử thao tác review bằng UI riêng, không giả quyết định của giảng viên. `sent` vẫn cần người nhận kiểm Inbox/Spam. CSV chứa email không được lưu vào báo cáo.

5. Đọc `report.json`, `observations.csv` và journal trong thư mục mới `evaluation-results/app-acceptance-<ID>/`. Quan sát được lưu **trước review**; lỗi không biến thành vắng. `attempt_count` chỉ gồm lượt đã thực sự thử, `not_attempted_count` ghi lượt chưa chạy; `success_rate` dùng mẫu số lượt đã thử, `planned_completion_rate` dùng tổng lượt kế hoạch. Latency tính từ POST scan tới kết quả terminal, gồm polling, không gồm upload. Bộ chạy dùng một IdToken cho cả suite, chưa tự refresh; lượt dài vượt hạn token sẽ ghi lỗi HTTP thay vì giả kết quả, nên chia bộ thử lớn thành các suite ngắn. Bộ chạy cố dọn đúng tài nguyên QA của lượt; nếu `cleanup_pending`, phải đối soát job/mail đang chạy trước khi dọn hoặc thử lại; chưa có lệnh tự resume cleanup. Không xóa collection/lớp thật để làm sạch báo cáo.
6. Điền `observed`, `evidence`, `time`, trạng thái thực tế cho 19 ca trong checklist; lỗi/ca chưa chạy giữ nguyên và ghi lý do. Camera điện thoại, review tay, thu hồi consent, owner và PWA/offline cần bằng chứng riêng; runner không bao phủ toàn bộ checklist. Thu hồi sinh trắc hiện có qua `DELETE /api/classes/{classId}/students/{studentId}?biometricsOnly=true` của [students handler](backend/src/handlers/students_handler.py), không mặc định có nút UI riêng.

`workflowPassed` chỉ báo luồng kỹ thuật của lượt chạy; không phải điểm đồ án hay xác nhận accuracy đạt yêu cầu. Nhóm vẫn phải chốt ngưỡng, báo dữ liệu thật, kiểm review và nghiệm thu trên bản deploy. Không commit ảnh/manifest/báo cáo riêng tư.

</details>

<details>
<summary>Dataset, lệnh chạy và cách đọc chỉ số</summary>

Đề xuất ít nhất 10 người tự nguyện đã ghi danh, 5 người chưa ghi danh làm mẫu âm, 3 lượt mỗi điều kiện sáng/ngược sáng, gần/xa, chính diện/nghiêng, kính/khẩu trang. Đây là kế hoạch, không phải quy mô đã chạy; báo đúng số người/lượt thực tế. Ảnh đánh giá khác ảnh ghi danh. Người độc lập gắn ground truth trước xem dự đoán, đánh dấu mọi mặt kể cả mặt khó; ID giả, bbox chuẩn hóa 0..1. Dữ liệu thật lưu ngoài Git:

```text
evaluation-data/
  enrollment/S001/01.jpg
  enrollment/S001/02.jpg
  classroom/run01.jpg
  ground_truth.csv
```

```csv
photo,face_id,student_id,enrolled,Left,Top,Width,Height,lighting,distance,angle,glasses,mask
classroom/run01.jpg,f01,S001,true,0.1,0.1,0.2,0.3,normal,near,front,no,no
classroom/run01.jpg,f02,N001,false,0.5,0.1,0.2,0.3,normal,near,front,yes,no
```

Nhãn điều kiện phải theo allowlist của [script đánh giá](scripts/evaluate_recognition.py): lighting normal/low/backlit, distance near/medium/far, angle front/left/right/up/down, glasses và mask yes/no. Không ghi tên/email/ID thật vào JSON hay screenshot. CI kiểm tra không commit dataset/results hoặc env local.

Tự kiểm offline, không cần credential:

```powershell
New-Item -ItemType Directory -Path evaluation-results -Force
py -3.12 scripts/evaluate_recognition.py --mock --output evaluation-results/mock.json
py -3.12 scripts/evaluate_recognition.py --validate-only --data-dir evaluation-data --output evaluation-results/validation.json
```

Chỉ người vận hành tự chạy AWS sau khi có consent, ngân sách và profile riêng:

```powershell
py -3.12 scripts/evaluate_recognition.py --data-dir evaluation-data --allow-aws --profile facepass --region ap-southeast-1 --output evaluation-results/report.json
```

Đây là thực nghiệm Rekognition độc lập, không thay thế bộ nghiệm thu qua API ứng dụng ở trên. Chế độ thật kiểm JPEG/hash/split trước AWS, tạo collection tạm riêng và cố xóa trong finally; journal ghi collection/status/cleanup. Bị kill/cleanup lỗi phải đối soát đúng collection, không đụng collection production. Lỗi dịch vụ làm experiment thất bại, không tính thành dự đoán âm. **Chưa chạy thực nghiệm bằng ảnh người thật.**

| Đo theo mặt trước review | Cách tính |
| --- | --- |
| Ghép với ground truth | IoU ≥0.5, một-một; detector bỏ sót vẫn tính FN. |
| Precision / recall | TP đúng identity vượt ngưỡng; FP nhận sai/người chưa ghi danh; FN không nhận đúng người đã ghi danh. Sai identity tính cả FP và FN. |
| FAR / FRR | FAR: tỷ lệ mẫu âm có ground truth bị accept; detection không ghép được nhãn vẫn tính FP nếu accept nhưng không được pha loãng mẫu số FAR. FRR: người đã ghi danh không được accept; sai identity được ghi FP+FN, không gộp vào FRR của script. |
| Threshold sweep | 70–99 trên similarity đã lấy; không gọi AWS lại 30 lần. Mẫu số 0 trả null. |

Ngưỡng mặc định trong [recognition_config.py](backend/src/common/recognition_config.py): FACE_SEARCH=80, FACE_PRESENT=90, FACE_BRIGHTNESS=30, FACE_SHARPNESS=30. Chọn ngưỡng bằng validation, báo trên test độc lập. Dự toán theo số operation và giá vùng hiện hành: script có N DetectFaces + N IndexFaces cho N ảnh enrollment, M DetectFaces cho M ảnh lớp, K SearchFacesByImage cho K mặt detect; cộng vector storage/dịch vụ liên quan. Không điền USD khi chưa xác nhận khối lượng/đơn giá.

Đo nghiệp vụ **trước khi giảng viên sửa** bằng [công cụ attendance](backend/tools/evaluate_attendance.py), mỗi sinh viên/lượt một dòng: `run_id,student_id,scenario,photo_count,expected_status,predicted_status,latency_ms`. Ground truth present/absent; dự đoán có thêm uncertain. Mỗi run dùng chung điều kiện/số ảnh/latency; dữ liệu mẫu [observations.synthetic.csv](docs/examples/observations.synthetic.csv) chỉ kiểm công cụ:

```powershell
py -3.12 backend/tools/evaluate_attendance.py docs/examples/observations.synthetic.csv
py -3.12 backend/tools/evaluate_attendance.py '<OBSERVATIONS_CSV>' --output '<REPORT_JSON>'
```

Báo present precision/recall, false present/absent, confusion matrix, manual review rate, automatic coverage và accuracy trên phần tự động; trình bày accuracy cùng coverage. Median/p95 nearest-rank tính theo lượt, không nhân theo số sinh viên. Ghi riêng lượt lỗi và tỷ lệ quét thành công trên **tổng** lượt thử; công cụ CSV chỉ tính lượt có dự đoán. So sánh theo điều kiện/số ảnh, không bỏ lượt lỗi hay chỉ chọn ảnh đẹp. Ngưỡng nghiệm thu **cần nhóm xác nhận**.

</details>

<a id="privacy"></a>
## Bảo mật, consent và vòng đời dữ liệu

JWT authorizer + ownership bảo vệ API; CORS không thay phân quyền. Hai bucket private/SSE-S3/deny HTTP. Presigned POST JPEG 1 KB–5 MB, hạn 300 giây, key server ràng buộc; Lambda kiểm MIME/magic/decode và tối đa 20 triệu pixel. Token/challenge và ảnh review chỉ memory; reload không khôi phục review. CSP/HSTS/nosniff/DENY/no-referrer ở CloudFront; script chỉ self, style cho inline để hỗ trợ splash/React/Framer Motion. Nguồn: [template](backend/template.yaml), [images](backend/src/common/images.py), [auth](backend/src/common/auth.py), [AuthContext](frontend/src/context/AuthContext.tsx), [Workbox](frontend/vite.config.ts).

| Dữ liệu | Giữ và xóa trong mã hiện tại |
| --- | --- |
| Ảnh enrollment/attendance | Purge best effort trong finally; lifecycle mặc định 1 ngày, RawPhotoRetentionDays 1–7. Không hứa xóa tức thì/đúng 24 giờ. |
| Prefix results/ và multipart bỏ dở | Results mặc định 7 ngày, cấu hình 1–30; pipeline hiện không ghi mới vào prefix này. Multipart abort sau 1 ngày. |
| Session scan/draft/lỗi | TTL mặc định 1 ngày, TempSessionRetentionDays 1–7; đọc loại item hết hạn. Claim confirm bỏ TTL trước ghi attendance. Confirming bị ngắt cần đối soát. |
| Vector/face IDs/consent | Không TTL; mỗi batch 2–3 mẫu, tối đa 9 mẫu/hồ sơ. Thu hồi/xóa gọi DeleteFaces trước. |
| Roster, lịch sử đã chốt, audit | Roster tới khi chủ lớp xóa; lịch sử/audit chưa tự xóa theo hạn học vụ. Hạn giữ **cần nhóm/trường xác nhận**. |
| Ảnh review, JWT/challenge | Memory browser; clear state khi đóng/logout theo luồng, reload mất phiên. |
| Log Lambda | Retention mặc định 14 ngày, cấu hình trong template; logger bỏ exception message/PII. |
| CSV/hộp thư/dataset bên ngoài | Người vận hành quản lý theo chính sách riêng; app không tự xóa các bản sao này. |

Thêm/import sinh viên **không tạo consent**. Enrollment kiểm boolean true, timestamp có timezone và consentVersion; server ghi consentAt/consentClientAt/version/actor. Giảng viên xác nhận thay mặt sinh viên, checkbox không tự chứng minh căn cứ pháp lý. Giải thích mục đích, vùng xử lý, người truy cập, hạn giữ, cách rút lại và phương án điểm danh thủ công trước khi thu thập. Nguồn: [operations](backend/src/common/operations.py), [DynamoDB](backend/src/common/dynamodb.py), [enrollment UI](frontend/src/components/enrollment/FaceEnrollmentModal.tsx).

Thu hồi chỉ biometric qua `DELETE /api/classes/<CLASS_ID>/students/<STUDENT_ID>?biometricsOnly=true`, giữ roster để điểm danh thủ công; **chưa có nút riêng cho tùy chọn này**. DELETE không query xóa hồ sơ hiện tại sau DeleteFaces thành công; lỗi giữ hồ sơ để đối soát/thử lại. Không có endpoint xóa mọi lịch sử/CSV/mail; không báo “xóa toàn bộ” khi còn bản sao. Xem [students handler](backend/src/handlers/students_handler.py).

Nếu enrollment ở `processing/reconcile`, dừng retry mù; đối chiếu operation ID, pendingFaceIds/faceIds, ExternalImageId trong đúng collection và consent. Khôi phục liên kết hợp lệ hoặc dọn vector mồ côi bằng quy trình được duyệt trước mở khóa. Với mail `delivery_unknown`, đối soát Inbox/Spam/Sent trước xử lý checkpoint; không auto retry. Processing quá lease 120 giây có thể retry, nhưng crash sau SMTP accept/trước checkpoint vẫn có cửa sổ gửi trùng.

<details>
<summary>Mẫu consent tham khảo — phải hoàn thiện trước thu thập thật</summary>

Không phải tư vấn pháp lý. Phiếu có chữ ký/dữ liệu thật lưu ngoài Git; điền và được nhóm/trường duyệt trước sử dụng:

- Đơn vị thực hiện: ____________________
- Người phụ trách, liên hệ và cách yêu cầu rút lại/xóa: ____________________
- Mục đích: thử nghiệm nhận diện phục vụ điểm danh, không dùng cho mục đích khác.
- Dữ liệu: ảnh ghi danh/ảnh lớp, vector, ID giả, ground truth/điều kiện chụp và kết quả thử.
- Bên/nơi xử lý: AWS Rekognition Singapore; bên nhận khác và mọi thay đổi vùng phải thông báo, đồng ý riêng: ____________________
- Người được truy cập: ____________________
- Hạn xóa ảnh/vector/ground truth/bản sao; cách xử lý lịch sử cần giữ: ____________________
- Rủi ro đã giải thích: nhận sai/bỏ sót, giả mạo ảnh, xử lý cloud, truy cập trái phép; không hứa chính xác/bảo mật tuyệt đối.
- Tự nguyện; không đồng ý/rút lại được dùng điểm danh thủ công, không ảnh hưởng quyền lợi học tập.

Tôi đã hiểu mục đích, dữ liệu, hạn giữ, người truy cập và cách rút lại; đồng ý tham gia: ☐ Có ☐ Không.

Mã người tham gia: __________ Ngày: __________ Chữ ký: __________

Người giải thích: __________ Chữ ký: __________

Phiếu **không** cấp quyền công khai ảnh nhận diện được; báo cáo dùng tổng hợp/giả lập. Người chưa đủ tuổi/không tự quyết định: dừng thu thập, xác nhận thủ tục với trường/người phụ trách; không dùng checkbox giảng viên thay căn cứ còn thiếu.

</details>

Căn cứ xử lý, nghĩa vụ xuyên biên giới và thời hạn học vụ cần nhà trường/người có chuyên môn xác nhận. [Nghị định 13/2023](https://chinhphu.vn/default.aspx?docid=207759&pageid=27160) và [Luật 91/2025/QH15](https://congbao.chinhphu.vn/van-ban/luat-so-91-2025-qh15-45578/57730.htm) được tham khảo trực tiếp từ hai nguồn chính thức nêu trên (kiểm tra ngày 07/12/2026); không coi một văn bản/checkbox là toàn bộ nghĩa vụ hoặc chứng nhận tuân thủ. Báo lỗi bảo mật theo [SECURITY.md](SECURITY.md).

<a id="risks"></a>
## Giới hạn và rủi ro còn lại

| Rủi ro | Cơ chế hiện có và giới hạn |
| --- | --- |
| Ảnh in/màn hình, điểm danh hộ | Quality/cờ trùng mặt/review giúp phát hiện nghi vấn; **chưa có liveness/GPS enforcement**, không chứng minh hiện diện vật lý. |
| Ghi danh mạo danh/race | Kiểm một mặt/chất lượng và search trùng trước index; không kiểm giấy tờ tự động, không có giao dịch xuyên Rekognition/DynamoDB cho hai hồ sơ đăng ký đồng thời. |
| Replay upload | Key/expiry/lock/digest; URL còn hạn có thể ghi lại cùng key, digest key không phải hash bytes ảnh. |
| Token, ảnh và audit | Memory/private bucket/headers giảm rủi ro; XSS vẫn có thể đọc memory, quyền sửa bảng vẫn có thể sửa audit. Chưa pentest hay đo spoof attack. |
| Quy mô/DoS/chi phí | Tối đa 4 ảnh, tổng 60 mặt detect kể cả trùng người, kết quả 300 KB; HTTP Lambda 25 giây, worker S3 120 giây. Có manifest/job S3, chưa có SQS/DLQ/benchmark tải hay tự thu hồi scan lease; budget chỉ cảnh báo. |
| Mail và thao tác bị ngắt | Có khóa/checkpoint; delivery_unknown cần đối soát. Không exactly-once cho SMTP, không worker tự sửa mọi session mắc kẹt. |
| Xóa/lưu giữ | Purge/lifecycle/TTL có độ trễ và có thể lỗi; lịch sử/CSV/hộp thư cần quy trình riêng. |
| Deploy và supply chain | Thu hẹp CSP API origin, xử lý log group có sẵn; theo dõi 4 advisory npm moderate, không force-update major chỉ để bỏ cảnh báo. CI `0fb5199` đã xanh 4/4 job; Lab có bằng chứng ngày 13/12 nhưng kết nối ngày 14/12 cần kiểm tra lại, chưa benchmark tải/chi phí hoặc nghiệm thu ảnh lớp thật. |

**Lộ trình Liveness, chưa triển khai:** selfie video một người qua Amplify/session backend, không áp trực tiếp ảnh nhóm. Theo [AWS Face Liveness FAQ](https://docs.aws.amazon.com/rekognition/latest/dg/face-liveness-faq.html) (kiểm tra ngày 08/12/2026), danh sách vùng hỗ trợ chưa liệt kê Singapore; phải kiểm tra lại vùng hỗ trợ trước thiết kế. Nếu dùng vùng khác cần consent riêng, đo latency/chi phí, binding user/session, TTL/replay và bucket audit cùng vùng phù hợp. Xem [FAQ](https://docs.aws.amazon.com/rekognition/latest/dg/face-liveness-faq.html) và [luồng AWS](https://docs.aws.amazon.com/rekognition/latest/dg/face-liveness.html). Chưa thêm code/dependency Liveness.

<a id="troubleshooting"></a>
## Xử lý lỗi

<details>
<summary>Tra cứu lỗi thường gặp và lệnh xem logs</summary>

| Hiện tượng | Kiểm tra và hướng xử lý |
| --- | --- |
| Python/Pillow không import | Đúng artifact/commit, Python 3.12, wheel Linux x86_64 và layer; không dùng package Windows. |
| `/api` trả HTML | CloudFront không có API proxy; kiểm VITE_API_URL khi build, dùng ApiUrl output. |
| Login gọi `/auth/login` rồi 404 | Thiếu VITE_COGNITO_CLIENT_ID; template không có route auth fallback. |
| 401 / 403 | 401: token/issuer/audience/vùng; 403: ownership/prefix. Đăng nhập lại khi hết phiên, không cố định tuổi token theo phỏng đoán. |
| CORS hoặc upload 403/415 | Origin, vùng, POST chưa quá 300 giây, JPEG 1 KB–5 MB; FormData fields trước file, MIME/magic đúng. |
| AccessDenied / thiếu collection | Xem quyền đúng function và collection đúng lớp/account/region; không lấy LabRole từ sandbox. |
| SSM/SMTP 535 | Tên/vùng/giải mã SSM, App Password, STARTTLS. Credential được cache ở container đang ấm; cập nhật SSM chưa chắc có hiệu lực ngay. |
| Scan 503, ảnh không mặt hoặc quá giới hạn | Đọc mã lỗi/request ID, xử lý nguyên nhân/chia nhóm. Bản hiện tại propagate lỗi AWS; không biến thành mọi người vắng hoặc gửi mail từ kết quả dở. |
| 409 / enrollment đang processing/reconcile | Có thể xung đột mặt/operation/khóa; đối soát đúng thao tác trước retry, không mở khóa mù. |
| 429 / timeout | Throttle 10/20, batch 4 ảnh/60 mặt, HTTP 25 giây/worker 120 giây, poll frontend tối đa 150 giây. Kiểm trạng thái trước khi tạo lượt mới, không confirm liên tục. |
| Mail pending/failed/delivery_unknown | Điểm danh đã chốt không đồng nghĩa mail thành công; retry riêng pending/failed, unknown cần đối soát. |
| Dashboard/lịch sử lỗi | Xem Network/API/logs và Thử lại; không coi lỗi là danh sách rỗng/số 0 thật. |
| BucketAlreadyExists / log group AlreadyExists | Kiểm AccountId/Stage/region/stack cũ; adopt/import phù hợp, không xóa tài nguyên chưa rõ chủ sở hữu. |
| Budget/preflight FAIL | Xem profile/region, CloudFormation events và quyền Billing/IAM/SCP; Learner Lab dùng LabRole có sẵn và tắt budget của stack. Không bỏ kiểm tra hoặc dùng SkipAws để kết luận AWS pass. |
| SW/manifest 200 nhưng là HTML | Kiểm artifact upload, MIME, SPA fallback và invalidation; thử PWA thật trên HTTPS. |

Từ `backend/`, mỗi lệnh tail là một phiên riêng; chỉ chia sẻ log đã che dữ liệu nhạy cảm. Logger giữ event/type/awsErrorCode/awsOperation/origin/requestId, không dùng exception message để chứa secret/PII:

```powershell
sam logs -n ClassesFunction --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --tail
sam logs -n StudentsFunction --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --tail
sam logs -n EnrollmentFunction --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --tail
sam logs -n AttendanceFunction --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --tail
```

</details>

<a id="cleanup"></a>
## Dọn tài nguyên AWS khi kết thúc

<details>
<summary>Teardown có chủ đích — chỉ thực hiện sau khi xác nhận hết nhu cầu dữ liệu/demo</summary>

Xóa không hoàn tác. Nạp lại profile/region/stack outputs ở mục deploy nếu mở PowerShell mới; xác minh đúng account/stack trước mọi thao tác. Ghi inventory collectionId trong bảng lớp trước khi xóa bảng; collection do handler tạo không tự bị sam delete xóa.

```powershell
aws rekognition list-collections --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws s3api get-bucket-versioning --bucket "$FRONTEND_BUCKET" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws s3api get-bucket-versioning --bucket "$PHOTO_BUCKET" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws rekognition delete-collection --collection-id '<APP_COLLECTION_ID>' --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

Lặp delete chỉ cho từng collection đã xác nhận thuộc đợt demo, không xóa toàn account theo prefix. Sau khi kiểm đúng hai bucket, nếu chưa từng bật versioning:

```powershell
aws s3 rm "s3://$FRONTEND_BUCKET/" --recursive --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws s3 rm "s3://$PHOTO_BUCKET/" --recursive --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

Nếu từng bật versioning, rm chưa xóa hết versions/delete markers; dùng S3 Console Empty cho đúng bucket và kiểm sạch mọi phiên bản. Từ `backend/` chạy xóa stack, giữ xác nhận tương tác:

```powershell
sam delete --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws cloudformation describe-stacks --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

Mong đợi stack không còn; DELETE_FAILED phải đọc events/xử lý đúng resource. Kiểm tra log groups, layer versions retained, artifact SAM, budget thủ công và các tài nguyên ngoài stack. Không xóa bucket SAM dùng chung hay default KMS key.

Chỉ xóa hai SSM parameter khi không còn Stage/app nào dùng chung rồi thu hồi Gmail App Password:

```powershell
aws ssm delete-parameter --name '/facepass/gmail/username' --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws ssm delete-parameter --name '/facepass/gmail/app_password' --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws logs describe-log-groups --log-group-name-prefix '/aws/lambda/facepass-' --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

Quản lý/xóa dataset, CSV, thư và credential dành riêng cho demo theo chính sách. Xem lại Billing sau khi cập nhật, không hứa chi phí về 0 ngay khi xóa stack. Mọi kết quả teardown trên account thật **chưa xác minh**.

</details>

<a id="qa"></a>
## Câu hỏi bảo vệ đồ án

<details>
<summary>20 câu hỏi và đáp án ngắn</summary>

| # | Câu hỏi | Trả lời và căn cứ |
| --- | --- | --- |
| 1 | Vì sao serverless? | Giảm quản trị máy chủ; cold start/quota/chi phí thật cần đo. [Template](backend/template.yaml). |
| 2 | Runtime có tái lập không? | Python 3.12/x86_64, requirements pin, cold-import bốn handler và CI đúng Python; artifact deploy cần Linux. [Import test](backend/tests/test_handlers_import.py). |
| 3 | CI đã xanh chưa? | Có: commit `0fb5199` xanh cả 4 job ngày 14/12; các commit sau cần đối chiếu lại SHA, không suy từ badge của master. [CI đã xác minh](https://github.com/24133009-ops/facepass-pwa/actions/runs/49240145532), [workflow](.github/workflows/ci.yml). |
| 4 | Ai tạo giảng viên? | Admin Cognito, public client không secret, có challenge đổi mật khẩu. [API client](frontend/src/services/api.ts). |
| 5 | Tách quyền giảng viên ra sao? | JWT authorizer + kiểm chủ lớp tại handler, CORS không thay auth. [Auth](backend/src/common/auth.py). |
| 6 | Token lưu đâu? | React memory, reload/logout mất phiên; vẫn phải chống XSS. [Context](frontend/src/context/AuthContext.tsx). |
| 7 | CloudFront proxy API chưa? | Chưa; build dùng ApiUrl trực tiếp, không dùng mặc định /api. [Template](backend/template.yaml). |
| 8 | Bảo vệ upload thế nào? | POST có key/size/type/expiry, private bucket; Lambda kiểm bytes/pixels. [Images](backend/src/common/images.py). |
| 9 | Consent có sẵn khi import? | Không; enrollment ghi receipt/version/time/actor. Căn cứ và thủ tục thật **cần nhóm xác nhận**. [Operations](backend/src/common/operations.py). |
| 10 | Đa ảnh đã làm thật? | Upload/index đủ mẫu, scan/gộp nhiều ảnh; lợi ích độ chính xác chưa đo. [Enrollment](backend/src/handlers/enrollment_handler.py), [attendance](backend/src/common/attendance.py). |
| 11 | Lỗi giữa batch enrollment? | Rollback vector mới biết được, giữ vector cũ; kết quả chưa rõ phải reconcile. [Handler](backend/src/handlers/enrollment_handler.py). |
| 12 | Vì sao crop từng mặt? | SearchFacesByImage tìm mặt lớn nhất; detect/crop rồi search riêng. [Rekognition](backend/src/common/rekognition.py). |
| 13 | Similarity 90 là accuracy 90%? | Không; cần ground truth độc lập, báo precision/recall/FAR/FRR. [Đánh giá](scripts/evaluate_recognition.py). |
| 14 | AWS lỗi thành vắng không? | Lỗi được propagate, ảnh không mặt bị từ chối; không chốt danh sách từ scan lỗi. [Attendance](backend/src/common/attendance.py). |
| 15 | Client giả email/confirm? | Phải đủ roster/hết uncertain/đúng digest; tên/email/actor dùng server. [Attendance](backend/src/common/attendance.py). |
| 16 | Mail exactly-once? | Không; checkpoint/retry giảm trùng, unknown cần đối soát, sent chỉ SMTP accept. [Mailer](backend/src/common/mailer.py). |
| 17 | Xóa hồ sơ là xóa hết? | Không; vector/hồ sơ hiện tại có xóa, lịch sử/CSV/mail cần quy trình riêng. [Students](backend/src/handlers/students_handler.py). |
| 18 | Có chống ảnh chụp lại không? | Chưa có liveness/GPS enforcement; cờ/review không chứng minh hiện diện vật lý. [Rekognition](backend/src/common/rekognition.py). |
| 19 | Budget/sam delete giải quyết hết phí? | Budget chỉ cảnh báo; collection, bucket dữ liệu, layer/artifact/SSM còn sót phải kiểm. [Template](backend/template.yaml). |
| 20 | Chứng minh hiệu quả bằng gì? | Demo AWS trọn luồng + thực nghiệm độc lập, so một/nhiều ảnh, báo lỗi/coverage/latency/chi phí. Quy mô/ngưỡng nghiệm thu **cần nhóm xác nhận**. [Công cụ CSV](backend/tools/evaluate_attendance.py). |

</details>

<a id="sources"></a>
## Nguồn và giấy phép

Đối chiếu trực tiếp [AWS DetectFaces API](https://docs.aws.amazon.com/rekognition/latest/APIReference/API_DetectFaces.html) và [AWS Face Liveness FAQ](https://docs.aws.amazon.com/rekognition/latest/dg/face-liveness-faq.html), kiểm tra ngày 08/12/2026; phiên bản/trạng thái dịch vụ có thể đổi, phải tra lại trước triển khai:

- [AWS DetectFaces](https://docs.aws.amazon.com/rekognition/latest/APIReference/API_DetectFaces.html), [Rekognition pricing](https://aws.amazon.com/rekognition/pricing/), [DynamoDB TTL](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/ttl-expired-items.html), [CloudFront response headers](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/understanding-response-headers-policies.html).
- [Node distributions](https://nodejs.org/dist/index.json), [Pillow 13.0.0 release notes](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html), [Gitleaks releases](https://github.com/gitleaks/gitleaks/releases), [checkout releases](https://github.com/actions/checkout/releases), [setup-node releases](https://github.com/actions/setup-node/releases), [setup-python releases](https://github.com/actions/setup-python/releases). CI pin action SHA và kiểm checksum Gitleaks; không suy bản local luôn là mới nhất.

Giấy phép mã nguồn [MIT](LICENSE); chủ sở hữu cần điền tên trong LICENSE trước phát hành công khai. Giấy phép không cấp quyền sử dụng ảnh/dữ liệu người tham gia hoặc credential. [SECURITY.md](SECURITY.md) giữ riêng theo quy ước GitHub để báo lỗi bảo mật; nội dung kỹ thuật chung ở README này.
