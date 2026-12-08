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
    API --> Lambda[4 Lambda Python 3.12 / x86_64]
    Browser -->|Presigned POST JPEG| Photos[S3 ảnh tạm private]
    Lambda --> Photos
    Lambda --> Rek[Rekognition collection theo lớp]
    Lambda --> DB[(DynamoDB: Classes / Students / Attendance / Sessions)]
    Lambda --> SSM[SSM SecureString]
    Lambda --> Mail[Gmail SMTP / STARTTLS]
```

CloudFront hiện chỉ phục vụ S3, **không proxy `/api`**. Build production phải đặt `VITE_API_URL` bằng output `ApiUrl` và cấu hình Cognito client ID. Nguồn: [template SAM](backend/template.yaml), [API client](frontend/src/services/api.ts).

**Ghi danh:** xác minh chủ lớp, sinh viên và consent → cấp POST riêng cho từng ảnh → upload đủ 2–3 ảnh → khóa hồ sơ → kiểm đúng một mặt/chất lượng → index từng ảnh → lưu face IDs/receipt → purge ảnh best effort trong `finally`. Lỗi rõ kết quả rollback các vector mới đã biết; lỗi chưa rõ kết quả giữ trạng thái `processing/reconcile` để đối soát, không index lặp mù. Xem [enrollment handler](backend/src/handlers/enrollment_handler.py), [Rekognition](backend/src/common/rekognition.py), [operations](backend/src/common/operations.py).

```mermaid
flowchart TD
    Upload[Upload 1–4 ảnh] --> Detect[DetectFaces / crop thêm 20% / search]
    Detect -->|AWS lỗi hoặc ảnh không có mặt| Fail[Báo lỗi, không kết luận vắng]
    Detect --> Merge[Gộp identity / đánh dấu nghi vấn]
    Merge --> Review[Giảng viên duyệt ảnh / quyết định present hoặc absent]
    Review -->|Đủ roster / hết uncertain / đã duyệt cờ| Confirm[Khóa digest / audit / lưu attendance]
    Confirm --> Mail[Gửi mail có checkpoint]
    Mail --> History[Lịch sử / retry pending hoặc failed / CSV]
```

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

Kết quả được ghi nhận trong đợt hardening **07/12/2026**, không phải mọi lần sửa tài liệu đều chạy lại toàn bộ:

| Hạng mục | Kết quả local đã ghi nhận |
| --- | --- |
| Backend, Python 3.12.10 Windows x64 | 129 pytest tests pass, 10 subtests; coverage 79%. |
| Frontend, Node 24.17.0 | 16 Vitest tests; lint/typecheck/build pass. |
| Playwright | 3 E2E pass: CSP trên bản build, luồng mock trọn vẹn, API/ảnh không cache khi offline. |
| Hạ tầng/chất lượng | SAM validate --lint, cfn-lint, Ruff, pip check pass. |
| Security | Gitleaks lịch sử Git pass; pip-audit không thấy lỗ hổng đã biết; npm audit gate high pass, còn 4 advisory moderate trong Workbox/glob/minimatch. |

CI GitHub trên commit cuối, deploy AWS bản hardening, headers thực tế, accuracy, latency và chi phí **chưa xác minh**. Badge chỉ phản ánh workflow từ xa sau push. Các test backend cũ vẫn được giữ; các job backend/frontend/infra/security nằm chung trong [ci.yml](.github/workflows/ci.yml).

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
.\.venv\Scripts\python.exe -m cfnlint backend/template.yaml
.\.venv\Scripts\python.exe scripts/check_evaluation_files.py
.\.venv\Scripts\python.exe scripts/check_docs_links.py
```

Dùng các lệnh riêng ở trên hoặc workflow CI để kiểm tra đúng Python 3.12. Windows có thể khóa dist/cache: dùng thư mục build mới; Playwright đã tạo output riêng mỗi lượt. Khi không tải được Chromium, có thể đặt `PLAYWRIGHT_EXECUTABLE_PATH` tới Chrome tương thích đã cài; dùng profile tạm.

</details>

<a id="deployment"></a>
## Deploy AWS cá nhân — ap-southeast-1

<details>
<summary>Runbook deploy và checklist nghiệm thu AWS</summary>

