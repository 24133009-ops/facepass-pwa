# Runbook deploy lần đầu lên AWS cá nhân

Cập nhật cho bản hardening kế thừa `master@e8ee743`; vùng mục tiêu **ap-southeast-1**. Đây là lệnh cho người deploy sau. **Chưa chạy AWS/SAM/deploy; toàn bộ kết quả môi trường cloud (chưa xác minh).** Kiểm tra local hiện tại được ghi riêng trong [PREDEPLOY_STATUS.md](PREDEPLOY_STATUS.md); không xem tài liệu là cho phép tự động triển khai.

Thay mọi `<TEN>` bằng giá trị riêng trước khi dùng. Không ghi secret, token, số tài khoản hoặc output thật vào Git/chat. Không thay mã nguồn hay giao diện để làm theo runbook. Cấu hình production dùng biến môi trường của phiên build, không sửa .env.production đang tracked. Căn cứ: [api.ts:14](../frontend/src/services/api.ts#L14), [.gitignore:42](../.gitignore#L42). Cách lấy mỗi output: [DEPLOY_READINESS.md, mục (c)](DEPLOY_READINESS.md).

## 0. Cổng kiểm tra trước khi phát sinh chi phí

Đọc [DEPLOY_READINESS.md](DEPLOY_READINESS.md). Import Optional đã sửa và cold-import/test local Python 3.12.10 đã chạy; **trước phát hành phải có CI Linux xanh trên commit cuối và build package Linux tương thích Lambda**. CI từ xa và Lambda thật vẫn chưa xác minh. [rekognition.py:15](../backend/src/common/rekognition.py#L15), [test_handlers_import.py:1](../backend/tests/test_handlers_import.py#L1), [backend-ci.yml:18](../.github/workflows/backend-ci.yml#L18).

Batch đa ảnh đã được nối frontend/backend; nhóm cần xác nhận chính sách consent/lưu giữ và chạy smoke test 2–3 mẫu, 1–4 góc trên AWS. Chuẩn bị cách đối soát thao tác bị ngắt và mail chưa rõ kết quả. [FaceEnrollmentModal.tsx:77](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L77), [attendance.py:11](../backend/src/common/attendance.py#L11), [DATA_POLICY.md](DATA_POLICY.md).

Kiểm tra repo sạch và đúng bản đã duyệt; không tự switch khi đang có thay đổi:

```powershell
Set-Location -LiteralPath 'D:\dev\facepass-pwa'
git status --short
git log --oneline -3
```

Chuẩn bị AWS CLI, SAM CLI, Node/npm và Docker Desktop. Docker phải chạy để build dependency Python/Pillow cho Linux x86_64. Phiên bản và khả năng chạy trên máy deploy **(chưa xác minh)**. Nguồn: [template.yaml:26](../backend/template.yaml#L26), [backend/src/requirements.txt:1](../backend/src/requirements.txt#L1), [README.md:110](../README.md#L110). Không dùng việc check.ps1 chạy Python 3.14 để suy ra runtime 3.12 đã được kiểm thử: [scripts/check.ps1:27](../scripts/check.ps1#L27).

## 1. Đăng nhập AWS và khóa đúng tài khoản/vùng

Đây là bước đăng nhập CLI cho người vận hành, khác đăng nhập Cognito của giảng viên. Dùng danh tính được nhóm cấp quyền deploy, không dùng root; xác minh MFA trong Console. Quyền account/MFA **(chưa xác minh)**. Preflight chỉ phát hiện ARN root, không kiểm tra MFA: [scripts/preflight.ps1:148](../scripts/preflight.ps1#L148).

```powershell
$env:AWS_PROFILE = '<AWS_PROFILE>'
$env:AWS_REGION = 'ap-southeast-1'
$env:AWS_DEFAULT_REGION = 'ap-southeast-1'
aws login --profile "$env:AWS_PROFILE"
```

`aws login` có sẵn và SAM/botocore đọc được phiên này hay không **(chưa xác minh)**; không tiếp tục khi CLI báo lệnh không hỗ trợ hoặc không tìm thấy credentials. Nếu bản CLI không hỗ trợ, dùng một trong các đường đăng nhập đã được tài khoản cho phép:

- Nếu đã có IAM Identity Center: cấu hình profile SSO rồi đăng nhập SSO. Identity Center có được bật cho account cá nhân hay không **(chưa xác minh)**.

```powershell
aws configure sso --profile "$env:AWS_PROFILE"
aws sso login --profile "$env:AWS_PROFILE"
```

- Nếu nhóm đã chọn IAM user/profile credentials riêng theo README, cấu hình tương tác; không đưa key vào dòng lệnh hay tài liệu. Không tạo key root. MFA của user không đồng nghĩa mọi lời gọi access key đã mang MFA session; chính sách credentials cần nhóm xác nhận.

```powershell
aws configure --profile "$env:AWS_PROFILE"
```

Sau khi một phương án đăng nhập thành công, đặt/check region của profile để tránh cấu hình lab:

```powershell
aws configure set region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws configure get region --profile "$env:AWS_PROFILE"
$identity = aws sts get-caller-identity --profile "$env:AWS_PROFILE" --region ap-southeast-1 --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Không xác minh được danh tính AWS; dừng.' }
if ($identity.Account -ne '<AWS_ACCOUNT_ID>') { throw 'Sai tài khoản AWS; dừng.' }
if ($identity.Arn -like '*:root') { throw 'Không deploy bằng root.' }
```

Không paste `$identity` nguyên vẹn vào repo. Kiểm tra Console đúng account và Singapore. Lệnh/xác thực thực tế **(chưa xác minh)**. Các client backend dùng AWS_REGION, frontend cần cấu hình vùng Cognito riêng: [enrollment_handler.py:23](../backend/src/handlers/enrollment_handler.py#L23), [api.ts:17](../frontend/src/services/api.ts#L17).

## 2. Cảnh báo ngân sách trước khi tạo stack

Trong Billing/Budgets Console, xác nhận quyền truy cập, email `<BUDGET_ALERT_EMAIL>` và mức chi `<BUDGET_LIMIT_USD>`; có thể tạo cảnh báo bảo vệ tài khoản trước đợt triển khai. Budget do template tạo chỉ xuất hiện trong lúc deploy; mặc định 5 USD/tháng, cảnh báo ACTUAL >80%, không tự dừng dịch vụ, không có bộ lọc riêng stack. Nguồn: [template.yaml:14](../backend/template.yaml#L14), [dòng 506](../backend/template.yaml#L506).

Không khẳng định các thao tác trong free tier hoặc “chỉ tốn 5 USD”. Giá hiện hành, credits, quota và thời điểm email ngân sách đến **(chưa xác minh)**. Nếu bị từ chối quyền budget, dừng để quản trị account kiểm tra quyền Billing/Budgets/SCP; không bỏ budget hoặc sửa template để đi tiếp trong nhiệm vụ này.

Đặt các biến vận hành, không chứa secret:

```powershell
$STACK_NAME = '<STACK_NAME>'
$STAGE = 'prod'
$BUDGET_EMAIL = '<BUDGET_ALERT_EMAIL>'
$BUDGET_USD = '<BUDGET_LIMIT_USD>'
```

Kiểm tra trong Console các tên cùng Stage đã tồn tại hay chưa, nhất là bucket có AccountId nhưng không có region. Không dùng tài nguyên còn lại của lab làm mặc định. [template.yaml:122](../backend/template.yaml#L122), [dòng 185](../backend/template.yaml#L185), [dòng 215](../backend/template.yaml#L215).

## 3. Chuẩn bị Gmail và hai SSM SecureString

Chọn Gmail gửi riêng, chuẩn bị App Password theo chính sách Google Account của nhóm. Điều kiện tạo App Password/hạn mức gửi **(chưa xác minh)**. Không nhập password vào command line, file Git hoặc frontend.

Tạo bằng **Systems Manager → Parameter Store Console tại ap-southeast-1**:

| Name | Type | Value mẫu |
| --- | --- | --- |
| /facepass/gmail/username | SecureString | `<GMAIL_USERNAME>` |
| /facepass/gmail/app_password | SecureString | `<GMAIL_APP_PASSWORD>` |

Kiểm tra KMS key và quyền decrypt bằng chính sách đã được quản trị duyệt. Tên tham số được template truyền cho Lambda; runtime đọc WithDecryption và cache trong container. Nguồn: [template.yaml:37](../backend/template.yaml#L37), [dòng 451](../backend/template.yaml#L451), [mailer.py:46](../backend/src/common/mailer.py#L46). Template không tạo hai tham số này.

Chỉ đọc metadata, không tải secret để “chụp bằng chứng”:

```powershell
aws ssm describe-parameters --profile "$env:AWS_PROFILE" --region ap-southeast-1 --parameter-filters 'Key=Name,Option=BeginsWith,Values=/facepass/gmail/' --query 'Parameters[].{Name:Name,Type:Type}' --output table
```

Giá trị đúng, giải mã bằng role Lambda và SMTP thật **(chưa xác minh)** cho đến smoke test. SMTP dùng smtp.gmail.com:587/STARTTLS; không dùng SES trong bản hiện tại. [mailer.py:23](../backend/src/common/mailer.py#L23), [dòng 75](../backend/src/common/mailer.py#L75).

## 4. Chạy preflight trên máy người deploy

Đây là lệnh để nhóm chạy sau, không phải kết quả đã được thực thi khi viết tài liệu:

```powershell
Set-Location -LiteralPath 'D:\dev\facepass-pwa'
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\preflight.ps1
if ($LASTEXITCODE -ne 0) { throw 'Preflight FAIL; dừng và đọc nguyên nhân.' }
```

Preflight kiểm tra tools, Docker, STS, region, metadata SSM, ignore/hygiene; không chứng minh runtime Lambda/SMTP/CORS đã chạy. [preflight.ps1:55](../scripts/preflight.ps1#L55), [dòng 131](../scripts/preflight.ps1#L131), [dòng 223](../scripts/preflight.ps1#L223).

Lưu ý khi chẩn đoán: dòng 170–171 truyền chuỗi profileArg có thể làm kiểm tra region sai đối số. Nếu lỗi, đối chiếu lệnh `aws configure get region` ở bước 1; không âm thầm bỏ FAIL hoặc dùng -SkipAws để kết luận AWS đã pass. Output preflight in nguyên ARN ở dòng 160, cần che trước khi chia sẻ. Hành vi thực tế script trên máy **(chưa xác minh)**. Không chạy check.ps1 theo runbook này vì nó còn chạy test/build/lint: [check.ps1:25](../scripts/check.ps1#L25), [dòng 43](../scripts/check.ps1#L43), [dòng 61](../scripts/check.ps1#L61).

## 5. Build và deploy backend

Chỉ tiếp tục khi cổng runtime ở bước 0 đã được nhóm giải quyết/kiểm chứng riêng. `samconfig.toml` cục bộ có thể vẫn chứa us-east-1/dev; dùng config-env `personal` và truyền profile/region/Stage rõ ràng. Không chọn default của lab. Nguồn cấu hình cần deploy: [template.yaml:8](../backend/template.yaml#L8); quy tắc bỏ qua config: [.gitignore:28](../.gitignore#L28).

Các lệnh dưới có thể tạo artifact và tài nguyên tính phí khi người deploy chạy; chúng chưa được chạy/kiểm chứng trong đợt này:

```powershell
Set-Location -LiteralPath 'D:\dev\facepass-pwa\backend'
sam validate --lint --template-file .\template.yaml --region ap-southeast-1 --profile "$env:AWS_PROFILE"
if ($LASTEXITCODE -ne 0) { throw 'SAM validate thất bại.' }
sam build --use-container --template-file .\template.yaml
if ($LASTEXITCODE -ne 0) { throw 'SAM build thất bại; không deploy artifact cũ.' }
sam deploy --guided --config-env personal --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --capabilities CAPABILITY_IAM --parameter-overrides "Stage=$STAGE" "AlertNotificationEmail=$BUDGET_EMAIL" "BudgetLimitUSD=$BUDGET_USD"
if ($LASTEXITCODE -ne 0) { throw 'Deploy chưa thành công; đọc CloudFormation events trước khi tiếp tục.' }
```

Trong guided: rà lại Singapore/Stage/email/budget, cho xem changeset, cho tạo IAM role khi đã được phép, giữ rollback bật. Không lưu credentials vào samconfig. Kiểm tra changeset trước xác nhận; master không cần LabRole. Nguồn: [template.yaml:311](../backend/template.yaml#L311), [dòng 429](../backend/template.yaml#L429).

Nếu SAM cảnh báo authorization ở event, đối chiếu DefaultAuthorizer cấp HttpApi tại [template.yaml:106](../backend/template.yaml#L106); cảnh báo tĩnh không chứng minh API đã mở hoặc đã khóa. Không nghiệm thu bảo mật trước smoke test 14 route ở bước 8.

Lấy outputs vào biến của phiên PowerShell; không commit output:

```powershell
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

Đối chiếu đủ bảy output, đúng stack/account trước dùng; không tự đoán tên bucket/client ID. Các output được định nghĩa tại [template.yaml:526](../backend/template.yaml#L526).

## 6. Build và đưa frontend lên S3/CloudFront

Không thêm API origin/behavior và không sửa giao diện. CloudFront hiện chỉ phục vụ S3; dùng **ApiUrl trực tiếp** làm VITE_API_URL. Nguồn: [template.yaml:243](../backend/template.yaml#L243), [api.ts:15](../frontend/src/services/api.ts#L15).

```powershell
if ([string]::IsNullOrWhiteSpace($API_URL)) { throw 'Thiếu ApiUrl.' }
if ([string]::IsNullOrWhiteSpace($CLIENT_ID)) { throw 'Thiếu Cognito client ID.' }
if ([string]::IsNullOrWhiteSpace($FRONTEND_BUCKET)) { throw 'Thiếu frontend bucket.' }
if ($FRONTEND_BUCKET -eq $PHOTO_BUCKET) { throw 'Không đồng bộ dist vào bucket ảnh.' }
Set-Location -LiteralPath 'D:\dev\facepass-pwa\frontend'
$env:VITE_USE_MOCK = 'false'
$env:VITE_API_URL = $API_URL
$env:VITE_COGNITO_REGION = 'ap-southeast-1'
$env:VITE_COGNITO_CLIENT_ID = $CLIENT_ID
npm ci
if ($LASTEXITCODE -ne 0) { throw 'npm ci thất bại.' }
npm run build
if ($LASTEXITCODE -ne 0) { throw 'Build thất bại; không upload dist cũ.' }
Get-ChildItem -LiteralPath .\dist -File
```

`build` chạy `tsc && vite build` theo [frontend/package.json:8](../frontend/package.json#L8). Các giá trị VITE được đọc từ [api.ts:14](../frontend/src/services/api.ts#L14); không có client ID sẽ đi vào auth fallback không có route. Không nhầm UserPoolId với UserPoolClientId. Kết quả build/env thực tế **(chưa xác minh)**.

Chỉ sync vào bucket frontend thuộc đợt deploy; `--delete` xóa object đích không còn trong dist. Kiểm tra output bucket trước khi chạy:

```powershell
aws s3 sync .\dist\ "s3://$FRONTEND_BUCKET/" --delete --region ap-southeast-1 --profile "$env:AWS_PROFILE"
if ($LASTEXITCODE -ne 0) { throw 'Upload frontend thất bại.' }
```

Kiểm tra dist vừa build có đúng index.html/sw.js/manifest.webmanifest; tên sw/manifest dưới đây dựa trên hướng dẫn repo và phải đối chiếu artifact trước dùng **(chưa xác minh)**. Chỉ định content-type/cache-control cho các entry cập nhật thường xuyên:

```powershell
aws s3 cp .\dist\index.html "s3://$FRONTEND_BUCKET/index.html" --content-type "text/html; charset=utf-8" --cache-control "no-cache" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws s3 cp .\dist\sw.js "s3://$FRONTEND_BUCKET/sw.js" --content-type "application/javascript" --cache-control "no-cache" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws s3 cp .\dist\manifest.webmanifest "s3://$FRONTEND_BUCKET/manifest.webmanifest" --content-type "application/manifest+json" --cache-control "no-cache" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws cloudfront create-invalidation --distribution-id "$DISTRIBUTION_ID" --paths "/*" --profile "$env:AWS_PROFILE"
```

Dừng nếu bất kỳ upload/invalidation nào báo lỗi. Nguồn quy trình upload/MIME dự kiến: [README.md:239](../README.md#L239); cấu hình PWA thật: [frontend/vite.config.ts:9](../frontend/vite.config.ts#L9). Kiểm tra distribution triển khai xong, không chỉ chờ lệnh invalidation trả request ID:

```powershell
aws cloudfront wait distribution-deployed --id "$DISTRIBUTION_ID" --profile "$env:AWS_PROFILE"
curl.exe --head "https://$CLOUDFRONT_DOMAIN/"
curl.exe --head "https://$CLOUDFRONT_DOMAIN/sw.js"
curl.exe --head "https://$CLOUDFRONT_DOMAIN/manifest.webmanifest"
```

Mong đợi đúng loại nội dung: HTML, JavaScript, manifest JSON; một response 200 nhưng text/html cho sw/manifest có thể là SPA fallback vì file thiếu. Không lấy HTTP 200 đơn lẻ làm bằng chứng PWA đã chạy. Nguồn fallback: [template.yaml:259](../backend/template.yaml#L259). MIME, HTTPS và cài PWA thực tế **(chưa xác minh)**.

## 7. Tạo giảng viên Cognito

Trong Cognito Console, region Singapore, chọn **UserPoolId từ output**, không đoán theo tên README. Tên pool thật trong template là `facepass-teachers-<STAGE>`, không phải facepass-pwa-users-prod. Nguồn: [template.yaml:50](../backend/template.yaml#L50).

Tạo user email `<TEACHER_EMAIL>`; chỉ đánh verified khi đã kiểm chứng quyền sử dụng email. Chọn mật khẩu tạm `<TEMPORARY_PASSWORD>` và gửi riêng cho người dùng; không ghi trong repo/terminal history. Template chặn tự sign-up, policy tối thiểu 8 ký tự, hoa/thường/số; không bắt buộc symbol. [template.yaml:55](../backend/template.yaml#L55).

Đăng nhập qua PWA HTTPS để hoàn tất NEW_PASSWORD_REQUIRED. Không đặt permanent password bằng CLI chỉ để né kiểm thử luồng đổi mật khẩu. Client gửi USER_PASSWORD_AUTH và RespondToAuthChallenge trực tiếp tới Cognito: [api.ts:75](../frontend/src/services/api.ts#L75), [dòng 156](../frontend/src/services/api.ts#L156). User/challenge/token thực tế **(chưa xác minh)**.

## 8. Checklist sau deploy

### 8.1 Kiểm tra 14 route không token

Các path/method bên dưới đến từ [template.yaml:321](../backend/template.yaml#L321), dòng 359, 405, 465. Chạy từng dòng; **mọi dòng phải trả 401** trước khi công nhận authorizer hoạt động. Nếu khác, dừng demo, kiểm tra route thực tế/stack; không cố thử bằng dữ liệu thật.

```powershell
curl.exe -s -o NUL -w "%{http_code}\n" -X GET "$API_URL/api/classes"
curl.exe -s -o NUL -w "%{http_code}\n" -X POST "$API_URL/api/classes"
curl.exe -s -o NUL -w "%{http_code}\n" -X GET "$API_URL/api/classes/probe"
curl.exe -s -o NUL -w "%{http_code}\n" -X GET "$API_URL/api/classes/probe/students"
curl.exe -s -o NUL -w "%{http_code}\n" -X POST "$API_URL/api/classes/probe/students"
curl.exe -s -o NUL -w "%{http_code}\n" -X DELETE "$API_URL/api/classes/probe/students/probe"
curl.exe -s -o NUL -w "%{http_code}\n" -X GET "$API_URL/api/classes/probe/students/probe/enrollment-url"
curl.exe -s -o NUL -w "%{http_code}\n" -X POST "$API_URL/api/classes/probe/students/probe/enroll"
curl.exe -s -o NUL -w "%{http_code}\n" -X GET "$API_URL/api/classes/probe/attendance/upload-url"
curl.exe -s -o NUL -w "%{http_code}\n" -X POST "$API_URL/api/classes/probe/attendance/scan"
curl.exe -s -o NUL -w "%{http_code}\n" -X POST "$API_URL/api/classes/probe/attendance/probe/confirm"
curl.exe -s -o NUL -w "%{http_code}\n" -X POST "$API_URL/api/classes/probe/attendance/probe/retry-email"
curl.exe -s -o NUL -w "%{http_code}\n" -X GET "$API_URL/api/classes/probe/attendance/sessions"
curl.exe -s -o NUL -w "%{http_code}\n" -X GET "$API_URL/api/classes/probe/attendance/probe/export"
```

### 8.2 Kiểm tra có tài khoản và dữ liệu thử đã đồng ý

| Kiểm tra theo thứ tự | Kết quả cần ghi nhận, không giả định đã pass | Nguồn |
| --- | --- | --- |
| Cognito | Đổi mật khẩu lần đầu; đăng nhập; reload phải yêu cầu đăng nhập lại vì token memory. Không lưu token trong bằng chứng. | [api.ts:98](../frontend/src/services/api.ts#L98), [AuthContext.tsx:24](../frontend/src/context/AuthContext.tsx#L24). |
| Network từ PWA | API request đi đến ApiUrl + /api, không phải CloudFront trả HTML; Origin đúng domain CloudFront; không còn MOCK. | [api.ts:14](../frontend/src/services/api.ts#L14), [template.yaml:91](../backend/template.yaml#L91). |
| Tạo lớp/thêm SV | Record lớp và collection được tạo; sinh viên nằm đúng lớp; chỉ dùng người tham gia có consent. | [classes_handler.py:47](../backend/src/handlers/classes_handler.py#L47), [students_handler.py:69](../backend/src/handlers/students_handler.py#L69). |
| Đăng ký | Kiểm tra từng ảnh trong 2–3 mẫu được index; consent receipt/version; rollback khi ảnh sau lỗi; object S3 được dọn; retry cùng operation không nhân vector. | [FaceEnrollmentModal.tsx:77](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L77), [enrollment_handler.py:29](../backend/src/handlers/enrollment_handler.py#L29). |
| Điểm danh | Xử lý 1–4 ảnh/gộp điểm cao nhất; dùng sessionId trả từ scan để confirm. Lỗi dịch vụ/ảnh không mặt không kết luận tất cả vắng; không có mẫu phải review. | [AttendanceScanModal.tsx:58](../frontend/src/components/attendance/AttendanceScanModal.tsx#L58), [attendance.py:11](../backend/src/common/attendance.py#L11). |
| Mail | Kiểm tra sent/failed/pending/delivery_unknown, Inbox/Spam và retry riêng. Confirm đồng thời không reset checkpoint; sent chỉ là SMTP accept, chưa chứng minh Inbox/exactly-once. | [mailer.py:100](../backend/src/common/mailer.py#L100), [attendance.py:92](../backend/src/common/attendance.py#L92), [attendance_handler.py:45](../backend/src/handlers/attendance_handler.py#L45). |
| Phân quyền | Giảng viên thứ hai truy cập lớp của người thứ nhất phải bị từ chối 403. | [auth.py:25](../backend/src/common/auth.py#L25). |
| Xóa hồ sơ | DeleteFaces và xóa Students; không hứa xóa toàn bộ lịch sử điểm danh. | [students_handler.py:83](../backend/src/handlers/students_handler.py#L83). |
| CSV | Kiểm tra BOM/tiếng Việt, escape và formula injection cả frontend/backend. | [csvHelper.ts:16](../frontend/src/utils/csvHelper.ts#L16), [attendance_handler.py:45](../backend/src/handlers/attendance_handler.py#L45). |
| PWA | Cài ứng dụng, mở HTTPS, kiểm tra service worker; offline chỉ có tài nguyên tĩnh, không lấy API/ảnh từ Workbox cache. | [vite.config.ts:43](../frontend/vite.config.ts#L43). |
| Tài nguyên/chi phí | Kiểm tra ảnh attendance được lifecycle dọn; theo dõi budget, timeout và hóa đơn. | [template.yaml:195](../backend/template.yaml#L195), [dòng 506](../backend/template.yaml#L506). |

Toàn bộ các kiểm tra trên: **(chưa xác minh)**. Ghi biên bản riêng ngày chạy, người kiểm thử và kết quả đã che thông tin nhạy cảm.

## 9. Bảng lỗi thường gặp và nơi đọc bằng chứng

| Hiện tượng | Hướng chẩn đoán / xử lý tiếp | Nguồn |
| --- | --- | --- |
| Lambda lỗi khởi tạo/import | Optional đã sửa; kiểm tra deployed artifact đúng commit, Python 3.12 và wheel Linux x86_64, không dùng package Windows. | [rekognition.py:15](../backend/src/common/rekognition.py#L15), [template.yaml:26](../backend/template.yaml#L26). |
| Pillow/import binary lỗi | Xem build container x86_64/Python 3.12 và requirements cả src/layer; không upload artifact Windows cũ. | [template.yaml:26](../backend/template.yaml#L26), [dòng 289](../backend/template.yaml#L289), [backend/src/requirements.txt:2](../backend/src/requirements.txt#L2). |
| /api trả HTML hoặc POST lỗi qua CloudFront | Kiểm tra VITE_API_URL khi build; distribution không có API origin. Build lại bằng ApiUrl trực tiếp sau khi xác nhận cấu hình. | [template.yaml:243](../backend/template.yaml#L243), [api.ts:15](../frontend/src/services/api.ts#L15). |
| Đăng nhập gọi /auth/login rồi 404 | Thiếu client ID; không có route auth backend trong template. Kiểm tra biến build. | [api.ts:112](../frontend/src/services/api.ts#L112), [template.yaml:321](../backend/template.yaml#L321). |
| 401 / 403 | 401: kiểm tra token, issuer, audience/vùng; 403: kiểm tra ownership và prefix. Không giả định token luôn sống đúng 60 phút. | [template.yaml:106](../backend/template.yaml#L106), [auth.py:25](../backend/src/common/auth.py#L25), [enrollment_handler.py:89](../backend/src/handlers/enrollment_handler.py#L89). |
| CORS/upload 403 | So domain CloudFront, region, URL POST còn trong 300s, JPEG và giới hạn 1.000–5.242.880 bytes; fields FormData đứng trước file. | [template.yaml:200](../backend/template.yaml#L200), [enrollment_handler.py:64](../backend/src/handlers/enrollment_handler.py#L64), [api.ts:428](../frontend/src/services/api.ts#L428). |
| AccessDenied / ResourceNotFound | Xem IAM đúng function và collection được tạo ở đúng region/account; không chuyển LabRole từ sandbox. | [template.yaml:311](../backend/template.yaml#L311), [dòng 394](../backend/template.yaml#L394), [classes_handler.py:66](../backend/src/handlers/classes_handler.py#L66). |
| Budget không tạo được | Kiểm tra account Billing access/IAM/SCP bằng CloudFormation events; không suy ra chỉ một thao tác Console chắc chắn giải quyết. | [template.yaml:506](../backend/template.yaml#L506); quyền thực tế `(chưa xác minh)`. |
| SSM/SMTP lỗi | Metadata đúng chưa chứng minh secret đúng; kiểm tra tham số, decrypt, App Password và kết nối STARTTLS. Credential đã cache có thể không đổi ở container đang ấm. | [mailer.py:42](../backend/src/common/mailer.py#L42), [dòng 61](../backend/src/common/mailer.py#L61), [dòng 75](../backend/src/common/mailer.py#L75). |
| Scan ra absent hàng loạt | Kiểm tra init/role/collection; search_face_in_collection đang bắt lỗi rồi trả None, nên lỗi dịch vụ có thể bị hiểu như không match. Không gửi email trước duyệt thủ công. | [rekognition.py:168](../backend/src/common/rekognition.py#L168), [dòng 184](../backend/src/common/rekognition.py#L184), [attendance_handler.py:163](../backend/src/handlers/attendance_handler.py#L163). |
| 429 / timeout / mail processing | Kiểm tra throttle 10/20, giới hạn 25s, số crop và SMTP tuần tự; retry kiểm tra khóa 120s, không bấm xác nhận liên tục. | [template.yaml:88](../backend/template.yaml#L88), [dòng 427](../backend/template.yaml#L427), [dynamodb.py:174](../backend/src/common/dynamodb.py#L174). |
| Dashboard/lịch sử báo lỗi | getClassSessions đã throw khi HTTP lỗi; kiểm tra Network/API/logs và thử lại, không coi lỗi là dữ liệu rỗng thật. | [api.ts:792](../frontend/src/services/api.ts#L792). |
| BucketAlreadyExists / trùng tài nguyên | Kiểm tra AccountId/Stage/region và stack cũ; không xóa tài nguyên chưa xác minh chủ sở hữu. | [template.yaml:185](../backend/template.yaml#L185), [dòng 215](../backend/template.yaml#L215). |
| Preflight lỗi region trong khi profile đúng | Kiểm tra cách ghép profileArg; đối chiếu lệnh region bước 1. Cần sửa script riêng nếu xác nhận lỗi. | [preflight.ps1:170](../scripts/preflight.ps1#L170). |

Lệnh xem logs cho người vận hành, không đính kèm secret/PII; logger dự án có event/type/awsErrorCode/awsOperation/origin/requestId tại [log_utils.py:24](../backend/src/common/log_utils.py#L24):

```powershell
Set-Location -LiteralPath 'D:\dev\facepass-pwa\backend'
sam logs -n ClassesFunction --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --tail
sam logs -n StudentsFunction --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --tail
sam logs -n EnrollmentFunction --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --tail
sam logs -n AttendanceFunction --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE" --tail
```

Mỗi lệnh --tail là một phiên riêng, dừng phiên đó trước khi chạy lệnh tiếp theo. Tất cả triệu chứng/khắc phục AWS ở bảng là kịch bản cần kiểm tra, chưa có kết quả chạy thật **(chưa xác minh)**.

## 10. Dọn dẹp có chủ đích

**Xóa dữ liệu không hoàn tác:** chỉ thực hiện khi nhóm chốt hết nhu cầu demo, xác nhận đúng account/profile/stack và giữ bản báo cáo đã được phép. Không chạy các lệnh này như bước kiểm tra thông thường. Căn cứ phạm vi: [template.yaml:182](../backend/template.yaml#L182), [dòng 212](../backend/template.yaml#L212), [classes_handler.py:43](../backend/src/handlers/classes_handler.py#L43).

### 10.1 Ghi inventory trước khi mất bảng lớp/output

Nếu mở PowerShell mới, đăng nhập và nạp lại output từ bước 1/5; không tự ghép bucket từ trí nhớ. Liệt kê collections rồi đối chiếu collectionId trong bản ghi lớp của đợt demo:

```powershell
aws rekognition list-collections --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws s3api get-bucket-versioning --bucket "$FRONTEND_BUCKET" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws s3api get-bucket-versioning --bucket "$PHOTO_BUCKET" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

### 10.2 Xóa đúng collection và làm rỗng bucket

Lặp lệnh delete-collection cho **từng ID đã xác nhận thuộc app/đợt demo**, không xóa tất cả collection trong account chỉ vì có cùng prefix. Chúng được handler tạo ngoài stack: [classes_handler.py:43](../backend/src/handlers/classes_handler.py#L43), [dòng 68](../backend/src/handlers/classes_handler.py#L68).

```powershell
aws rekognition delete-collection --collection-id '<APP_COLLECTION_ID>' --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

Nếu versioning chưa bật và đã kiểm tra bucket đúng:

```powershell
aws s3 rm "s3://$FRONTEND_BUCKET/" --recursive --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws s3 rm "s3://$PHOTO_BUCKET/" --recursive --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

Nếu từng bật versioning, lệnh rm không đủ để bảo đảm sạch mọi version/delete marker: dùng S3 Console Empty cho đúng bucket và xác nhận mọi phiên bản đã hết trước xóa stack. Trạng thái/versioning thật **(chưa xác minh)**; template không khai báo versioning hoặc tự empty bucket. [template.yaml:182](../backend/template.yaml#L182), [dòng 212](../backend/template.yaml#L212).

### 10.3 Xóa stack

```powershell
Set-Location -LiteralPath 'D:\dev\facepass-pwa\backend'
sam delete --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws cloudformation describe-stacks --stack-name "$STACK_NAME" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

Giữ xác nhận tương tác, không mặc định --no-prompts. Kết quả mong đợi cuối là stack không còn tồn tại; nếu DELETE_FAILED, đọc resource events và xử lý đúng tài nguyên lỗi. CloudFront có thể cần thời gian hoàn tất; không hứa thời lượng. Không xóa mù bucket artifact SAM dùng chung.

### 10.4 Tài nguyên ngoài stack hoặc được giữ lại

Chỉ xóa hai tham số nếu không còn Stage/app nào dùng chung; thu hồi Gmail App Password sau đó. Tên không chứa Stage: [template.yaml:37](../backend/template.yaml#L37).

```powershell
aws ssm delete-parameter --name '/facepass/gmail/username' --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws ssm delete-parameter --name '/facepass/gmail/app_password' --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

Xem log groups còn sót và chỉ xóa đúng log của Stage demo khi không còn cần bảo vệ/chẩn đoán. FunctionName được khai báo tại [template.yaml:306](../backend/template.yaml#L306), dòng 344, 382, 422:

```powershell
aws logs describe-log-groups --log-group-name-prefix '/aws/lambda/facepass-' --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws logs delete-log-group --log-group-name "/aws/lambda/facepass-classes-$STAGE" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws logs delete-log-group --log-group-name "/aws/lambda/facepass-students-$STAGE" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws logs delete-log-group --log-group-name "/aws/lambda/facepass-enrollment-$STAGE" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
aws logs delete-log-group --log-group-name "/aws/lambda/facepass-attendance-$STAGE" --region ap-southeast-1 --profile "$env:AWS_PROFILE"
```

Trong Console kiểm tra layer versions retained, artifact bucket/objects do SAM tạo, budget thủ công ở bước 2, và các tài nguyên tạo ngoài template. Xóa **chỉ tài nguyên thuộc đợt này**, không xóa bucket SAM dùng chung hoặc default KMS key. Kết quả SAM transform/retention **(chưa xác minh)**; không suy ra mọi layer/artifact/log đã bị sam delete xóa.

Cuối cùng: xem Billing/Budgets để xác nhận không còn phát sinh từ tài nguyên sót; thu hồi credential dành riêng cho demo nếu đã tạo, kết thúc phiên đăng nhập khi không dùng. Số tiền cuối cùng và thời điểm billing cập nhật **(chưa xác minh)**. Không cam kết về 0 ngay sau teardown.
