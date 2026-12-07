# Quyền riêng tư và vòng đời dữ liệu

Đây là mô tả kỹ thuật/tham khảo cho đồ án, **không phải tư vấn pháp lý hay xác nhận tuân thủ**. Chủ thể chịu trách nhiệm, căn cứ xử lý, thủ tục với người chưa đủ tuổi, thời hạn lịch sử học vụ và người xử lý yêu cầu xóa phải được nhóm/trường xác nhận trước dùng dữ liệu thật. [Phiếu mẫu](templates/consent-form.md), [quy trình consent/thu hồi](DATA_POLICY.md), [threat model](THREAT_MODEL.md).

## Thu thập, mục đích và thời hạn

| Dữ liệu | Mục đích/nơi xử lý | Giữ/xóa trong code |
| --- | --- | --- |
| Email/tên/ID giảng viên, JWT/challenge | Cognito đăng nhập, phân quyền lớp | JWT/challenge chỉ React memory; reload/logout mất phiên. Cognito account không có tác vụ xóa tự động. |
| ID/tên/email SV | Roster, hiển thị, gửi cảnh báo | DynamoDB Students tới khi chủ lớp xóa; import lại không ghi đè faceIds/consent. |
| Ảnh JPEG enrollment/attendance | Rekognition nhận diện; S3 ảnh private SSE-S3 | Best-effort purge toàn bộ key nhận xử lý trong finally; lifecycle prefix enrollments/ và attendance/ mặc định 1 ngày, cấu hình RawPhotoRetentionDays 1–7. Upload bỏ dở/request bị từ chối/kill vẫn dựa lifecycle; không hứa xóa đúng 24 giờ. |
| Kết quả tạm nếu được ghi vào results/ | Tài nguyên thử/tạm | Lifecycle mặc định 7 ngày, TempResultRetentionDays 1–30. Hiện pipeline không ghi ảnh/kết quả mới vào prefix này. Multipart bỏ dở được abort sau 1 ngày. |
| Vector, face IDs, consent intent/receipt | Đăng ký theo sự đồng ý, chống ghi danh trùng | Rekognition/Students, không TTL tự động; thu hồi/xóa gọi DeleteFaces trước. Thao tác chưa rõ kết quả giữ trạng thái cần đối soát, không xóa dấu vết mù. |
| Session quét/draft/lỗi | Gộp AI, review người dùng | Sessions.expiresAt mặc định 1 ngày (TempSessionRetentionDays); đọc loại item hết hạn dù DynamoDB chưa xóa nền. Claim confirm bỏ TTL trước ghi attendance để không mất phiên đã chốt/đang chốt. Phiên confirming bị gián đoạn cần đối soát, không tự xóa. |
| Attendance/confirmed session/audit sửa tay | Hồ sơ học vụ, chứng minh quyết định giảng viên | Chưa có hạn xóa tự động; hạn giữ/căn cứ phải nhóm xác nhận. Audit có actor/time/student ID/status changes/review flags, cũng cần cùng chính sách. |
| Ảnh để giảng viên duyệt cờ | Hiển thị nghi vấn | Data URL chỉ memory browser, clear state khi đóng review; không tải ngược raw từ S3, không persist. |
| Log Lambda | Chẩn đoán lỗi không chứa exception message/PII | CloudWatch log group trong template mặc định 14 ngày, LambdaLogRetentionDays cấu hình. Tài khoản có quyền log không đồng nghĩa được xem dữ liệu học vụ. |
| CSV đã xuất/hộp thư nhận | Báo cáo/thông báo cá nhân | Ngoài vòng đời tự động của app; người vận hành phải quản lý/xóa theo chính sách riêng. |

Nguồn code: backend/template.yaml; common/images.py, operations.py, dynamodb.py, log_utils.py; enrollment_handler.py, students_handler.py; AuthContext.tsx và ClassDetailPage.tsx. S3 lifecycle và DynamoDB TTL là xử lý nền, có độ trễ; không lấy cấu hình thay bằng chứng object/item đã biến mất. [AWS TTL](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/ttl-expired-items.html).

## Thu hồi và quyền xóa

