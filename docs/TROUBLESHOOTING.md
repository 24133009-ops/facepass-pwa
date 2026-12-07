# Troubleshooting

> Migrated from the previous README. These are operator instructions, not evidence of deployment. See [DEPLOY.md](DEPLOY.md), [PRIVACY.md](PRIVACY.md) and [HARDENING_PROGRESS.md](HARDENING_PROGRESS.md) for current gates and limits. No commands in this document were executed against AWS during hardening.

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

1. **Gmail chặn đăng nhập (`535 5.7.8 Authentication credentials invalid`):**
   - *Nguyên nhân:* Mật khẩu ứng dụng (App Password) bị nhập sai, bị thu hồi trên Google Account, hoặc tài khoản Gmail chưa bật Xác minh 2 bước.
   - *Cách khắc phục:* Vào lại Google Account -> Bảo mật -> Tạo lại App Password 16 ký tự mới. Vào AWS Systems Manager Parameter Store tại Region `ap-southeast-1`, chỉnh sửa lại giá trị tham số `/facepass/gmail/app_password`.
2. **Google chặn đăng nhập từ IP máy chủ lạ (AWS Lambda):**
   - *Nguyên nhân:* Google phát hiện kết nối SMTP xuất phát từ dải IP của AWS Datacenter và tạm thời gắn cờ bảo mật.
   - *Cách khắc phục:* Đăng nhập vào chính hộp thư Gmail của tài khoản gửi (trên web), tìm email cảnh báo bảo mật từ Google ("Đã chặn nỗ lực đăng nhập"), bấm vào đường dẫn và chọn **"Đúng là tôi"** để xác nhận cấp quyền cho IP của Lambda.
   - *Lưu ý về hạn mức gửi:* Tài khoản Gmail cá nhân miễn phí có giới hạn gửi khoảng **100 – 500 emails/ngày**. Lưu ý không vượt quá hạn mức này.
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
6. **Bước 6: Xác Nhận Điểm Danh & Gửi Cảnh Báo Vắng (`SSM`, `SMTP Gmail`):**
   - *Thao tác:* Giảng viên kiểm tra danh sách, xác nhận các sinh viên cần đối soát -> Bấm "Xác nhận & Gửi thông báo".
   - *Theo dõi logs:*
     ```powershell
     sam logs -n AttendanceFunction --stack-name facepass-pwa-prod --tail
     ```
   - *Kỳ vọng:* Khóa nguyên tử DynamoDB kích hoạt chống gửi trùng lặp; Lambda lấy thông tin xác thực từ Parameter Store (giải mã `SecureString`), kết nối TLS tới `smtp.gmail.com:587` và gửi email cảnh báo vắng riêng cho từng sinh viên vắng. Kiểm tra hòm thư của sinh viên (Inbox hoặc Spam/Junk; nếu vào Spam, bấm "Not Spam").

---

### 2. Bảng Tra Cứu Lỗi AWS & Cách Đọc Chẩn Đoán Thực Tế
Khi kiểm tra logs JSON qua `sam logs`, sử dụng bảng sau để xác định chính xác nguyên nhân và cách khắc phục:

| Mã Lỗi (`awsErrorCode` / Exception) | Ngữ Cảnh (`awsOperation` / Thành Phần) | Nguyên Nhân Cốt Lõi | Cách Khắc Phục Chi Tiết |
| :--- | :--- | :--- | :--- |
| `AccessDeniedException` | `DetectFaces`, `IndexFaces`, `SearchFacesByImage` | IAM Role của Lambda Function thiếu quyền thao tác Rekognition. | Kiểm tra `backend/template.yaml` tại `EnrollmentFunction` hoặc `AttendanceFunction` xem IAM statement cho Rekognition đã áp dụng đúng chưa. |
| `ParameterNotFound` | `GetParameters` (SSM Parameter Store) | Sai tên tham số hoặc sai Region. | Kiểm tra xem 2 tham số `/facepass/gmail/username` và `/facepass/gmail/app_password` đã được tạo đúng tại vùng **Singapore (`ap-southeast-1`)** hay chưa. |
| `SMTPAuthenticationError` / `535 5.7.8` | `server.login` (SMTP Gmail) | Mật khẩu ứng dụng (App Password) sai hoặc tài khoản chưa bật 2FA. | Tạo lại App Password 16 ký tự mới trên Google Account, cập nhật lại tham số `/facepass/gmail/app_password` trong Parameter Store. |
| `ResourceNotFoundException` | `SearchFacesByImage` / `DeleteFaces` | Thiếu Rekognition Collection của lớp học. | Lớp học chưa được tạo đúng quy trình hoặc collection `facepass-<classId>` đã bị xóa thủ công. Hãy tạo lớp học mới trên giao diện. |
| Lỗi CORS khi upload ảnh (`CORS error` / `403 Forbidden`) | Presigned POST lên S3 | URL Presigned POST thiếu hoặc sai tên Region (`ap-southeast-1`). | Đảm bảo client S3 trong handler khởi tạo với `Config(region_name=AWS_REGION, signature_version="s3v4")` và `endpoint_url="https://s3.ap-southeast-1.amazonaws.com"`. |
| `HTTP 429 Too Many Requests` | API Gateway Rate Limiting | Vượt quá giới hạn Throttling `20/10` (Burst 20, Rate 10 req/s). | Throttling đang bảo vệ hệ thống khỏi quá tải. **Giao diện (UI) hiển thị thông báo: "Hệ thống đang bận, vui lòng thử lại sau giây lát"** thay vì báo lỗi chung. |

---
