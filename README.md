# 📱 FacePass PWA - Hệ Thống Điểm Danh Lớp Học Bằng Nhận Diện Khuôn Mặt (AWS Serverless)

FacePass là ứng dụng PWA giúp giảng viên điểm danh từ ảnh lớp học và gửi thông báo riêng qua Amazon SES cho từng sinh viên vắng khi giảng viên xác nhận.

- **Khu vực triển khai (Region):** `ap-southeast-1` (Singapore)
- **Kiến trúc Serverless:** AWS SAM, HTTP API Gateway v2, Lambda (Python 3.12), Amazon Rekognition, DynamoDB (On-Demand), S3 (SSE-S3 AES-256), Amazon Cognito User Pool, CloudFront CDN, Amazon SES, SQS FIFO, React 18, Vite, TypeScript, Tailwind CSS, PWA Service Worker.

### Dùng bản web của nhóm

Mở [FacePass trên CloudFront](https://d26h1mp2n5fldw.cloudfront.net/) bằng tài khoản giảng viên. CloudFront phục vụ bản AWS của giao diện từ S3 riêng tư. API và tài khoản Cognito dùng chung với đường dẫn cũ.

Để cập nhật bản CloudFront của nhóm, chạy `python scripts/package_web.py` ở thư mục gốc rồi đồng bộ `frontend/dist/` vào bucket `FrontendBucketName` và làm mới bộ nhớ đệm theo mục 6. Khi cập nhật backend, giữ `Stage=dev`, để trống `FrontendOrigin` và đặt `LegacyWebOrigin` bằng `ApiUrl` không có dấu gạch chéo cuối.

Bạn cũng có thể mở [FacePass qua API Gateway](https://rt19ekjcc1.execute-api.ap-southeast-1.amazonaws.com/) và đăng nhập bằng tài khoản giảng viên Cognito. Stack `facepass-web-dev` phục vụ React qua Lambda trên HTTP API của `facepass-api-dev`. Ba đường dẫn GET công khai phục vụ trang chủ, tệp PWA và `/assets/{file}`. Các API lớp học và điểm danh dùng JWT. Ảnh được tải thẳng lên S3 bằng biểu mẫu ký sẵn.

### Cập nhật giao diện qua API Gateway và Lambda

Chạy từ thư mục gốc với Python, Node.js và AWS CLI đã đăng nhập đúng tài khoản. `frontend/.env.aws` chứa cấu hình công khai cho API và Cognito của nhóm. Dùng bucket triển khai riêng tư tại Singapore để lưu ZIP.

```powershell
npm.cmd --prefix frontend ci
python scripts/package_web.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
$package = Get-ChildItem build/facepass-web-*.zip | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$bucket = Read-Host 'Tên bucket chứa gói triển khai'
aws s3 cp $package.FullName "s3://$bucket/$($package.Name)" --region ap-southeast-1
if ($LASTEXITCODE -ne 0) { throw 'Upload failed' }
aws cloudformation deploy --region ap-southeast-1 --stack-name facepass-web-dev --template-file backend/web.yaml --capabilities CAPABILITY_IAM --parameter-overrides HttpApiId=rt19ekjcc1 ArtifactBucket=$bucket ArtifactKey=$($package.Name)
```

Khi triển khai backend mới theo cách này, đặt `FrontendOrigin=http://localhost:5173` ở lần đầu chạy SAM để bỏ qua CloudFront. Sau khi có output `ApiUrl`, cập nhật tham số `FrontendOrigin` thành URL đó (không thêm dấu `/` cuối) để S3 cho phép POST từ trang web. Dùng đúng ID API, vùng và `UserPoolClientId` của stack khi đóng gói. HTTP API cần stage `$default` tự triển khai. Tham số `FrontendOrigin` để trống dành cho quy trình CloudFront bên dưới.

Khi SAM nhập lại định nghĩa HTTP API, kiểm tra cả `GET /`, `GET /{file}` và `GET /assets/{file}`. Nếu cả ba tuyến và tích hợp web đã mất, cập nhật stack web bằng mẫu trong đó đổi đồng bộ tên logic của tích hợp và ba tuyến để CloudFormation tạo lại chúng. Chỉ đổi khóa ZIP sẽ không phục hồi những tài nguyên đã mất.

### Chạy thử Rekognition sau khi clone

Từ thư mục gốc của bản clone, chạy:

```sh
cd frontend
npm ci
npm run dev:aws
```

Mở `http://localhost:5173` và đăng nhập bằng tài khoản giảng viên đã xác minh trên Cognito của nhóm. Lệnh này dùng API của stack `facepass-api-dev` tại Singapore. Địa chỉ localhost và cổng 5173 phải khớp với cấu hình CORS của API và S3. Nếu cổng đang bận, dừng phiên FacePass cũ bằng Ctrl+C rồi chạy lại.

Để thử đối sánh, tạo lớp, thêm sinh viên, đăng ký ảnh khuôn mặt rồi tải ảnh lớp lên để điểm danh. Để chạy demo với dữ liệu mẫu và tài khoản demo, dùng `npm run dev`.

### Điểm danh bằng ảnh tập thể trên AWS

Sau khi giảng viên đăng nhập và chọn lớp, web xin URL tải ảnh cho một phiên điểm danh. S3 nhận ảnh JPEG dưới tiền tố `attendance/` và gửi sự kiện `ObjectCreated` đến Lambda `AttendancePhotoFunction`. Lambda dò từng khuôn mặt, đối chiếu với collection của lớp, lưu kết quả tạm vào S3 và cập nhật phiên trong DynamoDB. Web đọc `GET /api/classes/{classId}/attendance/{sessionId}/result` (202 khi đang xử lý, 200 khi có kết quả). Giảng viên duyệt kết quả trước khi ghi nhận điểm danh và gửi email.

Để kiểm thử sau khi deploy, đăng ký khuôn mặt của người đồng ý tham gia rồi tải một ảnh lớp. Kiểm tra sự kiện trong log của `AttendancePhotoFunction`, kết quả trên web và lịch sử sau khi xác nhận. Ảnh đăng ký và tệp kết quả dùng tiền tố riêng nên không kích hoạt quét điểm danh. Chế độ mock chạy cục bộ.

---

## Kiểm thử bản nộp

Nhánh `release/submission-check` bắt đầu từ `master` commit `f3c35c5`. [Submission CI](.github/workflows/submission-ci.yml) chạy khi push, tạo pull request hoặc chạy thủ công, và ghi SHA đang kiểm tra trong kết quả backend. Cần xem kết quả của đúng commit được chọn làm bản nộp.

- Backend: Python 3.12, dependency kiểm thử ghim ở [requirements-ci.txt](backend/requirements-ci.txt), Ruff, toàn bộ test hiện có và báo cáo coverage.
- Frontend: `npm ci`, ESLint không chấp nhận warning, TypeScript, Vitest, build production và build `--mode aws` dùng cho bản triển khai của nhóm.
- Hạ tầng: SAM validate và cfn-lint cho `backend/template.yaml`, cfn-lint cho `backend/web.yaml`. SAM được cài riêng để tránh xung đột phiên bản cfn-lint.

CI dùng credential AWS giả cho unit test, không cần repository secret, không deploy, không gửi mail và không truy cập dữ liệu lớp thật. Test tự động không thay thế minh chứng chụp ảnh, nhận diện và nhận mail trên AWS.

Kết quả local trên Python 3.12.10 Windows x64 và Node 24.17.0: **71 test backend + 5 subtest pass**, **13 test frontend pass**; Ruff, ESLint (0 warning), TypeScript và cả hai chế độ build đều pass. Coverage backend đo được **74,23%** (720/970 dòng), không áp ngưỡng coverage giả hoặc dùng số liệu của nhánh khác.

Kiểm tra dependency: `npm audit --omit=dev` báo 0 cảnh báo; toàn bộ cây dependency vẫn có **12 cảnh báo ở công cụ phát triển** (7 moderate, 2 high, 3 critical). Đã áp dụng bản vá tương thích trong lockfile; phần còn lại cần nâng major Vite/Vitest/jsdom và kiểm thử riêng. CI hiện kiểm lint/test/build, không chứng nhận toàn bộ dependency đã hết lỗ hổng.

Chạy frontend từ thư mục `frontend/`:

```powershell
npm ci
npm run lint
npm run typecheck
npm test
npm run build
npm run build -- --mode aws --outDir .aws-sam/aws-dist
```

Kết quả của nhánh release cũ, gồm số 205 test và coverage 80,61%, không áp dụng cho bản master này. Số test và coverage của bản nộp phải lấy từ lần chạy hiện tại.

---

## 📁 Cấu Trúc Dự Án (Project Structure)

```text
facepass-pwa/
├── backend/            # AWS SAM Serverless Backend (Python 3.12)
│   ├── src/            # Lambda handlers (classes, students, enrollment, attendance) & common libs
│   ├── tests/          # Test backend; xem số test và kết quả của đúng commit trong CI
│   ├── layers/         # Pillow Lambda Layer cho xử lý cắt ảnh khuôn mặt đa đối tượng
│   └── template.yaml   # AWS SAM CloudFormation Infrastructure Template
├── frontend/           # PWA Di Động (React 18 + Vite + TypeScript + Tailwind CSS)
│   ├── src/            # Components, Context, Pages, Mock API, Services
│   ├── public/         # PWA Manifest, favicon, icons
│   ├── package.json    # Mọi thao tác npm chạy trực tiếp trong frontend/
│   ├── vite.config.ts  # Cấu hình Vite PWA (NetworkOnly bypass cho /api và ảnh)
│   ├── .env.development# VITE_USE_MOCK=true (chế độ phát triển local)
│   └── .env.production # VITE_USE_MOCK=false (chế độ production mẫu)
└── docs/               # Kế hoạch dự án, kiến trúc và quy chuẩn phát triển (PROJECT_PLAN.md)
```

> **Lưu ý quan trọng về lệnh thực thi:**
> - Mọi thao tác npm (`npm install`, `npm ci`, `npm run dev`, `npm run build`) được thực thi bên trong thư mục `frontend/`.
> - Mọi thao tác SAM CLI (`sam build`, `sam validate`) và unit test backend được thực thi trong thư mục `backend/` hoặc từ thư mục gốc có chỉ định đường dẫn.

---

## 🛠️ Chuẩn Bị Trước Khi Deploy (Các Bước Thực Hiện Thủ Công)

Trước khi thực hiện lệnh deploy, bạn cần tự chuẩn bị tài khoản và môi trường trên máy tính và trên AWS Management Console theo các bước sau:

### 1. Xác minh người gửi Amazon SES

Trong **Amazon SES → Identities** tại Singapore, tạo danh tính email và xác minh bằng liên kết trong hộp thư. Nhập đúng địa chỉ này vào tham số `SenderEmail`. Lambda dùng quyền IAM của chính hàm để gọi SES. OTP đăng ký vẫn do Cognito gửi.

Trong [SES sandbox](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html), chỉ gửi được tới danh tính đã xác minh hoặc địa chỉ mô phỏng của AWS. Hạn mức ban đầu là 200 thư mỗi 24 giờ và một thư mỗi giây. Trước khi dùng với cả lớp, cần được AWS cấp quyền production trong cùng vùng.

### 2. Thiết Lập Tài Khoản IAM User Riêng Biệt (Không Dùng Root)
- **Tuyệt đối không dùng tài khoản Root** để thao tác hoặc triển khai hạ tầng.
- Tạo một IAM User riêng dành cho việc triển khai dự án môn học (ví dụ: `facepass-deployer`) với quyền quản trị cần thiết (`AdministratorAccess`).
- **Bắt buộc bật xác thực đa yếu tố (MFA)** trên tài khoản IAM này.
- Tạo Access Key (Access Key ID và Secret Access Key) phục vụ cấu hình CLI.
- **Chính sách Access Key thống nhất:** Đặt trạng thái **Inactive** trên AWS IAM Console khi tạm dừng hoặc không dùng; và **Xóa vĩnh viễn (Delete)** ngay sau khi hoàn tất dọn dẹp hạ tầng môn học để triệt tiêu mọi rủi ro lộ lọt thông tin xác thực.

### 3. Cấu Hình AWS CLI Profile Riêng (`facepass`)
Chạy lệnh cấu hình profile riêng trong PowerShell để tránh ghi đè thông tin xác thực mặc định trên máy của bạn:
```powershell
aws configure --profile facepass
# AWS Access Key ID: <Dán Access Key ID của IAM User>
# AWS Secret Access Key: <Dán Secret Access Key của IAM User>
# Default region name: ap-southeast-1
# Default output format: json
```
Thiết lập profile hoạt động cho phiên làm việc hiện tại của PowerShell:
```powershell
$env:AWS_PROFILE = "facepass"
```

### 4. Mở Docker Desktop & Kiểm Tra Daemon
Quá trình build thư viện xử lý ảnh `Pillow` cho Lambda bắt buộc phải biên dịch trong container Linux x86_64:
- Mở ứng dụng **Docker Desktop** trên Windows và chờ daemon khởi động hoàn tất.
- Kiểm tra trạng thái daemon bằng lệnh:
  ```powershell
  docker ps
  ```
  Nếu lệnh trả về danh sách container mà không báo lỗi kết nối daemon, Docker đã sẵn sàng.

### 5. Chuẩn Bị Email Cảnh Báo Ngân Sách & Xử Lý Lỗi AccessDenied ở AWS Budget
- Chuẩn bị một email thật đang hoạt động để nhập vào tham số `AlertNotificationEmail` khi `sam deploy --guided` (ngưỡng cảnh báo chi phí $4.00, tương ứng 80% hạn mức $5.00/tháng).
- **Lưu ý lỗi `AccessDenied` khi CloudFormation tạo tài nguyên Budget (`MonthlyCostBudget`):**
  Theo chính sách bảo mật mặc định của AWS, các IAM User (kể cả có quyền `AdministratorAccess`) không có quyền xem hoặc tạo cấu hình Billing & Budgets trừ khi được tài khoản Root cấp quyền. Nếu CloudFormation báo lỗi `AccessDenied` ở tài nguyên `MonthlyCostBudget`:
  1. Đăng nhập AWS Management Console bằng **tài khoản Root**.
  2. Bấm vào tên tài khoản ở góc trên cùng bên phải -> chọn **Account**.
  3. Cuộn xuống mục **IAM User and Role Access to Billing Information** -> bấm **Edit**.
  4. Tích chọn **Activate IAM Access** -> bấm **Update**.
  5. Sau khi kích hoạt, IAM User của bạn có thể tạo và quản lý AWS Budget bình thường mà không gặp lỗi phân quyền.

### 6. Chạy Kịch Bản Kiểm Tra Toàn Diện Trước Khi Triển Khai (`preflight.ps1`)
Chạy kiểm tra cục bộ và đọc trạng thái SES trong tài khoản AWS.
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\preflight.ps1 -SenderEmail (Read-Host "Email SES đã xác minh")
```
*(Nếu muốn kiểm tra nhanh môi trường cục bộ mà chưa kết nối AWS, bạn có thể truyền thêm cờ `-SkipAws`).*

---

## 🏗️ 3. Build & Triển Khai Backend AWS SAM (MỘT Luồng Duy Nhất)

### Bước 3.1: Build Backend Bằng Container Linux
Lambda Function xử lý nhận diện khuôn mặt sử dụng thư viện C binary (`Pillow`). Trên máy tính Windows, **bắt buộc phải build bằng Docker container** để mã biên dịch tương thích 100% với môi trường Linux x86_64 của AWS Lambda:

1. Khởi động ứng dụng **Docker Desktop**.
2. Mở PowerShell tại thư mục dự án và chạy:
   ```powershell
   Set-Location -Path C:\dev\facepass-pwa\backend
   sam build --use-container
   ```

### Bước 3.2: Triển Khai Duy Nhất 1 Lượt Bằng `sam deploy --guided`
Trong `backend/template.yaml`, cấu hình CORS của `HttpApiGateway` đã trực tiếp liên kết tới domain của CloudFront Distribution trong cùng CloudFormation stack (`!Sub "https://${FrontendDistribution.DomainName}"`). Do đó **hoàn toàn không có vòng phụ thuộc** và hệ thống được triển khai trọn vẹn chỉ trong **1 lượt duy nhất**:

```powershell
sam deploy --guided
```

### Bảng Tham Số Tương Tác Khi Chạy `sam deploy --guided`:
Các tham số dưới đây được sinh trực tiếp từ khối `Parameters` thực tế trong `backend/template.yaml`:

| Tham Số / Câu Hỏi | Kiểu Dữ Liệu | Giá Trị Mặc Định | Ý Nghĩa Nghiệp Vụ & Giá Trị Gợi Ý |
| :--- | :---: | :---: | :--- |
| **Stack Name** | String | `facepass-pwa-prod` | Tên của CloudFormation Stack quản lý toàn bộ tài nguyên. Gợi ý: nhập `facepass-pwa-prod`. |
| **AWS Region** | String | `ap-southeast-1` | Khu vực AWS đặt hạ tầng máy chủ. Gợi ý: nhập `ap-southeast-1` (Singapore). |
| **SenderEmail** | String | Bắt buộc | Email đã xác minh với SES trong vùng triển khai. |
| **FrontendOrigin** | String | Trống | Để trống khi dùng CloudFront. |
| **LegacyWebOrigin** | String | Trống | Điền URL gốc API Gateway khi duy trì cả hai giao diện để cho phép tải ảnh từ link cũ. |
| **Parameter Stage** | String (`[dev, staging, prod]`) | `prod` | Môi trường hệ thống. Gợi ý: chọn `prod`. |
| **Parameter AlertNotificationEmail** | String | *(Bắt buộc nhập)* | Địa chỉ email nhận cảnh báo chi phí AWS Budgets. **Không có mặc định giả**; bạn bắt buộc phải nhập email thật của mình. |
| **Parameter BudgetLimitUSD** | Number | `5` | Hạn mức chi tiêu hàng tháng (USD). Gợi ý: nhập `5` (cảnh báo kích hoạt tại 80% tức $4.00; dịch vụ không tự ngắt). |
| **Confirm changes before deploy** | Y/n | `Y` | Hiển thị bảng ChangeSet để bạn rà soát các tài nguyên trước khi tạo thật. Gợi ý: `Y`. |
| **Allow SAM CLI IAM role creation** | Y/n | `Y` | Cho phép SAM CLI tự động tạo các IAM Role với đặc quyền tối thiểu cho Lambda. Gợi ý: `Y`. |
| **Disable rollback** | y/N | `N` | Giữ nguyên cơ chế tự động hoàn tác (rollback) nếu có lỗi xảy ra trong quá trình deploy. Gợi ý: `N`. |
| **Save arguments to configuration file** | Y/n | `Y` | Lưu các tham số đã chọn vào file `samconfig.toml` cho các lần deploy sau. Gợi ý: `Y`. |
| **SAM configuration file** | String | `samconfig.toml` | Tên file lưu cấu hình. Gợi ý: nhấn **Enter** để nhận mặc định. |
| **SAM configuration environment** | String | `default` | Tên môi trường cấu hình. Gợi ý: nhấn **Enter** để nhận mặc định. |

#### Xử lý câu hỏi: `... may not have authorization defined, Is this okay? [y/N]`
SAM CLI kiểm tra tĩnh ở cấp từng event của Lambda Function. Trong `template.yaml`, `HttpApiGateway` đã thiết lập `DefaultAuthorizer: CognitoAuthorizer` ở cấp Gateway, nhưng kết luận bảo mật **phải dựa trên kiểm tra thực tế, không dựa trên lời giải thích hay giả định**. Bạn hãy nhập `y` để hoàn tất triển khai, và **bắt buộc phải thực hiện ngay Bước 3.4** bên dưới để kiểm chứng toàn bộ 14 tuyến route bằng lệnh gọi thực tế.

### Bước 3.3: Thu Thập Các Giá Trị Output Sau Khi Deploy
Sau khi lệnh deploy hoàn tất thành công, bảng `Outputs` của CloudFormation sẽ hiển thị:
- `ApiUrl`: Địa chỉ gốc của API Gateway (ví dụ: `https://a1b2c3d4.execute-api.ap-southeast-1.amazonaws.com`).
- `UserPoolId`: ID của Cognito User Pool (ví dụ: `ap-southeast-1_ABC123xyz`).
- `UserPoolClientId`: ID của Cognito App Client không dùng secret (ví dụ: `1a2b3c4d5e6f7g8h9i0j`).
- `FrontendBucketName`: Tên bucket S3 lưu trữ bản build giao diện (ví dụ: `facepass-frontend-123456789012-prod`).
- `DistributionId`: ID của CloudFront Distribution dùng để xóa cache (ví dụ: `E1A2B3C4D5E6F7`).
- `CloudFrontDomain`: Tên miền HTTPS truy cập ứng dụng (ví dụ: `d123456abcdef8.cloudfront.net`).

### Bước 3.4: Smoke Test Bắt Buộc - Kiểm Tra Toàn Bộ 14 Tuyến Route Không Có Token
Chạy khối lệnh sau trong PowerShell để kiểm tra toàn bộ 14 tuyến đường được khai báo trong template. **Tất cả 14 dòng bắt buộc phải trả về mã `401`**. Nếu có bất kỳ dòng nào ra mã khác (200, 404, 500...), script sẽ dừng lại và báo lỗi để kiểm tra ngay:

```powershell
$API_URL = "https://a1b2c3d4.execute-api.ap-southeast-1.amazonaws.com" # Thay bằng ApiUrl của bạn
$routes = @(
  @("GET","/api/classes"), @("POST","/api/classes"), @("GET","/api/classes/cls-01"),
  @("GET","/api/classes/cls-01/students"), @("POST","/api/classes/cls-01/students"),
  @("DELETE","/api/classes/cls-01/students/sv-01"),
  @("GET","/api/classes/cls-01/students/sv-01/enrollment-url"),
  @("POST","/api/classes/cls-01/students/sv-01/enroll"),
  @("GET","/api/classes/cls-01/attendance/upload-url"),
  @("GET","/api/classes/cls-01/attendance/sess-01/result"),
  @("POST","/api/classes/cls-01/attendance/sess-01/confirm"),
  @("POST","/api/classes/cls-01/attendance/sess-01/retry-email"),
  @("GET","/api/classes/cls-01/attendance/sessions"),
  @("GET","/api/classes/cls-01/attendance/sess-01/export")
)

foreach ($r in $routes) {
  $code = curl.exe -s -o NUL -w "%{http_code}" -X $r[0] "$API_URL$($r[1])"
  "$($r[0]) $($r[1]) -> $code"
  if ($code -ne "401") {
    Write-Error "CẢNH BÁO BẢO MẬT: Tuyến $($r[0]) $($r[1]) trả về $code (không phải 401)! Dừng lại ngay để kiểm tra."
    break
  }
}
```
> **Kết quả mong đợi:** Cả 14 dòng đều in ra `-> 401`. Điều này chứng minh 100% các endpoint nghiệp vụ đã được khóa chặt bởi Cognito JWT Authorizer.

---

## 👤 4. Tài khoản giảng viên

### Tự đăng ký trên bản dev

Bấm **Đăng ký** dưới nút **Đăng nhập**, nhập email và mật khẩu hai lần rồi chọn **Tạo tài khoản**. Nhập mã 6 chữ số và chọn **Xác minh**. Nếu đóng trang giữa chừng, đăng nhập lại để tiếp tục xác minh hoặc gửi lại mã.

- Chế độ demo (`npm run dev`) dùng mã `123456`. Chỉ dùng dữ liệu giả. Tài khoản tạo trong bộ nhớ sẽ mất khi tải lại trang.
- Chế độ AWS (`npm run dev:aws` và `python scripts/package_web.py`) dùng `VITE_SELF_SIGNUP=true` trong `frontend/.env.aws`. Amazon Cognito gửi mã qua email độc lập với Amazon SES dùng cho cảnh báo vắng.
- Cập nhật stack `facepass-api-dev` từ `backend/template.yaml` với `Stage=dev` trước khi triển khai `facepass-web-dev`. Kiểm tra User Pool `facepass-teachers-dev` cho phép tự đăng ký và yêu cầu xác minh khi thay đổi email. Kiểm tra lại giao diện trong cửa sổ riêng tư sau khi cập nhật PWA.

**Quyền truy cập** — Bất kỳ người nào xác minh được email đều có thể tạo lớp và sử dụng tài nguyên AWS của bản dev. Xác minh email không chứng minh tư cách giảng viên. Các stage `staging` và `prod` vẫn yêu cầu quản trị viên tạo tài khoản. Khi build cho các stage này, giữ `VITE_SELF_SIGNUP` tắt.

### Quản trị viên tạo tài khoản trong Cognito

> ⚠️ **LƯU Ý:** Đảm bảo bạn đang ở Region **Singapore (`ap-southeast-1`)** trên AWS Console.

1. Vào AWS Console -> chọn dịch vụ **Amazon Cognito** -> chọn mục **User Pools**.
2. Nhấn chọn User Pool có tên `facepass-teachers-prod`.
3. Chuyển sang tab **Users** -> bấm nút **Create user**:
   - Chọn mục **Don't send an email invitation** (hoặc gửi thư mời).
   - **Email address:** Điền địa chỉ email của giảng viên (ví dụ: `giangvien@truong.edu.vn`).
   - Đánh dấu tick vào ô **Mark email address as verified**.
   - **Temporary password:** Tự nhập một mật khẩu tạm thời đủ mạnh (gồm tối thiểu 8 ký tự, có chữ hoa, chữ thường, chữ số và ký tự đặc biệt). Tuyệt đối không dùng lại các mật khẩu demo cố định.
4. Bấm **Create user**.
*(Khi giảng viên đăng nhập lần đầu bằng tài khoản này, giao diện PWA sẽ tự động nhận diện thử thách `NEW_PASSWORD_REQUIRED` và hiển thị form yêu cầu giảng viên đổi mật khẩu cá nhân mới).*

---

## 💻 5. Cấu Hình Biến Môi Trường Frontend & Build Bản Production

### Bước 5.1: Cấu hình file `.env.production.local`
Để bảo vệ an toàn thông tin và không lưu bất kỳ Resource ID thật nào vào git, bạn hãy tạo file `frontend/.env.production.local` (file này đã được khai báo trong `.gitignore` nên tuyệt đối không bị commit lên repository):

Chuyển vào thư mục frontend:
```powershell
Set-Location -Path C:\dev\facepass-pwa\frontend
```

Tạo file `.env.production.local` và điền các giá trị thực tế lấy từ Outputs ở Bước 3.3:
```ini
VITE_USE_MOCK=false
VITE_API_URL=https://a1b2c3d4.execute-api.ap-southeast-1.amazonaws.com
VITE_COGNITO_REGION=ap-southeast-1
VITE_COGNITO_CLIENT_ID=1a2b3c4d5e6f7g8h9i0j
```

> ⚠️ **Lưu ý kiểm tra tên file trên Windows:** Trình soạn thảo Notepad thường tự động thêm đuôi `.txt` thành `.env.production.local.txt`, khiến Vite không nhận diện được biến môi trường. Chạy lệnh sau trong PowerShell để kiểm tra chính xác:
> ```powershell
> Get-ChildItem -Force frontend\.env*
> ```
> Đảm bảo file có tên chính xác là `.env.production.local` (không có đuôi `.txt`).

### Bước 5.2: Cài Đặt Dependencies & Build Gói Tĩnh
Nếu thư mục `node_modules` chưa có hoặc cần cài đặt mới sạch sẽ, hãy chạy `npm ci` trước khi build:

```powershell
Set-Location -Path C:\dev\facepass-pwa\frontend

# Chạy npm ci nếu chưa có node_modules
if (-not (Test-Path node_modules)) { npm ci }

# Bản của nhóm dùng cấu hình frontend/.env.aws
npm run build -- --mode aws
# Với stack khác, dùng npm run build sau khi cấu hình .env.production cho stack đó.
```
Lệnh sẽ biên dịch toàn bộ TypeScript, tối ưu hóa CSS, đóng gói Service Worker và xuất toàn bộ mã tĩnh vào thư mục `frontend/dist/`.

---

## ☁️ 6. Tải Lên S3, Invalidate Cache & Kiểm Tra Content-Type PWA

Sử dụng `FrontendBucketName` và `DistributionId` từ Outputs để đưa bản build mới nhất lên CDN:

```powershell
$FRONTEND_BUCKET = "facepass-frontend-123456789012-prod" # Thay bằng FrontendBucketName từ Outputs
$DISTRIBUTION_ID = "E1A2B3C4D5E6F7"                     # Thay bằng DistributionId từ Outputs
$CLOUDFRONT_DOMAIN = "d123456abcdef8.cloudfront.net"    # Thay bằng CloudFrontDomain từ Outputs

# 1. Đồng bộ toàn bộ nội dung thư mục dist/ lên S3 Frontend Bucket
aws s3 sync dist/ "s3://$FRONTEND_BUCKET" --delete --region ap-southeast-1

# 2. Xóa cache CloudFront để người dùng nhận ngay bản cập nhật mới nhất
aws cloudfront create-invalidation --distribution-id "$DISTRIBUTION_ID" --paths "/*"
```

### Kiểm Tra Bắt Buộc: Content-Type Của Service Worker & Manifest
Trên Windows, AWS CLI đôi khi nhận diện sai extension và gán `Content-Type` là `text/plain` hoặc `application/octet-stream` cho file `.js` hoặc `.webmanifest`. Khi đó, trình duyệt sẽ chặn không cho đăng ký Service Worker và tính năng cài đặt PWA sẽ không hoạt động.

Chạy lệnh kiểm tra:
```powershell
curl.exe -sI "https://$CLOUDFRONT_DOMAIN/sw.js" | findstr /i content-type
curl.exe -sI "https://$CLOUDFRONT_DOMAIN/manifest.webmanifest" | findstr /i content-type
```

> **Kết quả yêu cầu:**
> - `sw.js` phải có Content-Type chứa `javascript` (ví dụ: `application/javascript` hoặc `text/javascript`).
> - `manifest.webmanifest` phải có Content-Type chứa `json` hoặc `manifest` (ví dụ: `application/manifest+json`).

**Nếu Content-Type bị sai (ví dụ text/plain), upload lại với cờ chỉ định rõ:**
```powershell
# Upload lại sw.js với Content-Type chuẩn
aws s3 cp dist/sw.js "s3://$FRONTEND_BUCKET/sw.js" --content-type "application/javascript" --region ap-southeast-1

# Upload lại manifest.webmanifest với Content-Type chuẩn
aws s3 cp dist/manifest.webmanifest "s3://$FRONTEND_BUCKET/manifest.webmanifest" --content-type "application/manifest+json" --region ap-southeast-1

# Xóa cache cho 2 file vừa sửa
aws cloudfront create-invalidation --distribution-id "$DISTRIBUTION_ID" --paths "/sw.js" "/manifest.webmanifest"
```

---

## 📜 7. Xem Logs Giám Sát & Xử Lý Sự Cố (Troubleshooting)

### Các Lệnh Xem Logs Realtime Bằng SAM CLI:
Mở một cửa sổ PowerShell mới tại thư mục `backend/` để theo dõi logs trực tiếp khi ứng dụng hoạt động:

```powershell
Set-Location -Path C:\dev\facepass-pwa\backend

# Xem logs của hàm Điểm danh & Gửi Mail
sam logs -n AttendanceFunction --stack-name facepass-pwa-prod --tail

# Xem logs của hàm Đăng ký sinh trắc học
sam logs -n EnrollmentFunction --stack-name facepass-pwa-prod --tail

# Xem logs của hàm Quản lý sinh viên & Xóa GDPR
sam logs -n StudentsFunction --stack-name facepass-pwa-prod --tail

# Xem logs của hàm Lớp học & Rekognition Collection
sam logs -n ClassesFunction --stack-name facepass-pwa-prod --tail
```

### Xử Lý Các Sự Cố Phổ Biến:

1. **SES từ chối thư**. Kiểm tra danh tính người gửi và người nhận, vùng, quyền IAM và trạng thái sandbox.
2. **Thư đang chờ**. Mở chi tiết buổi học để theo dõi. Kiểm tra hàng đợi `AbsenceQueue`, hàng đợi lỗi `AbsenceDeadLetters` và log của `AbsenceWorker` nếu trạng thái không đổi.
3. **Lỗi CORS trên trình duyệt (`No 'Access-Control-Allow-Origin' header`):**
   - *Nguyên nhân:* Truy cập ứng dụng qua IP hoặc domain tùy chỉnh khác ngoài domain CloudFront được sinh ra trong stack hoặc `http://localhost:5173`.
   - *Cách khắc phục:* Luôn truy cập ứng dụng qua đường link HTTPS chính thức được cấp bởi `CloudFrontDomain`.
4. **Lỗi 401 Unauthorized:**
   - *Nguyên nhân:* JWT Token của giảng viên đã hết hạn (sau 60 phút), hoặc `VITE_COGNITO_CLIENT_ID` trong `.env.production.local` không khớp với `UserPoolClientId`.
   - *Cách khắc phục:* Đăng xuất và đăng nhập lại trên giao diện để nhận token mới.
5. **Lỗi 403 Forbidden khi thao tác dữ liệu:**
   - *Nguyên nhân:* Giảng viên đang cố gắng truy cập hoặc chỉnh sửa lớp học thuộc quyền sở hữu của một Giảng viên khác (quy tắc bảo mật phân quyền sở hữu lớp `verify_class_ownership`).

---

## 🧪 8. Thứ Tự Smoke Test Thực Tế & Cách Đọc Lỗi Khi Triển Khai Lần Đầu

Để kiểm chứng toàn diện luồng hoạt động thực tế trên hạ tầng AWS sau khi deploy, hãy thực hiện kiểm thử theo **đúng thứ tự 6 bước tuần tự** dưới đây:

### 1. Thứ Tự 6 Bước Smoke Test Luồng Nghiệp Vụ
1. **Bước 1: Đăng nhập Giảng viên (Cognito Login):**
   - *Thao tác:* Mở ứng dụng PWA qua tên miền `https://$CLOUDFRONT_DOMAIN`, đăng nhập bằng tài khoản Giảng viên (đổi mật khẩu nếu là lần đầu).
   - *Theo dõi logs:*
     ```powershell
     sam logs -n ClassesFunction --stack-name facepass-pwa-prod --tail
     ```
   - *Kỳ vọng:* Nhận được JWT Token hợp lệ, chuyển hướng vào màn hình Quản lý Lớp học.
2. **Bước 2: Tạo Lớp học Mới (`CreateCollection`):**
   - *Thao tác:* Bấm nút "Thêm Lớp Học", nhập tên lớp (ví dụ: `Điện toán đám mây - Nhóm 1`).
   - *Theo dõi logs:*
     ```powershell
     sam logs -n ClassesFunction --stack-name facepass-pwa-prod --tail
     ```
   - *Kỳ vọng:* DynamoDB lưu bản ghi lớp trước (với `attribute_not_exists(classId)`), sau đó Amazon Rekognition tạo collection `facepass-<classId>`. Trả về `HTTP 201`.
3. **Bước 3: Thêm Sinh Viên Vào Lớp:**
   - *Thao tác:* Chọn lớp vừa tạo, bấm "Thêm sinh viên" (hoặc import CSV). Nhập MSSV, họ tên và địa chỉ email thật của sinh viên.
   - *Theo dõi logs:*
     ```powershell
     sam logs -n StudentsFunction --stack-name facepass-pwa-prod --tail
     ```
   - *Kỳ vọng:* Danh sách sinh viên được lưu vào DynamoDB `facepass-students-prod`.
4. **Bước 4: Đăng Ký Khuôn Mặt Sinh Viên (`DetectFaces`, `IndexFaces`):**
   - *Thao tác:* Bấm vào sinh viên -> Tích chọn cam kết đồng ý thu thập dữ liệu sinh trắc học -> Chụp ảnh chân dung rõ mặt -> Bấm "Đăng ký khuôn mặt".
   - *Theo dõi logs:*
     ```powershell
     sam logs -n EnrollmentFunction --stack-name facepass-pwa-prod --tail
     ```
   - *Kỳ vọng:* Client nhận URL Presigned POST và tải ảnh lên S3; Lambda gọi `DetectFaces` kiểm tra chất lượng và `IndexFaces` lưu vector vào collection; trong khối `finally`, **ảnh thô lập tức bị xóa vĩnh viễn khỏi S3**. Vào S3 Console kiểm tra bucket `PhotoStorageBucket`: thư mục `enrollments/` phải hoàn toàn rỗng.
5. **Bước 5: Điểm Danh Bằng Ảnh Góc Rộng Cả Lớp (`SearchFacesByImage`):**
   - *Thao tác:* Vào trang "Điểm danh" -> Chụp ảnh tập thể lớp học -> Bấm "Bắt đầu nhận diện".
   - *Theo dõi logs:*
     ```powershell
     sam logs -n AttendanceFunction --stack-name facepass-pwa-prod --tail
     ```
   - *Kỳ vọng:* Lambda phát hiện tất cả khuôn mặt, cắt ảnh từng mặt với +20% padding bằng Pillow, gọi `SearchFacesByImage` đối soát với collection và phân nhóm: Có mặt (>= 90%), Cần xác nhận (80 - 89.9%), Vắng mặt.
6. **Xác nhận điểm danh và gửi cảnh báo qua SES**
   - *Thao tác:* Giảng viên kiểm tra danh sách, xác nhận các sinh viên cần đối soát -> Bấm "Xác nhận & Gửi thông báo".
   - *Theo dõi logs:*
     ```powershell
     sam logs -n AttendanceFunction --stack-name facepass-pwa-prod --tail
     sam logs -n AbsenceWorker --stack-name facepass-pwa-prod --tail
     ```
   - Một người vắng được xử lý trực tiếp. Nếu có nhiều người vắng, SQS chuyển từng yêu cầu tới Lambda. Địa chỉ nhận lấy từ danh sách lớp. Mỗi thư chỉ có một người nhận. Trạng thái `sent` và log `SES_ACCEPTED` cho biết SES đã cấp mã thư. Cần kiểm tra hộp thư hoặc sự kiện delivery để xác nhận thư đã tới nơi.

---

### 2. Bảng Tra Cứu Lỗi AWS & Cách Đọc Chẩn Đoán Thực Tế
Khi kiểm tra logs JSON qua `sam logs`, sử dụng bảng sau để xác định chính xác nguyên nhân và cách khắc phục:

| Mã Lỗi (`awsErrorCode` / Exception) | Ngữ Cảnh (`awsOperation` / Thành Phần) | Nguyên Nhân Cốt Lõi | Cách Khắc Phục Chi Tiết |
| :--- | :--- | :--- | :--- |
| `AccessDeniedException` | `DetectFaces`, `IndexFaces`, `SearchFacesByImage` | IAM Role của Lambda Function thiếu quyền thao tác Rekognition. | Kiểm tra `backend/template.yaml` tại `EnrollmentFunction` hoặc `AttendancePhotoFunction` xem IAM statement cho Rekognition đã áp dụng đúng chưa. |
| `SES_REJECTED` | SendEmail | Địa chỉ chưa xác minh hoặc vượt hạn mức | Kiểm tra SES trong đúng vùng và thử lại từng thư lỗi trong chi tiết buổi học. |
| `ResourceNotFoundException` | `SearchFacesByImage` / `DeleteFaces` | Thiếu Rekognition Collection của lớp học. | Lớp học chưa được tạo đúng quy trình hoặc collection `facepass-<classId>` đã bị xóa thủ công. Hãy tạo lớp học mới trên giao diện. |
| Lỗi CORS khi upload ảnh (`CORS error` / `403 Forbidden`) | Presigned POST lên S3 | URL Presigned POST thiếu hoặc sai tên Region (`ap-southeast-1`). | Đảm bảo client S3 trong handler khởi tạo với `Config(region_name=AWS_REGION, signature_version="s3v4")` và `endpoint_url="https://s3.ap-southeast-1.amazonaws.com"`. |
| `HTTP 429 Too Many Requests` | API Gateway Rate Limiting | Vượt quá giới hạn Throttling `20/10` (Burst 20, Rate 10 req/s). | Throttling đang bảo vệ hệ thống khỏi quá tải. **Giao diện (UI) hiển thị thông báo: "Hệ thống đang bận, vui lòng thử lại sau giây lát"** thay vì báo lỗi chung. |

---

## 🧹 9. Quy Trình Dọn Dẹp Toàn Diện Tránh Phát Sinh Chi Phí (Clean-Up / Teardown)

Khi môn học kết thúc hoặc không còn nhu cầu sử dụng, để đưa chi phí vận hành về 0 đồng và xóa toàn bộ dữ liệu:

### Bước 1: Xóa các Rekognition Collection
Liệt kê và xóa các collection nhận diện khuôn mặt của các lớp:
```powershell
# Liệt kê danh sách collections
aws rekognition list-collections --region ap-southeast-1

# Xóa từng collection (ví dụ: facepass-cls-01)
aws rekognition delete-collection --collection-id "facepass-cls-01" --region ap-southeast-1
```

### Bước 2: Làm Rỗng 2 S3 Bucket (Kiểm tra Versioning)
CloudFormation sẽ không thể xóa S3 Bucket nếu bên trong bucket còn chứa đối tượng. Mặc định template không bật tính năng Versioning:

```powershell
$FRONTEND_BUCKET = "facepass-frontend-123456789012-prod"
$PHOTO_BUCKET = "facepass-photos-123456789012-prod"

aws s3 rm "s3://$FRONTEND_BUCKET" --recursive --region ap-southeast-1
aws s3 rm "s3://$PHOTO_BUCKET" --recursive --region ap-southeast-1
```
> **Lưu ý về Bucket Versioning:** Nếu bạn đã bật thủ công tính năng Versioning trên AWS Console, lệnh `s3 rm` thông thường chỉ tạo delete-marker và không xóa sạch các phiên bản cũ. Trong trường hợp đó, bạn vào AWS S3 Console -> chọn từng bucket -> nhấn nút **Empty** -> gõ chữ *permanently delete* để xóa sạch toàn bộ các phiên bản.

### Bước 3. Kiểm tra danh tính SES

Giữ lại danh tính nếu còn dịch vụ khác dùng để gửi thư.

### Bước 4: Xóa Các CloudWatch Log Groups
Kiểm tra cấu hình `FunctionName` trong template bằng lệnh:
```powershell
Select-String -Path backend\template.yaml -Pattern "FunctionName|DeletionPolicy|Versioning"
```
Xác nhận tên các hàm đã khớp đúng với danh sách `$FUNCTIONS` bên dưới và thực thi xóa sạch logs:
```powershell
$FUNCTIONS = @(
  "facepass-classes-prod",
  "facepass-students-prod",
  "facepass-enrollment-prod",
  "facepass-attendance-prod"
)

foreach ($fn in $FUNCTIONS) {
  aws logs delete-log-group --log-group-name "/aws/lambda/$fn" --region ap-southeast-1 2>$null
}
```

### Bước 5: Kiểm Tra DeletionPolicy & Xóa Stack Bằng SAM CLI
Trong `backend/template.yaml`, toàn bộ các tài nguyên DynamoDB, Cognito, API Gateway, CloudFront và S3 đều **không đặt `DeletionPolicy: Retain`** (toàn bộ sẽ tự động được xóa đồng bộ cùng CloudFormation Stack).

Thực hiện xóa toàn bộ hạ tầng:
```powershell
Set-Location -Path C:\dev\facepass-pwa\backend
sam delete --stack-name facepass-pwa-prod --region ap-southeast-1 --no-prompts
```

### Bước 6: Kiểm Tra Xác Nhận Cuối Cùng
Chạy lệnh kiểm tra xác nhận stack đã biến mất khỏi CloudFormation:
```powershell
aws cloudformation describe-stacks --stack-name facepass-pwa-prod --region ap-southeast-1
```
> **Kết quả mong đợi:** AWS CLI trả về thông báo lỗi:  
> `ValidationError: Stack with id facepass-pwa-prod does not exist.`  
>
> ⚠️ **Khuyến nghị tài chính:** Hãy **kiểm tra lại trang AWS Billing & Cost Management sau 1–2 ngày** để chắc chắn chi phí đã dừng phát sinh từ bất kỳ dịch vụ hay tài nguyên ngầm nào.

### Bước 7: Xóa Vĩnh Viễn AWS Access Key
Để triệt tiêu hoàn toàn mọi rủi ro rò rỉ thông tin xác thực sau khi hoàn thành môn học:
1. Đăng nhập AWS IAM Console -> chọn mục **Users** -> bấm vào user của bạn (`facepass-deployer`).
2. Chuyển sang tab **Security credentials** -> cuộn xuống mục **Access keys**.
3. Bấm vào nút hành động của Access Key -> chọn **Delete** để xóa vĩnh viễn key.
*(Chính sách thống nhất: Đặt **Inactive** khi tạm dừng/không sử dụng, và **Xóa vĩnh viễn (Delete)** ngay sau khi hoàn tất dọn dẹp).*

---

## ⚠️ 10. Giới Hạn Đã Biết (Known Limitations)

1. **Hạn mức gửi thư**
   Theo dõi hạn mức trên SES Account dashboard. Trạng thái sandbox áp dụng riêng cho từng vùng.
2. **Thời gian chờ của HTTP API Gateway (30s Timeout):**  
   AWS HTTP API Gateway v2 quy định thời gian chờ kết nối tối đa cố định là 30 giây (không thể tăng). Do đó, Lambda Function xử lý ảnh được thiết lập timeout 25 giây để chủ động hoàn thành hoặc trả lỗi trước khi Gateway ngắt kết nối.
3. **Yêu cầu chất lượng ảnh chụp điểm danh:**  
   Ảnh tập thể cần được chụp bằng camera sau với độ phân giải khuyến nghị từ Full HD (1920x1080) đến 2560px, đủ ánh sáng và sinh viên hướng mặt về phía ống kính để Amazon Rekognition đạt độ tương đồng nhận diện cao nhất (>= 80%).
4. **Thời hạn của Access Token Cognito:**  
   Theo tiêu chuẩn bảo mật danh tính, Access Token và ID Token của giảng viên có thời hạn sống tối đa là 60 phút. Khi hết hạn, giảng viên chỉ cần đăng nhập lại để nhận token mới.
5. **Trường hợp hiếm có thể gửi trùng email khi ghi nhận trạng thái thất bại:**  
   Nếu SES đã nhận thư nhưng Lambda chưa ghi được kết quả vào DynamoDB, gửi lại có thể tạo thư trùng. Kiểm tra lịch sử gửi trước khi thử lại một bản ghi bị kẹt ở `processing`.
6. **Chưa có cơ chế phát hiện sự sống (Liveness Detection):**  
   Hệ thống hiện chụp ảnh tĩnh và đối chiếu trực tiếp qua Amazon Rekognition mà chưa tích hợp kiểm tra cử động thực tế (Face Liveness / Challenge-Response). Do đó, ảnh in sẵn trên giấy hoặc hiển thị qua màn hình video điện thoại có thể qua mặt hệ thống nếu không có sự giám sát trực tiếp của giảng viên trong lớp.
7. **Độ chính xác nhận diện thực tế chưa được kiểm chứng trong lớp học thật:**  
   Ngưỡng 90% (Có mặt) và 80% (Cần xác nhận) là các giá trị khởi điểm theo thiết kế, chưa được kiểm chứng trên ảnh lớp thật mà mới chỉ chạy qua dữ liệu giả lập (mock). Trong môi trường giảng đường thực tế, cần chụp thử thực tế trên lớp học thật và tinh chỉnh lại các ngưỡng cho phù hợp. Giảng viên luôn cần kiểm tra, rà soát trực quan trên danh sách trước khi gửi thông báo chính thức.

---

## 🔒 11. Báo Cáo Rà Soát IAM & Quyền Hạn Tối Thiểu (Least Privilege)

Toàn bộ các tài nguyên và IAM Statement trong `backend/template.yaml` tuân thủ nguyên tắc đặc quyền tối thiểu. `Resource: "*"` chỉ xuất hiện ở đúng **3 vị trí bắt buộc theo đặc tả kỹ thuật của AWS**:
1. **`EnrollmentFunction` - `rekognition:DetectFaces`:** Theo tài liệu *AWS Service Authorization Reference*, action `DetectFaces` thao tác trực tiếp trên dữ liệu byte ảnh thô và không hỗ trợ phân quyền ở cấp độ collection (`Resource-level permissions: None`), bắt buộc phải dùng `Resource: "*"`.
2. **`AttendancePhotoFunction` - `rekognition:DetectFaces`:** Tương tự như trên, dùng để phát hiện và định vị các khuôn mặt trong ảnh tập thể trước khi cắt ảnh.
3. `AttendanceFunction` và `AbsenceWorker` chỉ có quyền `ses:SendEmail` từ danh tính cấu hình trong `SenderEmail`. Hàng đợi chỉ chứa mã lớp, buổi học và sinh viên.

**Cấu hình giới hạn tốc độ (API Gateway Throttling):**
`HttpApiGateway` được thiết lập `DefaultRouteSettings` ở cấp Stage `$default` với `ThrottlingRateLimit: 10` (requests/s) và `ThrottlingBurstLimit: 20` để chống tấn công từ chối dịch vụ (DoS), đồng thời không đặt `ReservedConcurrentExecutions` trên Lambda để tránh lỗi cạn kiệt quota trên các tài khoản AWS mới.

**CORS Bucket Ảnh (`PhotoStorageBucket`):**
CORS của bucket ảnh chỉ cho phép duy nhất `AllowedMethods: [POST]` phục vụ trực tiếp cho upload bằng Presigned POST từ trình duyệt, triệt tiêu nguy cơ tải về trái phép hoặc ghi đè từ bên ngoài.
