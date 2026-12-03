# Kiến trúc FacePass PWA

Mô tả mã hiện có trước deploy; không xác nhận hạ tầng đã tồn tại trên AWS. Runtime/kiến trúc khai báo Python 3.12/x86_64 và bốn handler, nguồn [template.yaml:22](../backend/template.yaml#L22), [template.yaml:303](../backend/template.yaml#L303).

```mermaid
flowchart LR
    User[Giảng viên / PWA] --> CDN[CloudFront + OAC]
    CDN --> Static[S3 frontend private]
    User --> Cognito[Cognito User Pool]
    Cognito --> Memory[JWT trong React memory]
    Memory --> API[HTTP API / JWT authorizer]
    API --> Classes[Classes Lambda]
    API --> Students[Students Lambda]
    API --> Enrollment[Enrollment Lambda]
    API --> Attendance[Attendance Lambda]
    Classes --> DDB[(DynamoDB 4 bảng)]
    Students --> DDB
    Enrollment --> DDB
    Attendance --> DDB
    User -->|Presigned POST JPEG| Photos[S3 ảnh tạm private]
    Photos --> Enrollment
    Photos --> Attendance
    Classes --> Rek[Rekognition collection theo lớp]
    Students --> Rek
    Enrollment --> Rek
    Attendance -->|Detect / crop Pillow / search| Rek
    Attendance --> SSM[SSM SecureString]
    Attendance --> SMTP[Gmail SMTP STARTTLS]
```

Các cạnh phản ánh [template.yaml:47](../backend/template.yaml#L47), [template.yaml:84](../backend/template.yaml#L84), [template.yaml:182](../backend/template.yaml#L182), [template.yaml:235](../backend/template.yaml#L235), [enrollment_handler.py:29](../backend/src/handlers/enrollment_handler.py#L29), [attendance.py:11](../backend/src/common/attendance.py#L11), [mailer.py:53](../backend/src/common/mailer.py#L53). CloudFront chỉ phục vụ S3; request API đi trực tiếp ApiUrl đã đặt khi build, chưa có CloudFront API proxy. [api.ts:14](../frontend/src/services/api.ts#L14).

## Đăng ký

1. Giảng viên là chủ lớp, sinh viên tồn tại; xác nhận consent có version và thời điểm hợp lệ. Thêm/import danh sách chưa tạo consent. [enrollment_handler.py:29](../backend/src/handlers/enrollment_handler.py#L29), [operations.py:35](../backend/src/common/operations.py#L35), [dynamodb.py:91](../backend/src/common/dynamodb.py#L91).
2. Mỗi ảnh trong 2–3 mẫu có Presigned POST riêng: JPEG, 1 KB–5 MB, 300 giây, key teacher/class/student/operation/sample. Frontend upload mọi ảnh, không còn chỉ ảnh đầu. [enrollment_handler.py:29](../backend/src/handlers/enrollment_handler.py#L29), [FaceEnrollmentModal.tsx:77](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L77).
3. Khóa điều kiện trên hồ sơ, đọc snapshot mới nhất; DetectFaces đúng một mặt, brightness/sharpness ≥30, IndexFaces MaxFaces=1 và ExternalImageId=studentId cho từng ảnh. Lưu IDs/receipt sau batch. [dynamodb.py:223](../backend/src/common/dynamodb.py#L223), [rekognition.py:41](../backend/src/common/rekognition.py#L41), [enrollment_handler.py:95](../backend/src/handlers/enrollment_handler.py#L95).
4. Lỗi đã rõ kết quả: rollback vector mới biết được, giữ vector cũ. Timeout chưa rõ IndexFaces/commit: giữ trạng thái để đối soát; không index lặp mù. Xóa ảnh best effort trong finally, trả cờ purge đúng mức xác minh. [enrollment_handler.py:95](../backend/src/handlers/enrollment_handler.py#L95), [operations.py:58](../backend/src/common/operations.py#L58).

## Điểm danh và mail

```mermaid
stateDiagram-v2
    [*] --> scanning: nhận batch / claim session
    scanning --> draft: mọi ảnh xử lý thành công
    scanning --> scan_failed: lỗi dịch vụ / ảnh / giới hạn
    draft --> confirming: đủ sinh viên / hết uncertain / khóa digest
    confirming --> confirming: resume cùng digest sau lease 120s
    confirming --> confirmed: ghi đủ attendance
    confirmed --> confirmed: retry cùng quyết định / xử lý mail riêng
```

Trạng thái và lease ở [dynamodb.py:294](../backend/src/common/dynamodb.py#L294), [dynamodb.py:323](../backend/src/common/dynamodb.py#L323), xử lý [attendance.py:11](../backend/src/common/attendance.py#L11), [attendance.py:92](../backend/src/common/attendance.py#L92). Lambda bị kill có thể giữ scanning/confirming; không có worker tự sửa trạng thái. Scan lỗi cần lượt mới; confirming có thể resume cùng payload sau lease.

- Đọc 1–4 ảnh, DetectFaces/crop +20% từng mặt rồi search ngưỡng 80; gộp theo studentId lấy điểm cao nhất. ≥90 present, còn match dưới 90 uncertain, enrolled không match absent; không có mẫu hợp lệ thì uncertain/manual. Không coi lỗi AWS là không match; không có mặt trong ảnh trả lỗi thay vì tất cả vắng. [attendance.py:11](../backend/src/common/attendance.py#L11), [rekognition.py:139](../backend/src/common/rekognition.py#L139), [rekognition.py:167](../backend/src/common/rekognition.py#L167).
- Session ID chốt được namespace theo class/upload ID bằng UUIDv5 vì Attendance dùng sessionId làm partition key. Key ảnh vẫn ràng buộc teacher/class/upload ID; không dùng ID upload tạm để confirm. [attendance.py:11](../backend/src/common/attendance.py#L11), [template.yaml:163](../backend/template.yaml#L163).
- Confirm đủ roster, không trùng/uncertain; digest khóa quyết định. Tên/email/người xác nhận/điểm AI lấy từ server; client chỉ quyết định present/absent sau review. Khởi tạo row có điều kiện, không reset checkpoint sent/processing. [attendance.py:92](../backend/src/common/attendance.py#L92), [dynamodb.py:323](../backend/src/common/dynamodb.py#L323), [dynamodb.py:336](../backend/src/common/dynamodb.py#L336).
- Xác nhận điểm danh bền vững trước gửi thư. Nếu ít thời gian, email còn pending để retry riêng. Mỗi người nhận có khóa/checkpoint; sent nghĩa SMTP accept, không chứng minh Inbox đã nhận. SMTP ngắt khi đang gửi tạo delivery_unknown, không có auto retry; crash sau accept/trước checkpoint vẫn có thể gây trùng khi reclaim processing. Không cam kết exactly-once. [attendance.py:92](../backend/src/common/attendance.py#L92), [mailer.py:100](../backend/src/common/mailer.py#L100), [attendance_handler.py:45](../backend/src/handlers/attendance_handler.py#L45).

## Quyết định bảo mật và giới hạn

| Cơ chế có thật | Giới hạn |
| --- | --- |
| JWT authorizer + ownership lớp | JWT enforcement dựa API Gateway; fallback danh tính dev trong auth.py không phải cơ chế auth production. [template.yaml:107](../backend/template.yaml#L107), [auth.py:10](../backend/src/common/auth.py#L10). |
| Token memory | Không thêm persistent browser storage; reload mất phiên. [AuthContext.tsx:24](../frontend/src/context/AuthContext.tsx#L24). |
| Bucket private, SSE-S3, Presigned POST, finally purge, lifecycle | Không đảm bảo xóa tức thì khi AWS lỗi/kill hoặc upload bỏ dở; versioning ngoài template cần quy trình riêng. [template.yaml:182](../backend/template.yaml#L182), [operations.py:58](../backend/src/common/operations.py#L58). |
| Consent/thu hồi/khóa xóa | Lịch sử học vụ và bản CSV/mail vẫn cần chính sách giữ/xóa; chưa chứng nhận GDPR. [DATA_POLICY.md](DATA_POLICY.md), [students_handler.py:12](../backend/src/handlers/students_handler.py#L12). |
| IAM theo function, collection prefix facepass-*; SSM SecureString, TLS, logger không message/PII | Chưa xác minh quyền account thực, SMTP hoặc retention logs trên cloud. [template.yaml:303](../backend/template.yaml#L303), [mailer.py:53](../backend/src/common/mailer.py#L53), [log_utils.py:24](../backend/src/common/log_utils.py#L24). |
| Workbox precache tài nguyên tĩnh và NetworkOnly API/ảnh | Offline không nhận diện/điểm danh thật. [vite.config.ts:43](../frontend/vite.config.ts#L43). |
| Ảnh tĩnh + review người dùng | Chưa có liveness, chống ảnh chụp lại, kiểm tra GPS; GEOFENCE_RADIUS_METERS chỉ là biến cấu hình. Ngưỡng similarity không phải độ chính xác đã đo. [template.yaml:41](../backend/template.yaml#L41), [attendance.py:11](../backend/src/common/attendance.py#L11). |

DynamoDB đọc đầy đủ pagination; batch quét bị giới hạn 60 khuôn mặt/300 KB và deadline Lambda. Không có queue/workflow gửi mail hay inference bất đồng bộ. Khả năng chịu tải và độ chính xác thật **(chưa xác minh)**, xem [DEMO_EVALUATION.md](DEMO_EVALUATION.md). [dynamodb.py:24](../backend/src/common/dynamodb.py#L24), [attendance.py:11](../backend/src/common/attendance.py#L11).