Giảng viên chủ lớp có thể gọi `DELETE /api/classes/<CLASS_ID>/students/<STUDENT_ID>?biometricsOnly=true` để thu hồi đặc trưng/consent, giữ roster và dùng điểm danh thủ công; DELETE không query xóa hồ sơ hiện tại sau DeleteFaces thành công. Lỗi DeleteFaces giữ hồ sơ để đối soát/thử lại. Không có endpoint xóa toàn bộ lịch sử/CSV/mail. Không dùng thông báo “đã xóa toàn bộ dữ liệu” khi còn các bản sao này. Người phụ trách cần nhận yêu cầu, xác minh danh tính hợp lý, thống kê các bản sao và ghi kết quả xử lý; chính sách cụ thể cần trường duyệt.

## Hạ tầng và truy cập

Hai bucket có 4 PublicAccessBlock flags, mã hóa và policy deny aws:SecureTransport=false. ResponseHeadersPolicy thêm HSTS, nosniff, no-referrer, DENY frame và CSP. `script-src 'self'` không cho inline script/eval; `style-src 'unsafe-inline'` có chủ đích để giữ splash/React style/Framer Motion, không cho script inline. img data/blob dùng cho preview; worker/manifest cùng origin. CSP connect chỉ self/API Gateway/Cognito/đúng S3 upload, không cho mọi HTTPS.

Để không tạo vòng phụ thuộc API→function→CloudFront→API hoặc bucket CORS→CloudFront→bucket, CSP dùng tên bucket suy từ AccountId/Stage và parameter ApiConnectOrigin. Mặc định API wildcard **chỉ endpoint API Gateway Singapore**, cần thu hẹp về đúng origin ApiUrl sau deploy đầu tiên; đây là giới hạn cấu hình còn lại. Nếu đổi region phải đổi ApiConnectOrigin. Chưa đo header trên CloudFront thật. [AWS response headers](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/understanding-response-headers-policies.html).

Nếu stack cũ đã có log group Lambda tạo tự động, tài nguyên mới cùng tên có thể AlreadyExists. Phải kiểm tra/import/adopt log group theo quy trình CloudFormation được duyệt, không xóa logs để ép deploy; bản này chỉ validate local, không sửa cloud.

## Tham khảo pháp lý tại ngày 07/12/2026

[Nghị định 13/2023/NĐ-CP trên Cổng Chính phủ](https://chinhphu.vn/default.aspx?docid=207759&pageid=27160) và [bản Công báo](https://congbao.chinhphu.vn/van-ban/nghi-dinh-so-13-2023-nd-cp-39228/44543.htm) là nguồn gốc tham khảo về dữ liệu cá nhân. Không coi văn bản năm 2023 là toàn bộ quy định hiện hành.

Đã kiểm tra [Luật 91/2025/QH15 trên Công báo](https://congbao.chinhphu.vn/van-ban/luat-so-91-2025-qh15-45578/57730.htm), bản PDF đính kèm: ngày hiệu lực 01/01/2026, Điều 3 về mục đích/thời gian lưu phù hợp, Điều 4 về đồng ý/rút lại/xem/sửa/xóa. Đồ án xử lý đặc trưng sinh trắc nên phải được xem xét như dữ liệu nhạy cảm; việc áp dụng danh mục/quy định hướng dẫn hiện hành, nghĩa vụ xử lý xuyên biên giới và căn cứ pháp lý cụ thể cần người có chuyên môn/nhà trường xác nhận. Không tuyên bố chỉ có checkbox là đủ tuân thủ hoặc đã hoàn tất nghĩa vụ pháp lý.

## Quyền deployer

README cũ đề nghị AdministratorAccess để thuận tiện trong tài khoản môn học khi tạo nhiều dịch vụ/IAM. Đây là lựa chọn vận hành ban đầu, **không phải yêu cầu của ứng dụng**. Production nên role deploy riêng, quyền theo stack/dịch vụ, MFA/SSO/phiên ngắn, permission boundary và review IAM; không dùng root hay key tĩnh đưa vào repo. Execution role Lambda vẫn theo function; không cấp AdministratorAccess cho runtime. Không xác nhận tài khoản thực đang dùng quyền gì.
