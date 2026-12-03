# Kiến trúc FacePass PWA theo mã nguồn

Mốc: `master@e8ee743`. Sơ đồ là kết quả đọc mã/template, chưa xác nhận đã chạy trên AWS **(chưa xác minh)**. Không có thay đổi mã hoặc giao diện trong đợt tài liệu này.

## Thành phần và đường đi thực tế

```mermaid
flowchart LR
  B["Browser / FacePass PWA"]
  CF["CloudFront - static only"]
  FS["S3 frontend private"]
  CO["Cognito User Pool + App Client"]
  API["HTTP API Gateway /api/* - JWT authorizer"]
  C["Classes Lambda"]
  S["Students Lambda"]
  E["Enrollment Lambda"]
  A["Attendance Lambda + Pillow Layer"]
  DB["DynamoDB: Classes, Students, Sessions, Attendance"]
  PS["S3 photos private"]
  RK["Rekognition collection per class"]
  SSM["SSM SecureString - Gmail credentials"]
  GM["Gmail SMTP STARTTLS"]
  SV["Student mailbox"]
  BU["AWS Budgets"]
  OP["Budget alert email"]
  B -->|"HTTPS static files"| CF
  CF -->|"OAC / SigV4"| FS
  B -->|"InitiateAuth / RespondToAuthChallenge"| CO
  CO -->|"ID token / password challenge"| B
  CO -.->|"issuer / audience configuration"| API
  B -->|"Direct API origin + Bearer ID token"| API
  API --> C
  API --> S
  API --> E
  API --> A
  C --> DB
  S --> DB
  E --> DB
  A --> DB
  C -->|"CreateCollection"| RK
  S -->|"DeleteFaces"| RK
  E -->|"DetectFaces / IndexFaces"| RK
  A -->|"DetectFaces / SearchFacesByImage"| RK
  E -->|"Presigned POST / read / attempt delete"| PS
  A -->|"Presigned POST / read"| PS
  B -->|"Direct upload with presigned POST"| PS
  A -->|"GetParameters with decryption"| SSM
  A -->|"Send absence notifications"| GM
  GM --> SV
  BU -.->|"Actual cost threshold alert"| OP
```

