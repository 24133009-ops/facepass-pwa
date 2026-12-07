# Deployment

> Migrated from the previous README. These are operator instructions, not evidence of deployment. See [DEPLOY.md](DEPLOY.md), [PRIVACY.md](PRIVACY.md) and [HARDENING_PROGRESS.md](HARDENING_PROGRESS.md) for current gates and limits. No commands in this document were executed against AWS during hardening.

## 🛠️ Chuẩn Bị Trước Khi Deploy (Các Bước Thực Hiện Thủ Công)

Trước khi thực hiện lệnh deploy, bạn cần tự chuẩn bị tài khoản và môi trường trên máy tính và trên AWS Management Console theo các bước sau:

### 1. Tài Khoản Gmail Riêng Cho Ứng Dụng & App Password
Để Lambda gửi email cảnh báo vắng qua SMTP Gmail an toàn mà không chứa bất kỳ secret nào trong mã nguồn, bạn cần tạo 2 tham số `SecureString` trên **AWS Systems Manager (SSM) Parameter Store**:
- **Tài khoản Gmail riêng:** Tuyệt đối không dùng tài khoản Gmail cá nhân chính chứa dữ liệu nhạy cảm. Hãy tạo một tài khoản Gmail riêng cho ứng dụng.
- **Bật Xác minh 2 bước:** Truy cập Google Account -> mục **Bảo mật (Security)** -> bật **Xác minh 2 bước (2-Step Verification)**.
- **Tạo App Password:** Vào mục **Mật khẩu ứng dụng (App passwords)** -> Tạo mật khẩu ứng dụng mới cho FacePass (chuỗi 16 ký tự).
- **Lưu vào Parameter Store Console (Vùng Singapore):**
  > ⚠️ **LƯU Ý QUAN TRỌNG:** Hãy chắc chắn bạn đã chọn đúng vùng **Singapore (`ap-southeast-1`)** ở thanh điều hướng trên cùng của AWS Management Console trước khi tạo tham số.
  - Tìm dịch vụ **Systems Manager** -> chọn mục **Parameter Store** (menu bên trái).
  - Tạo 2 tham số với Tier **Standard**, Type **`SecureString`** (KMS key: `alias/aws/ssm`):
    1. **Tham số 1:** Name: `/facepass/gmail/username` | Value: Địa chỉ Gmail của bạn (ví dụ: `teacher.facepass@gmail.com`).
    2. **Tham số 2:** Name: `/facepass/gmail/app_password` | Value: Dán trực tiếp chuỗi 16 ký tự App Password vừa tạo (viết liền không khoảng trắng).
  - **Nguyên tắc bảo mật:** Dán mật khẩu trực tiếp vào AWS Console; không gõ mật khẩu vào terminal và không lưu vào bất kỳ file nào trong dự án.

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
Chạy kịch bản kiểm tra tự động ở chế độ CHỈ ĐỌC để rà soát toàn bộ công cụ, thẩm quyền IAM, tham số SSM, và an toàn mã nguồn:
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\preflight.ps1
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
  @("POST","/api/classes/cls-01/attendance/scan"),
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

## 👤 4. Khởi Tạo Tài Khoản Giảng Viên Trong Cognito User Pool (Console)

Để đảm bảo tính bảo mật và kiểm soát truy cập, Cognito User Pool được cấu hình chặn tự do đăng ký:

> ⚠️ **LƯU Ý:** Đảm bảo bạn đang ở Region **Singapore (`ap-southeast-1`)** trên AWS Console.

1. Vào AWS Console -> chọn dịch vụ **Amazon Cognito** -> chọn mục **User Pools**.
2. Nhấn chọn User Pool có tên `facepass-pwa-users-prod`.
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

# Build gói tĩnh
npm run build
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