Đây là hướng dẫn cho người vận hành, **không phải biên bản đã deploy**. Dùng placeholder riêng, không commit secret/output tài khoản. Các lệnh AWS bên dưới có thể tạo phí hoặc thay đổi tài nguyên; không được chạy trong tác vụ gộp tài liệu này.

<details>
<summary>1. Chuẩn bị, đăng nhập, budget và SSM</summary>

- Cần AWS CLI, SAM CLI, Docker đang chạy, Node/npm; Python/Pillow phải build cho Linux x86_64. Chỉ phát hành sau khi CI Linux xanh trên commit cuối.
- Template tạo Cognito, HTTP API/JWT/CORS/throttling 10 req/s burst 20, bốn bảng DynamoDB, hai bucket private, CloudFront/OAC/headers, bốn Lambda và Pillow layer, execution roles, log groups, budget. Collection Rekognition do handler tạo khi thêm lớp, không phải resource CloudFormation.
- Dùng danh tính deploy riêng được cấp quyền, MFA/SSO/phiên ngắn; không root. AdministratorAccess không phải yêu cầu runtime. Kiểm tra Billing/Budgets trước deploy: mặc định template 5 USD/tháng, cảnh báo ACTUAL >80%; **không phải trần chi tiêu**.
- Gmail riêng và App Password phải chuẩn bị ngoài template. Tạo hai **SSM SecureString** bằng Console tại Singapore: `/facepass/gmail/username` = `<GMAIL_USERNAME>`, `/facepass/gmail/app_password` = `<GMAIL_APP_PASSWORD>`. Kiểm tra quyền KMS/decrypt; không đưa giá trị vào command line/Git.
- Duyệt consent, thời hạn giữ lịch sử, người xử lý xóa/đối soát và dữ liệu demo trước thu thập thật.

Chạy từ gốc repo. Nếu dùng IAM Identity Center, cấu hình profile SSO trước rồi đăng nhập:

```powershell
$env:AWS_PROFILE = '<AWS_PROFILE>'
$env:AWS_REGION = 'ap-southeast-1'
$env:AWS_DEFAULT_REGION = 'ap-southeast-1'
aws sso login --profile "$env:AWS_PROFILE"
$identity = aws sts get-caller-identity --profile "$env:AWS_PROFILE" --region ap-southeast-1 --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Không xác minh được danh tính AWS.' }
if ($identity.Account -ne '<AWS_ACCOUNT_ID>') { throw 'Sai tài khoản AWS.' }
if ($identity.Arn -like '*:root') { throw 'Không deploy bằng root.' }
aws configure get region --profile "$env:AWS_PROFILE"
aws ssm describe-parameters --profile "$env:AWS_PROFILE" --region ap-southeast-1 --parameter-filters 'Key=Name,Option=BeginsWith,Values=/facepass/gmail/' --query 'Parameters[].{Name:Name,Type:Type}' --output table
```