Nguồn: [backend/template.yaml:47](../backend/template.yaml#L47) (Cognito), [dòng 84](../backend/template.yaml#L84) (JWT/API), [dòng 119](../backend/template.yaml#L119) (bốn bảng), [dòng 182](../backend/template.yaml#L182) (bucket ảnh), [dòng 212](../backend/template.yaml#L212) (S3/CloudFront/OAC), [dòng 303](../backend/template.yaml#L303) (Lambda/quyền), [dòng 506](../backend/template.yaml#L506) (Budget); [api.ts:75](../frontend/src/services/api.ts#L75) (Cognito trực tiếp), [dòng 430](../frontend/src/services/api.ts#L430) (upload S3), [mailer.py:61](../backend/src/common/mailer.py#L61) (SSM), [dòng 82](../backend/src/common/mailer.py#L82) (SMTP).

Không có tuyến CloudFront → API Gateway trong template. Để dùng kiến trúc trên, build frontend với output ApiUrl làm VITE_API_URL; mặc định /api chưa hoạt động qua distribution chỉ có S3. Không có SES, queue/SQS, worker hoặc backend đăng nhập riêng trong sơ đồ vì template/code không triển khai chúng. Nguồn: [template.yaml:243](../backend/template.yaml#L243), events dòng 321–501; [api.ts:15](../frontend/src/services/api.ts#L15). Chi tiết lựa chọn triển khai: [DEPLOY_READINESS.md](DEPLOY_READINESS.md).

## Luồng xác thực và phân quyền

1. Production frontend có client ID gửi USER_PASSWORD_AUTH trực tiếp Cognito; NEW_PASSWORD_REQUIRED được hoàn tất bằng RespondToAuthChallenge. Frontend lấy **IdToken**, không phải access token trong nhánh này. [api.ts:75](../frontend/src/services/api.ts#L75), [dòng 98](../frontend/src/services/api.ts#L98), [dòng 105](../frontend/src/services/api.ts#L105), [dòng 156](../frontend/src/services/api.ts#L156).
2. Token, teacher và tempSession nằm trong React memory; logout xóa state. Refresh trang mất phiên frontend; code AuthContext hiện không thực hiện vòng refresh token tự động. Không suy ra thời hạn token cố định từ template vì app client không đặt token validity ở đó. [AuthContext.tsx:24](../frontend/src/context/AuthContext.tsx#L24), [dòng 61](../frontend/src/context/AuthContext.tsx#L61), [dòng 86](../frontend/src/context/AuthContext.tsx#L86); [template.yaml:69](../backend/template.yaml#L69).
3. API authorizer dùng issuer của User Pool và audience của App Client. Handler lấy teacherId từ claims và kiểm tra lớp thuộc teacher đó. Header x-dev-teacher-id chỉ là fallback trong helper, **không phải cơ chế auth production**; route phải được authorizer bảo vệ. [template.yaml:106](../backend/template.yaml#L106), [auth.py:10](../backend/src/common/auth.py#L10), [dòng 25](../backend/src/common/auth.py#L25).

## Luồng đăng ký khuôn mặt

1. Tạo lớp ghi DynamoDB có điều kiện chống trùng ID rồi tạo collection `facepass-<CLASS_ID>`; có xử lý bù khi tạo collection lỗi. Thêm sinh viên ghi Students với faceIds ban đầu rỗng. [classes_handler.py:38](../backend/src/handlers/classes_handler.py#L38), [dynamodb.py:69](../backend/src/common/dynamodb.py#L69).
2. Giảng viên đồng ý xử lý sinh trắc; frontend thu 2–3 ảnh JPEG, cạnh dài tối đa 1280px. **Chỉ ảnh đầu** được gửi trong một lần submit. [FaceEnrollmentModal.tsx:55](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L55), [dòng 78](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L78), [imageCompressor.ts:30](../frontend/src/utils/imageCompressor.ts#L30).
3. GET enrollment-url kiểm tra ownership/student, tạo presigned POST key `enrollments/<TEACHER_ID>/<CLASS_ID>/<STUDENT_ID>.jpg`; content-type JPEG, khoảng 1.000–5.242.880 bytes, hiệu lực 300s. Browser upload thẳng S3 bằng FormData rồi POST consentAgreed, consentAt, s3Key để xử lý. [enrollment_handler.py:46](../backend/src/handlers/enrollment_handler.py#L46), [dòng 61](../backend/src/handlers/enrollment_handler.py#L61), [api.ts:428](../frontend/src/services/api.ts#L428), [dòng 509](../frontend/src/services/api.ts#L509).
4. Backend kiểm tra key theo prefix teacher/class, yêu cầu consent, đọc ảnh, DetectFaces: đúng một mặt, brightness/sharpness không dưới 30. IndexFaces: ExternalImageId=studentId, MaxFaces=1; merge faceIds vào Students. Similarity/index này dùng Rekognition, không có mô hình tự huấn luyện trong repo. [enrollment_handler.py:89](../backend/src/handlers/enrollment_handler.py#L89), [dòng 107](../backend/src/handlers/enrollment_handler.py#L107), [rekognition.py:39](../backend/src/common/rekognition.py#L39).
5. Trong finally, backend cố gắng xóa ảnh đã xử lý; lỗi xóa chỉ được log. Ảnh upload nhưng không submit xử lý có thể còn đến lifecycle. Không coi rawPhotoPurged=true là phép kiểm chứng object thực sự đã biến mất. [enrollment_handler.py:116](../backend/src/handlers/enrollment_handler.py#L116), [dòng 122](../backend/src/handlers/enrollment_handler.py#L122), [template.yaml:195](../backend/template.yaml#L195).

Giới hạn audit: consentAt gửi lên chỉ được kiểm tra có giá trị; update_student_face_ids không lưu lại timestamp đó. Không tuyên bố hệ thống đã đáp ứng toàn bộ yêu cầu pháp lý/GDPR chỉ vì có checkbox hoặc API xóa. Nguồn: [enrollment_handler.py:85](../backend/src/handlers/enrollment_handler.py#L85), [dynamodb.py:82](../backend/src/common/dynamodb.py#L82). Quyết định đa ảnh: [DEPLOY_READINESS.md, mục (f)](DEPLOY_READINESS.md).

## Luồng điểm danh, duyệt và email

1. Frontend có thể thu tối đa 4 ảnh nhưng chỉ upload capturedPhotos[0]; production gửi một sessionId/s3Key. photoCount chỉ tác động mô phỏng mock; chưa có merge đa ảnh AWS. [AttendanceScanModal.tsx:34](../frontend/src/components/attendance/AttendanceScanModal.tsx#L34), [dòng 59](../frontend/src/components/attendance/AttendanceScanModal.tsx#L59), [api.ts:554](../frontend/src/services/api.ts#L554), [dòng 646](../frontend/src/services/api.ts#L646).
2. Backend cấp presigned POST dưới `attendance/<TEACHER_ID>/<CLASS_ID>/`, cùng giới hạn 5 MB/300s; POST scan kiểm tra prefix, đọc object, DetectFaces và crop từng mặt bằng Pillow với padding 20% mỗi phía, clamp trong biên. [attendance_handler.py:64](../backend/src/handlers/attendance_handler.py#L64), [dòng 96](../backend/src/handlers/attendance_handler.py#L96), [rekognition.py:102](../backend/src/common/rekognition.py#L102).
3. SearchFacesByImage từng crop, threshold 80, lấy một kết quả; giữ similarity cao nhất nếu student trùng. Từ 90 trở lên là present, từ 80 đến dưới 90 là uncertain; student không match được xếp absent, crop không match là unknown. Code hiện duyệt toàn bộ danh sách sinh viên lớp, không chỉ những người đã có faceIds. [rekognition.py:163](../backend/src/common/rekognition.py#L163), [attendance_handler.py:110](../backend/src/handlers/attendance_handler.py#L110), [dòng 118](../backend/src/handlers/attendance_handler.py#L118), [dòng 156](../backend/src/handlers/attendance_handler.py#L156), [dòng 163](../backend/src/handlers/attendance_handler.py#L163).
4. Scan lưu session draft và trả nhóm cho frontend; chưa ghi các attendance records ở bước này. Confirm kiểm tra student thuộc lớp, status hợp lệ và không còn uncertain; ghi Attendance trước khi gọi mạng SMTP. [attendance_handler.py:177](../backend/src/handlers/attendance_handler.py#L177), [dòng 216](../backend/src/handlers/attendance_handler.py#L216), [dòng 266](../backend/src/handlers/attendance_handler.py#L266).
5. Với người absent chưa sent: dùng conditional lock emailStatus/lockedAt, cho giành lại sau 120s; gọi Gmail và checkpoint sent/failed từng người. Session vẫn được đánh confirmed sau vòng gửi, có emailsFailed riêng. sent có nghĩa lời gọi SMTP send_message thành công, **không chứng minh người nhận đã đọc hoặc thư vào Inbox**. [dynamodb.py:161](../backend/src/common/dynamodb.py#L161), [attendance_handler.py:269](../backend/src/handlers/attendance_handler.py#L269), [dòng 337](../backend/src/handlers/attendance_handler.py#L337), [mailer.py:143](../backend/src/common/mailer.py#L143).
6. Retry-email kiểm tra session, absent, chưa sent và khóa; lịch sử đọc Sessions/Attendance. Không đảm bảo exactly-once: có cửa sổ SMTP đã nhận nhưng checkpoint DynamoDB chưa ghi, hoặc các request confirm chồng nhau khởi tạo lại trạng thái trước khi lock. [attendance_handler.py:237](../backend/src/handlers/attendance_handler.py#L237), [dòng 266](../backend/src/handlers/attendance_handler.py#L266), [dòng 322](../backend/src/handlers/attendance_handler.py#L322), [dòng 348](../backend/src/handlers/attendance_handler.py#L348).

Ảnh attendance chưa có bước delete_object trong handler scan; lifecycle 1 ngày là cơ chế dọn được khai báo, không phải xóa tức thì. [attendance_handler.py:87](../backend/src/handlers/attendance_handler.py#L87), [template.yaml:195](../backend/template.yaml#L195).

## Quyết định bảo mật và giới hạn có thật

| Nội dung | Hiện trạng được chứng minh bằng mã |
| --- | --- |
| Storage | Hai bucket chặn public, AES256; bucket frontend cho CloudFront service đọc qua SourceArn. CORS không thay thế authorization. [template.yaml:182](../backend/template.yaml#L182), [dòng 269](../backend/template.yaml#L269). |
| Upload | Presigned POST giới hạn key prefix/size/content-type; khả năng upload mang quyền tạm thời, không đưa AWS access key vào browser. Backend kiểm tra prefix ở tầng teacher/class, không nên mô tả là đã đối chiếu mọi s3Key với đúng student. [enrollment_handler.py:63](../backend/src/handlers/enrollment_handler.py#L63), [dòng 89](../backend/src/handlers/enrollment_handler.py#L89). |
| Secret | SSM SecureString được đọc với WithDecryption; credential cache trong memory Lambda; template hạn chế đường dẫn SSM và KMS ViaService. Mailer có fallback biến môi trường dành local nhưng template không cấp giá trị Gmail plaintext. [mailer.py:42](../backend/src/common/mailer.py#L42), [template.yaml:451](../backend/template.yaml#L451). |
| IAM | Policies theo function và collection ARN prefix facepass-*; DetectFaces/KMS còn Resource="*" như khai báo. Không suy rộng thành đã audit mọi quyền tối thiểu hay IAM của người deploy. [template.yaml:311](../backend/template.yaml#L311), [dòng 394](../backend/template.yaml#L394), [dòng 440](../backend/template.yaml#L440). |
| PWA | NetworkOnly cho API/ảnh, precache static. Không có dữ liệu điểm danh offline được triển khai bởi cấu hình này. [frontend/vite.config.ts:43](../frontend/vite.config.ts#L43). |
| Xóa sinh viên | DeleteFaces trước, thất bại thì trả 502 và chưa xóa record; sau đó xóa Students. Không thấy handler này xóa lịch sử Attendance/Sessions. [students_handler.py:83](../backend/src/handlers/students_handler.py#L83). |
| Logs | log_error xuất event/type/awsErrorCode/awsOperation/origin/requestId, không chép message exception vào log helper. Một số response HTTP vẫn dùng str(e), nên không cam kết mọi bề mặt đều đã che dữ liệu nhạy cảm. [log_utils.py:24](../backend/src/common/log_utils.py#L24), [enrollment_handler.py:131](../backend/src/handlers/enrollment_handler.py#L131). |
| CSV | Nút xuất ở ClassDetail tạo CSV frontend với BOM/escape/chống formula injection. Endpoint export backend lại ghép chuỗi riêng; không được nói hai luồng có cùng bảo vệ. [ClassDetailPage.tsx:189](../frontend/src/pages/ClassDetailPage.tsx#L189), [csvHelper.ts:16](../frontend/src/utils/csvHelper.ts#L16), [attendance_handler.py:429](../backend/src/handlers/attendance_handler.py#L429). |
| Chống giả mạo/định vị | Code nhận ảnh tĩnh, không có quy trình Face Liveness; GEOFENCE_RADIUS_METERS=150 chỉ là biến template, không thấy kiểm tra vị trí trong handler. Không tuyên bố xác nhận sự có mặt vật lý chỉ từ similarity. [template.yaml:41](../backend/template.yaml#L41), [attendance_handler.py:87](../backend/src/handlers/attendance_handler.py#L87). |

Các ngưỡng 80/90 là quy tắc mã nguồn, không phải tỷ lệ chính xác đã đo. Độ chính xác lớp thật, quy mô chịu tải, thời gian xử lý, hạn mức Gmail, quyền/vận hành AWS và rủi ro import Optional trên Python 3.12 đều **(chưa xác minh)**. Xem [DEPLOY_READINESS.md](DEPLOY_READINESS.md) để biết điểm chặn trước deploy.
