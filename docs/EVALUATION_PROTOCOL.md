# Quy trình đánh giá nhận diện

**Chưa đo trên lớp thật.** Script không cung cấp sẵn accuracy; output `--mock` chỉ là tự kiểm công cụ, không phải kết quả thực nghiệm. Giữ công cụ CSV cũ ở backend/tools/evaluate_attendance.py cho số liệu attendance sau gộp; script mới đo nhận dạng theo từng khuôn mặt trước review, hai đơn vị đo không được trộn.

## Thu thập có chủ đích

Đề xuất tối thiểu 10 người tự nguyện đã ghi danh và 5 người chưa ghi danh làm mẫu âm; đây là kế hoạch, không phải số người đã tham gia. Chụp ít nhất 3 lượt mỗi điều kiện: sáng/ngược sáng, gần/xa, chính diện/nghiêng, có/không kính, có/không khẩu trang. Có thể giảm quy mô nếu lớp không đủ người nhưng phải báo đúng hạn chế. Không ép người không đồng ý; dùng điểm danh thủ công. Phiếu mẫu tại [templates/consent-form.md](templates/consent-form.md); hạn lưu/người phụ trách phải điền trước thu thập.

Thư mục dữ liệu **ngoài Git** (ví dụ evaluation-data đã ignore), gồm:

```text
evaluation-data/
  enrollment/S001/01.jpg   # 2–3 ảnh riêng biệt mỗi người đã ghi danh
  enrollment/S001/02.jpg
  classroom/run01.jpg
  ground_truth.csv
```

CSV mỗi dòng là một mặt thật trong ảnh, kể cả người chưa ghi danh; dùng ID giả, không tên/email:

```csv
photo,face_id,student_id,enrolled,Left,Top,Width,Height,lighting,distance,angle,glasses,mask
classroom/run01.jpg,f01,S001,true,0.1,0.1,0.2,0.3,normal,near,front,no,no
classroom/run01.jpg,f02,N001,false,0.5,0.1,0.2,0.3,normal,near,front,yes,no
```

Ground truth do người độc lập xác nhận trước xem dự đoán; bbox chuẩn hóa 0..1. Phải gắn đủ mặt, không loại mặt khó sau khi thấy kết quả. Ảnh đánh giá khác ảnh enrollment. Không đưa ảnh thật/CSV thật vào docs/screenshots hay Git; CI chặn evaluation-data/results và .env*.local dù cố git add -f.

## Chạy và chi phí

Offline không credential:

```powershell
py -3.12 scripts/evaluate_recognition.py --mock --output evaluation-results/mock.json
```

Tạo thư mục output trước. Chỉ người vận hành tự chạy sau khi có consent, ngân sách và profile `facepass`:

```powershell
py -3.12 scripts/evaluate_recognition.py --data-dir evaluation-data --allow-aws --profile facepass --region ap-southeast-1 --output evaluation-results/report.json
```

Chế độ thật tạo collection tạm UUID và cố xóa trong finally; không dùng collection lớp production. Không nuốt lỗi cleanup. Nếu tiến trình bị kill hoặc cleanup lỗi, phải kiểm tra/xóa đúng collection tạm; script không ghi faceId hay identity vào báo cáo. Lỗi dịch vụ làm experiment thất bại, không tính thành dự đoán âm. Script không thay IAM, không chạy deploy. **Trong đợt hardening chỉ chạy mock.**

Ước tính số lời gọi: N ảnh enrollment → N IndexFaces; M ảnh lớp → M DetectFaces; K mặt detect → K SearchFacesByImage. Quét 30 ngưỡng làm offline trên similarity lấy từ một lượt search ngưỡng 70, không gọi AWS 30 lần. Phí dự kiến = tổng số operation từng nhóm × đơn giá hiện hành vùng Singapore + vector storage theo thời gian giữ + dịch vụ liên quan nếu có. Tra [AWS Rekognition pricing](https://aws.amazon.com/rekognition/pricing/) trước chạy, ghi ngày/vùng/đơn giá/tổng dự toán vào biên bản riêng; chưa điền USD khi chưa có khối lượng và đơn giá xác nhận. Budget không phải giới hạn cứng.

## Diễn giải số liệu

Detect tất cả mặt, crop +20%, search rồi ghép detection với ground truth bằng IoU >=0.5 một-một; mặt bị bỏ sót vẫn là FN. TP đúng identity và vượt ngưỡng; FP nhận sai identity hoặc nhận người chưa ghi danh; FN người đã ghi danh không được nhận đúng. Precision=TP/(TP+FP), recall=TP/(TP+FN). FAR chỉ tính người chưa ghi danh bị nhận thành người đã ghi danh; FRR là người đã ghi danh không được accept (nhầm identity được ghi FP+FN, không ghi FRR). Mẫu số 0 là null. Bbox thiếu/chưa gắn nhãn làm sai thống kê; kiểm tra ground truth trước công bố.

Report chỉ gồm số tổng hợp và nhóm lighting/distance/angle/glasses/mask; các giá trị điều kiện phải là nhãn không PII. Không đưa tên/path/ảnh vào JSON. Báo cả số mẫu âm/dương, detector misses, lỗi lượt chạy và dataset; không gọi FAR đo được là tỷ lệ gian lận toàn hệ thống. Ngưỡng 80/90 mặc định chỉ là quy tắc kỹ thuật; chọn ngưỡng bằng tập validation và báo kết quả trên tập test độc lập.

Ngưỡng backend chung nằm ở common/recognition_config.py: FACE_SEARCH=80, FACE_PRESENT=90, FACE_BRIGHTNESS=30, FACE_SHARPNESS=30; có thêm cấu hình chất lượng/chống nhầm cho Phase 3. Có thể đặt env Lambda khi triển khai có phê duyệt; giá trị không hữu hạn/ngoài khoảng bị từ chối khi cold start. Mock frontend minh họa UI, không phải mô hình thực nghiệm.