Nếu account không dùng SSO, chọn cách đăng nhập đã được quản trị duyệt: `aws login --profile <AWS_PROFILE>` khi CLI hỗ trợ, hoặc cấu hình profile tương tác. Khả năng hỗ trợ trên máy deploy **chưa xác minh**; không ghi access key/root key vào tài liệu. Không chia sẻ nguyên `$identity`.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\preflight.ps1
if ($LASTEXITCODE -ne 0) { throw 'Preflight FAIL; dừng để xử lý.' }
```

[Preflight](scripts/preflight.ps1) kiểm tools/Docker/STS/region/SSM metadata/hygiene, chưa chứng minh Lambda/SMTP/CORS. Script có điểm cần đối chiếu khi truyền `profileArg` vào kiểm region; không bỏ FAIL hoặc dùng SkipAws để kết luận AWS pass. Che ARN trong output trước chia sẻ.

</details>

<details>
<summary>2. Build backend, deploy và lấy outputs</summary>

Không dùng mặc định lab trong samconfig cũ (`us-east-1/dev`, LabRole). Template cá nhân dùng Policies để SAM tạo execution roles; vùng do người deploy chọn. Bucket có AccountId/Stage nhưng không có region; cùng Stage ở nhiều vùng có thể trùng tên. SSM path không có Stage nên có thể dùng chung credential. So với sandbox chỉ xem Git, không merge: `git diff 073e76b -- backend/template.yaml`.

Nếu nâng stack cũ có log group tự tạo cùng tên, kiểm tra/import/adopt theo quy trình được duyệt trước deploy; không xóa logs để ép thành công. Nguồn: [template](backend/template.yaml).

```powershell
$STACK_NAME = '<STACK_NAME>'
$STAGE = 'prod'
$BUDGET_EMAIL = '<BUDGET_ALERT_EMAIL>'
$BUDGET_USD = '<BUDGET_LIMIT_USD>'
Set-Location backend
sam validate --lint --template-file .\template.yaml --region ap-southeast-1 --profile "$env:AWS_PROFILE"
if ($LASTEXITCODE -ne 0) { throw 'SAM validate thất bại.' }
sam build --use-container --template-file .\template.yaml
if ($LASTEXITCODE -ne 0) { throw 'Build thất bại; không deploy artifact cũ.' }
sam deploy --guided --config-env personal --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --capabilities CAPABILITY_IAM --parameter-overrides "Stage=$STAGE" "AlertNotificationEmail=$BUDGET_EMAIL" "BudgetLimitUSD=$BUDGET_USD"
if ($LASTEXITCODE -ne 0) { throw 'Deploy chưa thành công; đọc CloudFormation events.' }
$stackDescription = aws cloudformation describe-stacks --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Không đọc được stack outputs.' }
$outputs = $stackDescription.Stacks[0].Outputs
$API_URL = ($outputs | Where-Object OutputKey -eq 'ApiUrl').OutputValue
$USER_POOL_ID = ($outputs | Where-Object OutputKey -eq 'UserPoolId').OutputValue
$CLIENT_ID = ($outputs | Where-Object OutputKey -eq 'UserPoolClientId').OutputValue
$FRONTEND_BUCKET = ($outputs | Where-Object OutputKey -eq 'FrontendBucketName').OutputValue
$DISTRIBUTION_ID = ($outputs | Where-Object OutputKey -eq 'DistributionId').OutputValue
$CLOUDFRONT_DOMAIN = ($outputs | Where-Object OutputKey -eq 'CloudFrontDomain').OutputValue
$PHOTO_BUCKET = ($outputs | Where-Object OutputKey -eq 'PhotoBucketName').OutputValue
```

Rà changeset, IAM, region/Stage/email/budget; giữ rollback bật. Kiểm tra đủ bảy output đúng account/stack: API URL để build/smoke test; UserPoolId để tạo giảng viên; client ID để build auth; hai bucket để upload/kiểm purge/cleanup; DistributionId để invalidation; CloudFrontDomain để truy cập HTTPS.

Sau deploy đầu, thu hẹp parameter `ApiConnectOrigin` về origin API cụ thể bằng một lần cập nhật stack được rà soát, giữ nguyên các parameter khác. Mặc định hiện còn wildcard endpoint API Gateway Singapore.

</details>

<details>
<summary>3. Đưa frontend lên S3/CloudFront và tạo giảng viên</summary>

`frontend/.env.production` vẫn mặc định `/api`; phải override trong phiên build, không nối `/api` thêm vào `ApiUrl` vì API client tự nối. Không có client ID sẽ rơi vào auth fallback không có route production.

```powershell
if ([string]::IsNullOrWhiteSpace($API_URL)) { throw 'Thiếu ApiUrl.' }
if ([string]::IsNullOrWhiteSpace($CLIENT_ID)) { throw 'Thiếu Cognito client ID.' }
if ([string]::IsNullOrWhiteSpace($FRONTEND_BUCKET)) { throw 'Thiếu frontend bucket.' }
if ($FRONTEND_BUCKET -eq $PHOTO_BUCKET) { throw 'Không upload dist vào bucket ảnh.' }
Set-Location ../frontend
$env:VITE_USE_MOCK = 'false'
$env:VITE_API_URL = $API_URL
$env:VITE_COGNITO_REGION = 'ap-southeast-1'
$env:VITE_COGNITO_CLIENT_ID = $CLIENT_ID
npm ci
if ($LASTEXITCODE -ne 0) { throw 'npm ci thất bại.' }
npm run build
if ($LASTEXITCODE -ne 0) { throw 'Build thất bại; không upload dist cũ.' }
Get-ChildItem -LiteralPath .\dist -File
aws s3 sync .\dist\ "s3://$FRONTEND_BUCKET/" --delete --region ap-southeast-1 --profile "$env:AWS_PROFILE"
if ($LASTEXITCODE -ne 0) { throw 'Upload frontend thất bại.' }
aws s3 cp .\dist\index.html "s3://$FRONTEND_BUCKET/index.html" --content-type "text/html; charset=utf-8" --cache-control "no-cache" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
if ($LASTEXITCODE -ne 0) { throw 'Upload index thất bại.' }
aws s3 cp .\dist\sw.js "s3://$FRONTEND_BUCKET/sw.js" --content-type "application/javascript" --cache-control "no-cache" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
if ($LASTEXITCODE -ne 0) { throw 'Upload service worker thất bại.' }
aws s3 cp .\dist\manifest.webmanifest "s3://$FRONTEND_BUCKET/manifest.webmanifest" --content-type "application/manifest+json" --cache-control "no-cache" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
if ($LASTEXITCODE -ne 0) { throw 'Upload manifest thất bại.' }
aws cloudfront create-invalidation --distribution-id "$DISTRIBUTION_ID" --paths "/*" --profile "$env:AWS_PROFILE"
if ($LASTEXITCODE -ne 0) { throw 'Invalidation thất bại.' }
aws cloudfront wait distribution-deployed --id "$DISTRIBUTION_ID" --profile "$env:AWS_PROFILE"
curl.exe --head "https://$CLOUDFRONT_DOMAIN/"
curl.exe --head "https://$CLOUDFRONT_DOMAIN/sw.js"
curl.exe --head "https://$CLOUDFRONT_DOMAIN/manifest.webmanifest"
```

`--delete` xóa object đích không còn trong dist: kiểm đúng bucket trước chạy. Đối chiếu tên file với artifact vừa build; response 200 nhưng sw/manifest là HTML có thể là SPA fallback do thiếu file, không phải PWA thành công.

Cognito Console tại Singapore → UserPoolId từ output → tạo giảng viên `<TEACHER_EMAIL>`, chỉ xác nhận verified khi đã kiểm email. Gửi mật khẩu tạm qua kênh riêng; PWA phải hoàn tất `NEW_PASSWORD_REQUIRED`. Pool chặn tự sign-up; public app client không có secret. Không dùng CLI đặt permanent password để bỏ qua kiểm thử challenge.

</details>

<details>
<summary>4. Checklist nghiệm thu AWS</summary>

- Đúng URL HTTPS, CSP/HSTS/nosniff/chống iframe; CORS chỉ cho origin dự kiến. Đăng nhập/challenge/logout/reload đúng, hai giảng viên không truy cập lớp nhau (403).
- Không token phải trả 401 ở đủ **14 route** của [template](backend/template.yaml): GET/POST `/api/classes`; GET `/api/classes/{classId}`; GET/POST `.../students`; DELETE `.../students/{studentId}`; GET `.../students/{studentId}/enrollment-url`; POST `.../students/{studentId}/enroll`; GET `.../attendance/upload-url`; POST `.../attendance/scan`; POST `.../attendance/{sessionId}/confirm`; POST `.../attendance/{sessionId}/retry-email`; GET `.../attendance/sessions`; GET `.../attendance/{sessionId}/export`.
- Tạo lớp → thêm/import roster → consent → index đủ 2–3 mẫu; kiểm số vector và purge/lifecycle, không chỉ nhìn thông báo UI.
- Quét 1–4 ảnh có consent; thử ảnh không mặt, người chưa có mẫu, mặt mơ hồ/trùng và lỗi AWS: không kết luận vắng khi dịch vụ lỗi. Dùng sessionId từ **kết quả scan** để confirm, không dùng ID upload tạm.
- Review đủ roster/cờ; confirm song song/retry cùng payload không reset checkpoint; tên/email người nhận lấy server. Kiểm pending/failed/sent/delivery_unknown, Inbox/Spam thực tế, retry mail riêng và CSV.
- Cài PWA trên điện thoại, camera/đổi camera/đóng mở, sidebar/chuyển trang, offline chỉ xem tài nguyên tĩnh; API và ảnh không bị SW cache. Thử thu hồi biometric vẫn giữ roster để điểm danh thủ công.
- Ghi bằng chứng đã che dữ liệu nhạy cảm, request ID, phiên bản deploy và chi phí; thiếu bước nào đánh dấu **chưa xác minh**, không lấy CloudTrail SearchFacesByImage đơn lẻ làm bằng chứng toàn luồng.

</details>

</details>

<a id="evaluation"></a>
## Đánh giá nhận diện và thực nghiệm

**Chưa đo trên lớp thật.** Không dùng số test, similarity hay số liệu mock làm accuracy. So sánh một ảnh/nhiều ảnh trên cùng người, điều kiện và ground truth; chốt tiêu chí nghiệm thu trước khi xem kết quả. Công cụ nhận diện theo từng mặt và công cụ điểm danh theo từng sinh viên/lượt có đơn vị đo khác nhau, không trộn số liệu.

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
```

