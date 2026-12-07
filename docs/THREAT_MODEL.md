# STRIDE rút gọn — phạm vi điểm danh bằng ảnh tĩnh

Tài sản: JWT/challenge, ảnh/vector, consent, danh sách lớp, điểm danh, mail và quyền AWS. Ranh giới tin cậy: browser→Cognito/API Gateway, presigned browser→S3, Lambda→AWS/Gmail. Các biện pháp dưới đây giảm rủi ro; không xác minh con người hiện diện vật lý chỉ bằng similarity.

| STRIDE / rủi ro | Biện pháp có trong code | Rủi ro còn lại |
| --- | --- | --- |
| Spoofing: ảnh in/màn hình trong ảnh tập thể | Một người khớp nhiều mặt cùng ảnh tạo cờ; giữ điểm tốt nhất, ép uncertain và duyệt ảnh; quality không che mặt | Không có Face Liveness, ảnh giả tốt vẫn có thể vượt; phụ thuộc quan sát giảng viên |
| Spoofing: ghi danh mạo danh | DetectFaces đúng một mặt, confidence/size/quality/pose/occlusion; search face đã thuộc người khác trước IndexFaces, trả 409 | Không kiểm tra giấy tờ tự động; face lookup là heuristic, hai đăng ký khác sinh viên chạy đồng thời vẫn có race vì Rekognition/DynamoDB không có giao dịch chung; cần giảng viên đối chiếu |
| Tampering/replay | JWT + ownership, key server giới hạn teacher/class/student/session/sample; JPEG magic/type/size/pixel cap; operation/session locks/digest | Presigned POST còn hiệu lực có thể replay upload tới cùng key; S3 không đóng băng object bytes xuyên Detect/Index; không coi digest key là hash ảnh |
| Repudiation / sửa tay | Session confirmationAudit lưu actor JWT, thời điểm, cờ đã duyệt và các chuyển trạng thái; conditional write không overwrite khi resume | Người có quyền sửa bảng trực tiếp vẫn thay được audit; chưa có kho append-only/WORM; audit có PII nghiệp vụ cần cùng chính sách lưu/xóa |
| Information disclosure: token/ảnh/log | Token memory; presigned không public; finally purge/lifecycle; logger không exception message/PII; ảnh review chỉ trong memory | XSS hoặc browser bị chiếm vẫn có thể lấy memory; lifecycle/cleanup có độ trễ; lịch sử chứa tên/email; dữ liệu xuất/hộp thư cần quy trình riêng |
| DoS/chi phí | API throttling, ảnh <=5 MB/20 triệu pixel, giới hạn 1–4 ảnh/60 mặt, deadline check | AWS quota/cost và concurrency chưa đo; budget chỉ cảnh báo |
| Elevation / lạm dụng nội bộ, điểm danh hộ | Phân quyền lớp, review nghi vấn từ ảnh gốc và lựa chọn explicit, audit thay đổi | Chủ lớp vẫn có thể cố ý chốt sai hoặc xác nhận chưa quan sát; checkbox không chứng minh đã xem; không có workflow phê duyệt hai người |
| Mail replay / mất kết quả | Conditional checkpoint, pending/failed retry riêng, delivery_unknown yêu cầu đối soát | Crash sau SMTP accept/trước checkpoint vẫn có cửa sổ gửi trùng; không exactly-once |

Ảnh quét đã được xóa best effort ở backend trước review; frontend giữ data URL trong state tới khi đóng lượt review, không localStorage/sessionStorage. Không thể khôi phục review ảnh sau reload; phải chụp lại. Thay đổi API cờ được kiểm tra server; không chỉ dựa nút disabled. Nguồn: common/attendance.py, common/rekognition.py, common/images.py, common/dynamodb.py, AttendanceScanModal.tsx và AttendanceReviewModal.tsx.

Kiểm thử tái lập: backend/tests/test_abuse_controls.py. Chưa thực hiện penetration test, đo spoof attack hoặc diễn tập tài khoản AWS thật.
