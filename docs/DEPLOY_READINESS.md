# Sẵn sàng triển khai AWS cá nhân

Cập nhật ngày 03/12/2026 cho bản hardening trước deploy, kế thừa UI tại master e8ee743. **Chưa deploy, chưa chạy demo AWS hay xác nhận CI từ GitHub.** Bằng chứng local và phần còn thiếu ở [PREDEPLOY_STATUS.md](PREDEPLOY_STATUS.md). Không lấy số test pass làm bằng chứng độ chính xác nhận diện hay vận hành cloud.

## Tài nguyên và phần phải chuẩn bị

| Template tạo | Phải chuẩn bị/xác minh ngoài template | Nguồn |
| --- | --- | --- |
| Cognito User Pool + public app client, chỉ admin tạo user | Giảng viên, email, luồng mật khẩu tạm và quyền quản trị account | [template.yaml:72](../backend/template.yaml#L72) |
| HTTP API + JWT, CORS, throttling 10 request/s, burst 20 | Origin CloudFront thực, quota và quyền deploy IAM | [template.yaml:109](../backend/template.yaml#L109) |
| 4 DynamoDB on-demand: Classes, Students, Sessions, Attendance | Chính sách lưu lịch sử và dữ liệu demo đã được đồng ý | [template.yaml:144](../backend/template.yaml#L144), [DATA_POLICY.md](DATA_POLICY.md) |
| Bucket ảnh private/SSE-S3/lifecycle 1 ngày | Không bật versioning ngoài quy trình mà chưa sửa quy trình xóa; theo dõi purge lỗi | [template.yaml:210](../backend/template.yaml#L210), [operations.py:58](../backend/src/common/operations.py#L58) |
| Bucket frontend private, CloudFront/OAC | Build với API URL + Cognito client đúng; upload MIME đúng và HTTPS | [template.yaml:268](../backend/template.yaml#L268), [api.ts:14](../frontend/src/services/api.ts#L14) |
| 4 Lambda Python 3.12/x86_64, Pillow layer | Build Linux tương thích và kiểm thử Lambda thật; không dùng wheel Windows để deploy | [template.yaml:46](../backend/template.yaml#L46), [template.yaml:376](../backend/template.yaml#L376) |
| IAM execution role theo function | Quyền deploy tạo IAM/stack; không cần LabRole cá nhân. Enrollment thêm DeleteFaces để rollback batch | [template.yaml:390](../backend/template.yaml#L390), [template.yaml:484](../backend/template.yaml#L484) |
| Budget mặc định 5 USD, cảnh báo thực chi >80% | Email nhận cảnh báo, quyền Billing/Budgets; budget không tự dừng dịch vụ | [template.yaml:617](../backend/template.yaml#L617) |

Template **không tạo** Gmail credential. Chuẩn bị Gmail riêng/App Password và hai SSM SecureString tại ap-southeast-1: `/facepass/gmail/username`, `/facepass/gmail/app_password`. Khả năng decrypt bằng role Lambda, kết nối Gmail và hạn mức gửi **(chưa xác minh)**. Không ghi secret vào Git/terminal/bằng chứng. [template.yaml:61](../backend/template.yaml#L61), [mailer.py:53](../backend/src/common/mailer.py#L53).

Rekognition collection được ClassesFunction tạo khi thêm lớp, không phải resource collection trong CloudFormation. Log group và tham số SSM cũng chưa được template khai báo vòng đời riêng. [classes_handler.py:38](../backend/src/handlers/classes_handler.py#L38), [template.yaml:390](../backend/template.yaml#L390).

## Frontend /api là điểm cấu hình bắt buộc

`frontend/.env.production` vẫn đặt VITE_API_URL=/api. CloudFront chỉ có origin S3, **không có /api behavior chuyển tới API Gateway**. Vì vậy phải đặt VITE_API_URL bằng output ApiUrl của stack trong phiên build (không thêm /api lần nữa), cùng VITE_COGNITO_CLIENT_ID và VITE_COGNITO_REGION=ap-southeast-1. api.ts chuẩn hóa rồi nối /api. Không dùng mặc định /api trên CloudFront S3 và không coi HTML trả về là API thành công. Phương án khác là bổ sung API origin/behavior theo nhiệm vụ riêng; bản này chưa thêm. [frontend/.env.production:1](../frontend/.env.production#L1), [template.yaml:291](../backend/template.yaml#L291), [api.ts:14](../frontend/src/services/api.ts#L14).

## Outputs dùng ở đâu

| Output | Dùng trong runbook | Nguồn |
| --- | --- | --- |
| ApiUrl | Build VITE_API_URL; smoke test 14 route | [template.yaml:638](../backend/template.yaml#L638) |
| UserPoolId | Tạo giảng viên Cognito | [template.yaml:641](../backend/template.yaml#L641) |
| UserPoolClientId | Build VITE_COGNITO_CLIENT_ID | [template.yaml:644](../backend/template.yaml#L644) |
| FrontendBucketName | Upload frontend; dọn bucket trước sam delete | [template.yaml:647](../backend/template.yaml#L647) |
| DistributionId | Chờ CloudFront deploy, invalidation | [template.yaml:650](../backend/template.yaml#L650) |
| CloudFrontDomain | HTTPS, kiểm tra Origin/CORS và cài PWA | [template.yaml:653](../backend/template.yaml#L653) |
| PhotoBucketName | Kiểm tra purge, lifecycle và teardown | [template.yaml:656](../backend/template.yaml#L656) |

## Vùng, tài khoản, đối chiếu sandbox

Backend client ưu tiên AWS_REGION, fallback Singapore; ARN/bucket dùng AWS::Region/AWS::AccountId, không có số tài khoản thật ghi cứng. Bucket gồm AccountId/Stage nhưng không có region nên vẫn có thể trùng khi dùng cùng Stage ở nhiều vùng. SSM path không có Stage nên các môi trường có thể dùng chung credential. Frontend Cognito region cần đặt trong build. [template.yaml:54](../backend/template.yaml#L54), [template.yaml:213](../backend/template.yaml#L213), [template.yaml:271](../backend/template.yaml#L271), [api.ts:17](../frontend/src/services/api.ts#L17).

Đối chiếu chỉ bằng git show/diff với `sandbox@073e76b`, không merge sandbox: mô tả sandbox ghi us-east-1 (dòng 5), bốn function dùng LabRole (dòng 304,333,362,387); bản cá nhân dùng Policies để SAM tạo role và có Budget. Lệnh kiểm tra lại:

```powershell
git show 073e76b:backend/template.yaml
git diff 073e76b -- backend/template.yaml
```

Nguồn bản hiện tại: [template.yaml:5](../backend/template.yaml#L5), [template.yaml:390](../backend/template.yaml#L390), [template.yaml:428](../backend/template.yaml#L428), [template.yaml:466](../backend/template.yaml#L466), [template.yaml:509](../backend/template.yaml#L509). Không suy từ dòng Description rằng stack tự chọn region; region là lựa chọn của người deploy.

## Đa ảnh và giới hạn hiện tại

Đã chọn phương án batch thật: frontend upload toàn bộ 2–3 ảnh enrollment, key riêng theo teacher/class/student/operation/sample; backend index từng ảnh, lưu receipt và rollback vector mới khi lỗi đã rõ kết quả. Single-image contract cũ vẫn nhận để tương thích; luồng giao diện hiện dùng batch. [FaceEnrollmentModal.tsx:77](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L77), [enrollment_handler.py:30](../backend/src/handlers/enrollment_handler.py#L30).

Attendance xử lý 1–4 ảnh, gộp similarity cao nhất và dùng session ID chốt do server suy ra theo lớp để tránh trùng partition Attendance giữa hai lớp. Luôn lấy sessionId từ **kết quả scan** để confirm/retry/history, không dùng ID upload tạm. Nếu bất kỳ ảnh/service lỗi thì không trả kết quả vắng một phần; không có mẫu phải review thủ công. [AttendanceScanModal.tsx:58](../frontend/src/components/attendance/AttendanceScanModal.tsx#L58), [attendance.py:13](../backend/src/common/attendance.py#L13).

Các phương án mở rộng chỉ phân tích: (1) giữ batch đồng bộ như hiện tại cho demo nhỏ; (2) chuyển queue/workflow bất đồng bộ và job status khi cần lớp lớn; (3) hỗ trợ thay toàn bộ bộ mẫu thay vì thêm tới giới hạn 9, cần quy trình giữ/xóa vector cũ sau commit. Cần thay tương ứng common/attendance.py, dynamodb.py, enrollment_handler.py, api.ts và template/workflow nếu thêm queue. Chưa có queue hay exactly-once xuyên DynamoDB/Rekognition/SMTP. [attendance.py:13](../backend/src/common/attendance.py#L13), [enrollment_handler.py:96](../backend/src/handlers/enrollment_handler.py#L96), [template.yaml:509](../backend/template.yaml#L509).

## Chi phí và dọn dẹp

Có thể phát sinh phí Rekognition theo các lượt detect/search/index, lưu vector, Lambda, DynamoDB, S3, CloudFront, logs và các dịch vụ template khác. Nhiều góc ảnh làm tăng số lượt gọi; budget chỉ cảnh báo, không chặn tổng tiền. Giá, free tier/credits và hóa đơn account **(chưa xác minh)**; không hứa demo miễn phí hay chỉ tốn tối đa 5 USD. [attendance.py:13](../backend/src/common/attendance.py#L13), [template.yaml:617](../backend/template.yaml#L617).

Teardown theo [DEPLOY.md](DEPLOY.md): ghi inventory collection trước khi mất bảng lớp, xóa đúng collection của đợt demo, làm rỗng hai bucket (cả versions/delete markers nếu đã bật versioning), rồi sam delete đúng account/profile/region. Kiểm tra log groups, layer versions được giữ, artifact bucket và SSM credential dùng riêng; không xóa tài nguyên chung. Collection do handler tạo không mặc định bị sam delete xóa. [classes_handler.py:38](../backend/src/handlers/classes_handler.py#L38), [template.yaml:210](../backend/template.yaml#L210), [template.yaml:376](../backend/template.yaml#L376).

## Cổng còn thiếu trước công bố sẵn sàng

- CI GitHub Linux Python 3.12 xanh trên commit cuối: **(chưa xác minh)**, vì không push trong nhiệm vụ này.
- SAM build container/Lambda Linux thực, IAM/Cognito/CORS/SSM/Gmail/CloudFront và PWA thật: **(chưa xác minh)**.
- Độ chính xác, latency, quy mô lớp và chi phí thực: **(chưa xác minh)**; dùng [DEMO_EVALUATION.md](DEMO_EVALUATION.md), không dùng mock thay số liệu.
- Hạn giữ lịch sử, căn cứ consent, người phê duyệt xóa/đối soát và tiêu chí nghiệm thu: **cần nhóm xác nhận** trong [DATA_POLICY.md](DATA_POLICY.md).