Chỉ người vận hành tự chạy AWS sau khi có consent, ngân sách và profile riêng:

```powershell
py -3.12 scripts/evaluate_recognition.py --data-dir evaluation-data --allow-aws --profile facepass --region ap-southeast-1 --output evaluation-results/report.json
```

Chế độ thật tạo collection tạm riêng và cố xóa trong finally; bị kill/cleanup lỗi phải dọn đúng collection, không đụng collection production. Lỗi dịch vụ làm experiment thất bại, không tính thành dự đoán âm. **Trong hardening chỉ chạy mock.**

| Đo theo mặt trước review | Cách tính |
| --- | --- |
| Ghép với ground truth | IoU ≥0.5, một-một; detector bỏ sót vẫn tính FN. |
| Precision / recall | TP đúng identity vượt ngưỡng; FP nhận sai/người chưa ghi danh; FN không nhận đúng người đã ghi danh. Sai identity tính cả FP và FN. |
| FAR / FRR | FAR: người chưa ghi danh bị accept. FRR: người đã ghi danh không được accept; sai identity được ghi FP+FN, không gộp vào FRR của script. |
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
| Quy mô/DoS/chi phí | Tối đa 4 ảnh, tổng 60 mặt detect kể cả trùng người, kết quả 300 KB, Lambda 25 giây; vượt giới hạn trả lỗi. Chưa có queue hay benchmark tải; budget chỉ cảnh báo. |
| Mail và thao tác bị ngắt | Có khóa/checkpoint; delivery_unknown cần đối soát. Không exactly-once cho SMTP, không worker tự sửa mọi session mắc kẹt. |
| Xóa/lưu giữ | Purge/lifecycle/TTL có độ trễ và có thể lỗi; lịch sử/CSV/hộp thư cần quy trình riêng. |
| Deploy và supply chain | Thu hẹp CSP API origin, xử lý log group có sẵn; theo dõi 4 advisory npm moderate, không force-update major chỉ để bỏ cảnh báo. CI từ xa/AWS thật chưa xác minh. |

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
| 429 / timeout | Throttle 10/20, batch 4 ảnh/60 mặt, Lambda 25 giây; thử lại có kiểm soát, không confirm liên tục. |
| Mail pending/failed/delivery_unknown | Điểm danh đã chốt không đồng nghĩa mail thành công; retry riêng pending/failed, unknown cần đối soát. |
| Dashboard/lịch sử lỗi | Xem Network/API/logs và Thử lại; không coi lỗi là danh sách rỗng/số 0 thật. |
| BucketAlreadyExists / log group AlreadyExists | Kiểm AccountId/Stage/region/stack cũ; adopt/import phù hợp, không xóa tài nguyên chưa rõ chủ sở hữu. |
| Budget/preflight FAIL | Xem CloudFormation events, Billing/IAM/SCP hoặc cách truyền profileArg khi kiểm region; không bỏ kiểm tra. |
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
| 3 | CI đã xanh chưa? | Có kết quả local ở mục kiểm thử; CI từ xa trên commit cuối **chưa xác minh**. [Workflow](.github/workflows/ci.yml). |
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
