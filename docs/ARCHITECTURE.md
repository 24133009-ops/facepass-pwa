# Kiến trúc FacePass PWA

## Quyết định thiết kế và bản hardening portfolio

| Lựa chọn | Lý do và đánh đổi |
| --- | --- |
| SAM/serverless | API và tác vụ theo lượt điểm danh phù hợp đóng gói IaC/Lambda, giảm phần quản trị máy chủ cho đồ án. Đổi lại có cold start, quota và timeout 25 giây; chưa có benchmark tải để tuyên bố ưu thế chi phí. |
| Presigned POST | Browser upload trực tiếp S3, không mang payload ảnh lớn qua API Gateway; server cấp đúng key/type/size/expiry, Lambda vẫn kiểm MIME/magic/decode/pixel cap. URL còn hiệu lực có thể replay tới cùng key. |
| Rekognition thay mô hình tự huấn luyện | Dùng DetectFaces/crop/search theo collection lớp; nhóm cần đánh giá ngưỡng trên dataset độc lập, không lấy similarity làm accuracy. Cấu hình tập trung ở common/recognition_config.py. |
| Gmail SMTP + SSM thay SES | Phù hợp phạm vi bài tập với Gmail gửi riêng và credential SecureString, không triển khai thêm SES identity/sandbox trong repo. Đánh đổi là giới hạn nhà cung cấp/độ trễ SMTP và không exactly-once; production cần đánh giá SES/queue theo yêu cầu thực tế. Đây là lý do thiết kế trình bày, không khẳng định SES không dùng được hoặc đắt hơn. |
| Review bằng người + audit | Ambiguity và trùng identity cùng ảnh tạo cờ, ép uncertain, bắt acknowledgement. Ảnh review chỉ memory; DynamoDB lưu actor/time/changes/flags. Không có kho audit WORM; không ngăn giảng viên cố tình chốt sai. |
| TTL chỉ dữ liệu tạm | Sessions chưa chốt có expiresAt; claim confirm bỏ TTL trước ghi attendance. Lịch sử/audit đã chốt không tự mất sau một ngày, nhưng cần chính sách giữ/xóa của trường. |
| Security headers ở CloudFront | CSP/HSTS/nosniff/DENY/no-referrer, nguồn kết nối giới hạn. ApiConnectOrigin tách parameter tránh vòng phụ thuộc với API/Lambda/CloudFront; cần thu hẹp origin API sau deploy đầu. |

Nguồn hiện hành: backend/template.yaml, common/images.py, recognition_config.py, attendance.py, dynamodb.py và mailer.py. [Quyền riêng tư](PRIVACY.md), [threat model](THREAT_MODEL.md), [đánh giá](EVALUATION_PROTOCOL.md), [tiến độ kiểm chứng](HARDENING_PROGRESS.md). Sơ đồ/luồng dưới đây kế thừa thiết kế trước, bổ sung các cơ chế hardening nêu trên.

