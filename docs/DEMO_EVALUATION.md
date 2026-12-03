# Kịch bản demo và thực nghiệm sau deploy

**Chưa chạy demo AWS, chưa có số liệu nhận diện thật.** Tài liệu này chuẩn bị cách chạy và ghi bằng chứng. Test local và CSV tổng hợp không được dùng để kết luận độ chính xác trên lớp thật. Thuật toán hiện có: DetectFaces → crop +20% → SearchFacesByImage 80 → gộp cao nhất theo sinh viên → present ≥90, uncertain <90; không có liveness/chống ảnh chụp lại. [rekognition.py:106](../backend/src/common/rekognition.py#L106), [attendance.py:11](../backend/src/common/attendance.py#L11).

## Chuẩn bị không cần AWS

Chạy từ repo bằng Python 3.12 đã cài dependency ghim. Không chạy build/check.ps1 trong sandbox. Các lệnh sau chỉ chạy test và tính số liệu offline; CSV synthetic chỉ kiểm tra công cụ. [backend-ci.yml:18](../.github/workflows/backend-ci.yml#L18), [evaluate_attendance.py:75](../backend/tools/evaluate_attendance.py#L75).

```powershell
py -3.12 -B -m unittest discover -s backend/tests -v
py -3.12 backend/tools/evaluate_attendance.py docs/examples/observations.synthetic.csv
Set-Location -LiteralPath 'D:\dev\facepass-pwa\frontend'
npx tsc --noEmit
```

## Checklist demo trọn luồng

Chỉ thực hiện phần này sau khi nhóm tự deploy theo [DEPLOY.md](DEPLOY.md), đã duyệt consent/dữ liệu thử và xác minh account/chi phí. Cột kết quả phải điền từ chạy thật; hiện tất cả là **(chưa xác minh)**. Tập kịch bản bám vào [test_predeploy_hardening.py:1](../backend/tests/test_predeploy_hardening.py#L1), [template.yaml:84](../backend/template.yaml#L84), [DATA_POLICY.md](DATA_POLICY.md).

| STT | Thao tác | Kết quả mong đợi |
| --- | --- | --- |
| 1 | Cognito tạo giảng viên; đổi mật khẩu lần đầu, đăng nhập/reload | Đúng challenge; reload cần đăng nhập lại; không chụp token. |
| 2 | Gọi 14 route không token; giảng viên B truy cập lớp A | 401 ở authorizer; 403 ở ownership. |
| 3 | Tạo lớp, thêm/import danh sách; import lại MSSV đã có | Collection đúng lớp; không ghi đè vector/consent; có cảnh báo MSSV trùng. |
| 4 | Không tick consent, gửi timestamp lỗi/phiên bản cũ | Bị từ chối, không index. |
| 5 | Đăng ký đúng 2 rồi 3 ảnh | Mỗi ảnh có key riêng; 2/3 vector mới; receipt do server ghi; object đã xử lý được dọn. |
| 6 | Ảnh thứ hai mờ/nhiều người; mô phỏng lỗi có kiểm soát trong môi trường thử | Batch không hoàn tất; vector mới biết được rollback; vector cũ còn. Không tắt quyền production để tạo lỗi. |
| 7 | Gửi lại cùng operation ID; đổi bộ ảnh với cùng ID | Không index trùng; nội dung khác bị chặn. |
| 8 | Quét 1 và nhiều góc (tối đa 4), có người xuất hiện hai ảnh | Mọi ảnh được đọc; giữ similarity cao nhất, không nhân đôi sinh viên. |
| 9 | Ảnh không mặt hoặc lỗi S3/Rekognition | Lỗi rõ ràng; không tạo danh sách tất cả vắng; không gửi mail. |
| 10 | Người chưa đăng ký/đã thu hồi; mặt lạ ngoài lớp | Cần quyết định thủ công/unknown; không auto present dựa vector cũ. |
| 11 | Còn uncertain; thiếu/trùng sinh viên; email giả ở request confirm | Chặn confirm chưa đủ; recipient/name/actor dùng dữ liệu server. |
| 12 | Hai confirm đồng thời, retry cùng payload sau gián đoạn | Một writer; checkpoint sent/processing không bị reset; payload khác không đổi kết quả đã chốt. |
| 13 | Gmail đúng và Gmail không kết nối được | Điểm danh vẫn chốt; sent chỉ khi SMTP accept; failed/pending hiển thị và retry riêng được. |
| 14 | SMTP ngắt giữa gửi | Không tuyên bố đã gửi/thất bại chắc chắn; delivery_unknown cần đối soát; không auto retry. |
| 15 | Thu hồi chỉ sinh trắc học rồi quét lại; xóa hồ sơ khi DeleteFaces lỗi | Giữ danh sách để điểm danh thủ công; xóa lỗi không xóa mất dấu hồ sơ. |
| 16 | Xuất CSV có dấu, dấu phẩy/ngoặc kép và chuỗi bắt đầu = | UTF-8 BOM, escape CSV và chặn formula injection. |
| 17 | PWA Android/iOS, offline, phiên bản SW mới | Cài/mở được; offline không tạo kết quả AI hay cache API/ảnh sinh trắc học. |
| 18 | Tải lớn/gần timeout, dọn dữ liệu demo | Không chốt từ kết quả quét dở; mail thiếu thời gian còn pending; kiểm tra S3/collection/stack và Billing khi dọn. |

Mã hiện giới hạn 60 khuôn mặt phát hiện tổng cộng trên 1–4 ảnh, kết quả cache 300 KB và Lambda 25 giây. Nhiều ảnh có cùng người vẫn tính từng khuôn mặt phát hiện vào giới hạn. Hãy đo lớp nhỏ trước; không quảng bá hỗ trợ lớp lớn khi chưa đo. Vượt giới hạn trả lỗi yêu cầu chia nhóm, không trả kết quả một phần. [attendance.py:11](../backend/src/common/attendance.py#L11), [template.yaml:428](../backend/template.yaml#L428).

## Thiết kế thực nghiệm

Đề xuất tối thiểu 10–20 người tự nguyện, 3 điều kiện (đủ sáng, ngược sáng, hàng xa), ít nhất 5 lượt/điều kiện cho từng cấu hình 1 ảnh và nhiều ảnh. Đây là thiết kế đề xuất, số người/lượt thực có phải ghi vào báo cáo. Dùng ảnh enrollment khác lượt chụp đánh giá; giữ số người và điều kiện tương đương khi so số góc. Ghi cả lượt lỗi, không chỉ chọn lượt đẹp. Ngưỡng 80/90 giữ cố định; nếu chỉnh ngưỡng bằng tập thử thì phải có tập đánh giá độc lập. [rekognition.py:167](../backend/src/common/rekognition.py#L167), [attendance.py:11](../backend/src/common/attendance.py#L11).

- Mỗi lượt ghi ground truth bằng quan sát thủ công độc lập; xuất dự đoán **trước** khi giảng viên sửa uncertain/sai. Đo latency từ bắt đầu upload tới nhận kết quả quét, không trộn thời gian thao tác review.
- Dùng ID giả S001…; không ghi ảnh, email, tên thật hay token vào Git. Dữ liệu thật để ngoài repo và xử lý theo [DATA_POLICY.md](DATA_POLICY.md).
- Mỗi sinh viên trong mỗi lượt có một dòng: `run_id,student_id,scenario,photo_count,expected_status,predicted_status,latency_ms`. Ground truth chỉ `present/absent`; dự đoán có thêm `uncertain`. Một run_id chỉ có một điều kiện, số ảnh và latency chung. Công cụ từ chối dòng trùng, NaN và dữ liệu không nhất quán. [evaluate_attendance.py:15](../backend/tools/evaluate_attendance.py#L15), [evaluate_attendance.py:51](../backend/tools/evaluate_attendance.py#L51).
- Lượt quét lỗi không có dự đoán: ghi trong biên bản riêng gồm run_id, điều kiện, loại lỗi và latency; báo riêng **tỷ lệ quét thành công = số lượt có kết quả / tổng lượt đã thử**. Không tự gán mọi người là absent hoặc bỏ lượt lỗi khỏi báo cáo. Công cụ CSV hiện chỉ tính trên các lượt có dự đoán; không tự tính tỷ lệ lỗi AWS.

Chạy khi đã có file thật được ẩn danh:

```powershell
py -3.12 backend/tools/evaluate_attendance.py '<OBSERVATIONS_CSV>' --output '<REPORT_JSON>'
```

## Chỉ số phải báo cáo

| Chỉ số | Ý nghĩa |
| --- | --- |
| Present precision | TP/(TP+FP): trong người tự nhận có mặt, bao nhiêu thực có mặt. |
| Present recall | TP/tổng thực có mặt; uncertain không được tính là đúng có mặt. |
| False present rate | Người thực vắng bị báo có mặt / tổng thực vắng. |
| False absent rate | Người thực có mặt bị báo vắng / tổng thực có mặt. |
| Manual review rate, automatic coverage | Tỷ lệ uncertain và tỷ lệ nhận kết luận tự động. |
| Automatic accuracy | Độ đúng trên phần có kết luận; phải trình bày cạnh coverage để tránh làm đẹp số. |
| Median, p95 latency | Tính theo lượt, không nhân trọng số theo số sinh viên; p95 nearest-rank. |

Mẫu số 0 trả `null`, không được diễn giải thành 0% lỗi. Báo cả confusion matrix, số người/lượt và kết quả theo điều kiện/số ảnh; không gộp một số accuracy để che ngược sáng hoặc hàng xa. Nguồn công thức: [evaluate_attendance.py:15](../backend/tools/evaluate_attendance.py#L15), kiểm tra bằng [test_evaluation.py:1](../backend/tests/test_evaluation.py#L1). Ngưỡng nghiệm thu độ chính xác/độ trễ và sai số chấp nhận **cần nhóm xác nhận** trước khi xem kết quả.
