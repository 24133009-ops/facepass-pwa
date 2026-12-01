# Câu hỏi bảo vệ AWS — FacePass PWA

Phạm vi trả lời: mã nguồn `master@e8ee743`. Có 20 câu; bằng chứng là file:dòng, không phải kết quả chạy AWS. Quyền tài khoản, kết quả deploy và số liệu đo thực tế **(chưa xác minh)**. Các lựa chọn chưa được nhóm chốt ghi rõ **cần nhóm xác nhận**.

## 1. Hệ thống dùng các dịch vụ AWS nào và frontend nằm ở đâu?

S3 frontend riêng tư được CloudFront đọc bằng OAC; backend là HTTP API Gateway, bốn Lambda, bốn bảng DynamoDB và Rekognition. Gmail credentials đọc từ SSM; Budget gửi cảnh báo chi phí. Không có SES/SQS được triển khai trong template.

Bằng chứng: [backend/template.yaml:47](../backend/template.yaml#L47), dòng 84, 119, 182, 212, 303, 451, 506; [mailer.py:23](../backend/src/common/mailer.py#L23).

## 2. Vì sao VITE_API_URL=/api chưa đủ cho production?

Template có CloudFront nhưng chỉ có S3 origin/default behavior; không có API origin/behavior cho /api. Runbook chọn build với ApiUrl của API Gateway để browser gọi trực tiếp. Muốn cùng domain cần một thay đổi hạ tầng riêng.

Bằng chứng: [frontend/.env.production:3](../frontend/.env.production#L3), [api.ts:15](../frontend/src/services/api.ts#L15), [template.yaml:243](../backend/template.yaml#L243).

## 3. Người dùng đăng nhập ở Lambda hay Cognito?

Khi cấu hình client ID, frontend gọi Cognito InitiateAuth với USER_PASSWORD_AUTH; nếu NEW_PASSWORD_REQUIRED thì RespondToAuthChallenge. App giữ IdToken nhận được. Không có Lambda login route trong template hiện tại.

Bằng chứng: [api.ts:75](../frontend/src/services/api.ts#L75), [dòng 98](../frontend/src/services/api.ts#L98), [dòng 105](../frontend/src/services/api.ts#L105), [dòng 156](../frontend/src/services/api.ts#L156), [template.yaml:321](../backend/template.yaml#L321).

## 4. Token nằm đâu? Có tự refresh hoặc tự đăng ký user không?

Token và tempSession nằm trong React memory, logout xóa; code AuthContext không triển khai refresh token tự động nên refresh trang phải đăng nhập lại. User Pool chỉ cho admin tạo user; client không có secret. Thời hạn token thực tế **cần nhóm xác nhận (chưa xác minh)**, không khẳng định template đã đặt 60 phút.

Bằng chứng: [AuthContext.tsx:24](../frontend/src/context/AuthContext.tsx#L24), [dòng 86](../frontend/src/context/AuthContext.tsx#L86), [template.yaml:55](../backend/template.yaml#L55), [dòng 69](../backend/template.yaml#L69).

## 5. API ngăn giảng viên truy cập lớp của người khác thế nào?

JWT authorizer kiểm tra issuer/audience; handler lấy teacherId từ claims, đọc lớp và so teacherId. Sai ownership trả 403. Helper vẫn có fallback x-dev-teacher-id nên bảo mật production phải dựa vào authorizer, không dựa header này. Cần thử cả 14 route không token và hai giảng viên khác nhau.

Bằng chứng: [template.yaml:106](../backend/template.yaml#L106), [auth.py:10](../backend/src/common/auth.py#L10), [dòng 25](../backend/src/common/auth.py#L25), [classes_handler.py:17](../backend/src/handlers/classes_handler.py#L17).

## 6. Vì sao browser upload trực tiếp S3 mà không cần AWS access key?

Backend cấp presigned POST có hiệu lực 300s, giới hạn JPEG, kích thước 1.000–5.242.880 bytes và prefix do server quyết định. Browser gửi fields và file bằng FormData; không nhận credentials IAM. Presigned POST vẫn là quyền upload tạm thời cần bảo vệ.

Bằng chứng: [enrollment_handler.py:61](../backend/src/handlers/enrollment_handler.py#L61), [attendance_handler.py:64](../backend/src/handlers/attendance_handler.py#L64), [api.ts:428](../frontend/src/services/api.ts#L428).

## 7. Bucket private và CORS có vai trò gì?

Hai bucket chặn public và dùng AES256; frontend bucket cho CloudFront đọc theo SourceArn/OAC. CORS chỉ cho các origin cấu hình, ảnh dùng POST. CORS không phải authentication và không chứng minh ảnh không thể bị truy cập bằng quyền IAM/presigned hợp lệ.

Bằng chứng: [template.yaml:182](../backend/template.yaml#L182), [dòng 212](../backend/template.yaml#L212), [dòng 269](../backend/template.yaml#L269).

## 8. Chụp 2–3 ảnh đăng ký có index cả ba không?

**Không.** Frontend yêu cầu ít nhất 2, tối đa 3, nhưng chọn capturedPhotos[0] để upload; backend xử lý một s3Key, IndexFaces MaxFaces=1. Hai ảnh sau không được upload trong luồng này. Phương án một ảnh, xử lý tuần tự hay batch đa ảnh **cần nhóm xác nhận**; chưa triển khai thay đổi.

Bằng chứng: [FaceEnrollmentModal.tsx:41](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L41), [dòng 59](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L59), [dòng 78](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L78), [rekognition.py:66](../backend/src/common/rekognition.py#L66). Xem [DEPLOY_READINESS.md](DEPLOY_READINESS.md).

## 9. Ảnh đăng ký được kiểm tra chất lượng như thế nào?

DetectFaces yêu cầu đúng một khuôn mặt; brightness/sharpness dưới 30 bị từ chối. IndexFaces dùng ExternalImageId=studentId và QualityFilter=AUTO. Đây là kiểm tra mã nguồn, không phải bằng chứng chống giả mạo ảnh hoặc độ chính xác đã đo.

Bằng chứng: [rekognition.py:39](../backend/src/common/rekognition.py#L39), [dòng 60](../backend/src/common/rekognition.py#L60), [dòng 66](../backend/src/common/rekognition.py#L66).

## 10. Vì sao ảnh tập thể phải crop từng mặt?

Code DetectFaces lấy bounding boxes, Pillow crop padding 20% mỗi phía và clamp biên, sau đó SearchFacesByImage từng crop lấy một kết quả tốt nhất. Đây là cách triển khai của dự án để tìm nhiều người từ một ảnh.

Bằng chứng: [rekognition.py:102](../backend/src/common/rekognition.py#L102), [dòng 135](../backend/src/common/rekognition.py#L135), [dòng 163](../backend/src/common/rekognition.py#L163), [attendance_handler.py:107](../backend/src/handlers/attendance_handler.py#L107).

## 11. Phân nhóm điểm danh và loại trùng ra sao?

Ngưỡng search 80; similarity ≥90 là present, từ 80 đến dưới 90 là uncertain; sinh viên không match là absent, crop không match là unknown. Một studentId có nhiều match thì giữ similarity cao nhất. Handler duyệt danh sách toàn bộ sinh viên lớp; chưa có mặt đăng ký cũng có thể thành absent.

Bằng chứng: [attendance_handler.py:110](../backend/src/handlers/attendance_handler.py#L110), [dòng 118](../backend/src/handlers/attendance_handler.py#L118), [dòng 156](../backend/src/handlers/attendance_handler.py#L156), [dòng 163](../backend/src/handlers/attendance_handler.py#L163).

## 12. Điểm danh nhiều góc ảnh đã hoạt động trên AWS chưa?

Chưa có luồng merge đa ảnh production: modal chỉ upload ảnh đầu dù giữ tối đa 4 ảnh. photoCount ảnh hưởng mock; POST production chỉ gửi sessionId và s3Key. Không dùng demo mock để chứng minh backend đã ghép ảnh.

Bằng chứng: [AttendanceScanModal.tsx:34](../frontend/src/components/attendance/AttendanceScanModal.tsx#L34), [dòng 59](../frontend/src/components/attendance/AttendanceScanModal.tsx#L59), [api.ts:554](../frontend/src/services/api.ts#L554), [dòng 646](../frontend/src/services/api.ts#L646).

## 13. Giảng viên cần làm gì trước khi xác nhận?

Phải phân loại hết uncertain sang present/absent. Backend cũng kiểm tra student thuộc lớp, status hợp lệ và không còn uncertain; scan lưu session draft, còn attendance records được ghi ở bước confirm.

Bằng chứng: [attendance_handler.py:177](../backend/src/handlers/attendance_handler.py#L177), [dòng 216](../backend/src/handlers/attendance_handler.py#L216), [dòng 229](../backend/src/handlers/attendance_handler.py#L229), [dòng 266](../backend/src/handlers/attendance_handler.py#L266).

## 14. Gửi mail có đảm bảo không trùng và chắc chắn tới Inbox không?

Không nên hứa exactly-once/Inbox. Có conditional lock 120s và checkpoint sent/failed; vẫn có cửa sổ SMTP đã nhận nhưng DynamoDB chưa ghi, hoặc confirm chạy chồng. sent là send_message thành công. Retry chỉ áp dụng người absent chưa sent và giành được khóa. Session confirmed cũng không đồng nghĩa mọi mail thành công.

Bằng chứng: [dynamodb.py:161](../backend/src/common/dynamodb.py#L161), [attendance_handler.py:266](../backend/src/handlers/attendance_handler.py#L266), [dòng 322](../backend/src/handlers/attendance_handler.py#L322), [dòng 337](../backend/src/handlers/attendance_handler.py#L337), [dòng 371](../backend/src/handlers/attendance_handler.py#L371), [mailer.py:143](../backend/src/common/mailer.py#L143).

## 15. Gmail credentials lấy từ đâu, có hardcode trong frontend không?

Template truyền tên hai SSM parameter; mailer GetParameters với WithDecryption, cache memory và kết nối Gmail STARTTLS. Không đặt secret Gmail trong biến VITE. Khả năng giải mã/Gmail App Password/SMTP và hạn mức tài khoản thật **cần nhóm xác nhận (chưa xác minh)**.

Bằng chứng: [template.yaml:37](../backend/template.yaml#L37), [dòng 451](../backend/template.yaml#L451), [mailer.py:42](../backend/src/common/mailer.py#L42), [dòng 61](../backend/src/common/mailer.py#L61), [dòng 75](../backend/src/common/mailer.py#L75).

## 16. Ảnh và dữ liệu sinh trắc được xóa ra sao? Consent đã audit đầy đủ chưa?

Enrollment cố delete ảnh trong finally nhưng có thể chỉ log nếu xóa thất bại; attendance chưa xóa ngay, có lifecycle một ngày. Xóa sinh viên gọi DeleteFaces rồi xóa Students, không tự xóa lịch sử. Consent timestamp có kiểm tra nhưng updater faceIds không lưu consentAt của lần enroll: không được tuyên bố audit/tuân thủ pháp lý đầy đủ; chính sách giữ dữ liệu **cần nhóm xác nhận**.

Bằng chứng: [enrollment_handler.py:93](../backend/src/handlers/enrollment_handler.py#L93), [dòng 122](../backend/src/handlers/enrollment_handler.py#L122), [dynamodb.py:82](../backend/src/common/dynamodb.py#L82), [template.yaml:195](../backend/template.yaml#L195), [students_handler.py:83](../backend/src/handlers/students_handler.py#L83).

## 17. Điểm khác giữa tài khoản cá nhân Singapore và sandbox là gì?

Master dùng policies theo function, có Budget, các client fallback ap-southeast-1. Sandbox dùng LabRole, bỏ Budget và đổi fallback/check sang us-east-1. Không merge sandbox để deploy cá nhân. Cấu hình samconfig local có thể vẫn là region lab dù branch đã đổi.

Bằng chứng master: [template.yaml:311](../backend/template.yaml#L311), [dòng 506](../backend/template.yaml#L506), [api.ts:17](../frontend/src/services/api.ts#L17). Bằng chứng sandbox đọc bằng git show/diff: `sandbox:backend/template.yaml:304,333,362,387` và `sandbox:frontend/src/services/api.ts:17`. Xem [DEPLOY_READINESS.md](DEPLOY_READINESS.md) để tái hiện lệnh.

## 18. Budget 5 USD có khóa dịch vụ không? Sam delete đã dọn hết chưa?

Không khóa: template chỉ gửi cảnh báo ACTUAL >80%, mặc định budget 5 USD và không lọc riêng stack. Collection được handler tạo ngoài stack, SSM chuẩn bị ngoài stack; cần dọn bucket trước delete và kiểm tra log/artifact/layer retained. Không khẳng định chi phí sẽ bằng 0 ngay. Giá/credit/chi phí thực tế **cần nhóm xác nhận (chưa xác minh)**.

Bằng chứng: [template.yaml:506](../backend/template.yaml#L506), [dòng 182](../backend/template.yaml#L182), [classes_handler.py:43](../backend/src/handlers/classes_handler.py#L43), [mailer.py:61](../backend/src/common/mailer.py#L61). Quy trình: [DEPLOY.md](DEPLOY.md).

## 19. Những gì không thể dùng làm bằng chứng “AWS đã chạy an toàn”?

Preflight chỉ kiểm tra tools/identity/metadata SSM, không thử decrypt/SMTP/runtime. check.ps1 chạy test bằng Python 3.14 trong khi Lambda dùng 3.12; còn rủi ro Optional chưa import. Workbox NetworkOnly không chứng minh JWT/CORS đã đúng trên AWS. Cần smoke test thật và che dữ liệu trong log/ảnh chụp.

Bằng chứng: [preflight.ps1:185](../scripts/preflight.ps1#L185), [check.ps1:27](../scripts/check.ps1#L27), [template.yaml:26](../backend/template.yaml#L26), [rekognition.py:14](../backend/src/common/rekognition.py#L14), [dòng 163](../backend/src/common/rekognition.py#L163), [vite.config.ts:43](../frontend/vite.config.ts#L43).

## 20. Độ chính xác, chống ảnh giả và geofence đã được chứng minh chưa?

Chỉ xác nhận mã có ngưỡng 80/90 và xử lý ảnh tĩnh; không có quy trình Face Liveness được triển khai. GEOFENCE_RADIUS_METERS=150 là biến cấu hình, không thấy bước kiểm tra GPS trong luồng handler. Tỷ lệ đúng/sai, quy mô lớp chịu được trong 25s, kiểm thử ảnh thật và lựa chọn đa ảnh **cần nhóm xác nhận (chưa xác minh)**.

Bằng chứng: [template.yaml:41](../backend/template.yaml#L41), [dòng 427](../backend/template.yaml#L427), [attendance_handler.py:87](../backend/src/handlers/attendance_handler.py#L87), [dòng 118](../backend/src/handlers/attendance_handler.py#L118), [dòng 156](../backend/src/handlers/attendance_handler.py#L156).