Mô tả mã hiện có trước deploy; không xác nhận hạ tầng đã tồn tại trên AWS. Runtime/kiến trúc khai báo Python 3.12/x86_64 và bốn handler, nguồn [template.yaml:46](../backend/template.yaml#L46), [template.yaml:390](../backend/template.yaml#L390).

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

Các cạnh phản ánh [template.yaml:72](../backend/template.yaml#L72), [template.yaml:109](../backend/template.yaml#L109), [template.yaml:210](../backend/template.yaml#L210), [template.yaml:291](../backend/template.yaml#L291), [enrollment_handler.py:30](../backend/src/handlers/enrollment_handler.py#L30), [attendance.py:13](../backend/src/common/attendance.py#L13), [mailer.py:53](../backend/src/common/mailer.py#L53). CloudFront chỉ phục vụ S3; request API đi trực tiếp ApiUrl đã đặt khi build, chưa có CloudFront API proxy. [api.ts:14](../frontend/src/services/api.ts#L14).

## Đăng ký

1. Giảng viên là chủ lớp, sinh viên tồn tại; xác nhận consent có version và thời điểm hợp lệ. Thêm/import danh sách chưa tạo consent. [enrollment_handler.py:30](../backend/src/handlers/enrollment_handler.py#L30), [operations.py:35](../backend/src/common/operations.py#L35), [dynamodb.py:92](../backend/src/common/dynamodb.py#L92).
2. Mỗi ảnh trong 2–3 mẫu có Presigned POST riêng: JPEG, 1 KB–5 MB, 300 giây, key teacher/class/student/operation/sample. Frontend upload mọi ảnh, không còn chỉ ảnh đầu. [enrollment_handler.py:30](../backend/src/handlers/enrollment_handler.py#L30), [FaceEnrollmentModal.tsx:77](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L77).
3. Khóa điều kiện trên hồ sơ, đọc snapshot mới nhất; DetectFaces đúng một mặt, brightness/sharpness ≥30, IndexFaces MaxFaces=1 và ExternalImageId=studentId cho từng ảnh. Lưu IDs/receipt sau batch. [dynamodb.py:226](../backend/src/common/dynamodb.py#L226), [rekognition.py:43](../backend/src/common/rekognition.py#L43), [enrollment_handler.py:96](../backend/src/handlers/enrollment_handler.py#L96).
4. Lỗi đã rõ kết quả: rollback vector mới biết được, giữ vector cũ. Timeout chưa rõ IndexFaces/commit: giữ trạng thái để đối soát; không index lặp mù. Xóa ảnh best effort trong finally, trả cờ purge đúng mức xác minh. [enrollment_handler.py:96](../backend/src/handlers/enrollment_handler.py#L96), [operations.py:58](../backend/src/common/operations.py#L58).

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

Trạng thái và lease ở [dynamodb.py:297](../backend/src/common/dynamodb.py#L297), [dynamodb.py:327](../backend/src/common/dynamodb.py#L327), xử lý [attendance.py:13](../backend/src/common/attendance.py#L13), [attendance.py:112](../backend/src/common/attendance.py#L112). Lambda bị kill có thể giữ scanning/confirming; không có worker tự sửa trạng thái. Scan lỗi cần lượt mới; confirming có thể resume cùng payload sau lease.

- Đọc 1–4 ảnh, DetectFaces/crop +20% từng mặt rồi search ngưỡng 80; gộp theo studentId lấy điểm cao nhất. ≥90 present, còn match dưới 90 uncertain, enrolled không match absent; không có mẫu hợp lệ thì uncertain/manual. Không coi lỗi AWS là không match; không có mặt trong ảnh trả lỗi thay vì tất cả vắng. [attendance.py:13](../backend/src/common/attendance.py#L13), [rekognition.py:170](../backend/src/common/rekognition.py#L170), [rekognition.py:198](../backend/src/common/rekognition.py#L198).
- Session ID chốt được namespace theo class/upload ID bằng UUIDv5 vì Attendance dùng sessionId làm partition key. Key ảnh vẫn ràng buộc teacher/class/upload ID; không dùng ID upload tạm để confirm. [attendance.py:13](../backend/src/common/attendance.py#L13), [template.yaml:191](../backend/template.yaml#L191).
- Confirm đủ roster, không trùng/uncertain; digest khóa quyết định. Tên/email/người xác nhận/điểm AI lấy từ server; client chỉ quyết định present/absent sau review. Khởi tạo row có điều kiện, không reset checkpoint sent/processing. [attendance.py:112](../backend/src/common/attendance.py#L112), [dynamodb.py:327](../backend/src/common/dynamodb.py#L327), [dynamodb.py:340](../backend/src/common/dynamodb.py#L340).
- Xác nhận điểm danh bền vững trước gửi thư. Nếu ít thời gian, email còn pending để retry riêng. Mỗi người nhận có khóa/checkpoint; sent nghĩa SMTP accept, không chứng minh Inbox đã nhận. SMTP ngắt khi đang gửi tạo delivery_unknown, không có auto retry; crash sau accept/trước checkpoint vẫn có thể gây trùng khi reclaim processing. Không cam kết exactly-once. [attendance.py:112](../backend/src/common/attendance.py#L112), [mailer.py:100](../backend/src/common/mailer.py#L100), [attendance_handler.py:45](../backend/src/handlers/attendance_handler.py#L45).

## Quyết định bảo mật và giới hạn

| Cơ chế có thật | Giới hạn |
| --- | --- |
| JWT authorizer + ownership lớp | JWT enforcement dựa API Gateway; fallback danh tính dev trong auth.py không phải cơ chế auth production. [template.yaml:132](../backend/template.yaml#L132), [auth.py:10](../backend/src/common/auth.py#L10). |
| Token memory | Không thêm persistent browser storage; reload mất phiên. [AuthContext.tsx:24](../frontend/src/context/AuthContext.tsx#L24). |
| Bucket private, SSE-S3, Presigned POST, finally purge, lifecycle | Không đảm bảo xóa tức thì khi AWS lỗi/kill hoặc upload bỏ dở; versioning ngoài template cần quy trình riêng. [template.yaml:210](../backend/template.yaml#L210), [operations.py:58](../backend/src/common/operations.py#L58). |
| Consent/thu hồi/khóa xóa | Lịch sử học vụ và bản CSV/mail vẫn cần chính sách giữ/xóa; chưa chứng nhận GDPR. [DATA_POLICY.md](DATA_POLICY.md), [students_handler.py:12](../backend/src/handlers/students_handler.py#L12). |
| IAM theo function, collection prefix facepass-*; SSM SecureString, TLS, logger không message/PII | Chưa xác minh quyền account thực, SMTP hoặc retention logs trên cloud. [template.yaml:390](../backend/template.yaml#L390), [mailer.py:53](../backend/src/common/mailer.py#L53), [log_utils.py:24](../backend/src/common/log_utils.py#L24). |
| Workbox precache tài nguyên tĩnh và NetworkOnly API/ảnh | Offline không nhận diện/điểm danh thật. [vite.config.ts:43](../frontend/vite.config.ts#L43). |
| Ảnh tĩnh + review người dùng | Chưa có liveness, chống ảnh chụp lại, kiểm tra GPS; GEOFENCE_RADIUS_METERS chỉ là biến cấu hình. Ngưỡng similarity không phải độ chính xác đã đo. [template.yaml:65](../backend/template.yaml#L65), [attendance.py:13](../backend/src/common/attendance.py#L13). |

DynamoDB đọc đầy đủ pagination; batch quét bị giới hạn 60 khuôn mặt/300 KB và deadline Lambda. Không có queue/workflow gửi mail hay inference bất đồng bộ. Khả năng chịu tải và độ chính xác thật **(chưa xác minh)**, xem [DEMO_EVALUATION.md](DEMO_EVALUATION.md). [dynamodb.py:25](../backend/src/common/dynamodb.py#L25), [attendance.py:13](../backend/src/common/attendance.py#L13).
