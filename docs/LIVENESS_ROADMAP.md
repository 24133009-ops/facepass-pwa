# Lộ trình Face Liveness — chỉ tài liệu, chưa triển khai

Kiểm tra 07/12/2026: [AWS Face Liveness FAQ](https://docs.aws.amazon.com/rekognition/latest/dg/face-liveness-faq.html) liệt kê các vùng được hỗ trợ và **không liệt kê ap-southeast-1/Singapore**. Không suy từ endpoint Rekognition Image tại Singapore rằng Liveness cũng có. Danh sách có thể đổi; kiểm tra lại trước thiết kế/deploy.

[Tài liệu AWS](https://docs.aws.amazon.com/rekognition/latest/dg/face-liveness.html) mô tả video selfie với thử thách và Amplify FaceLivenessDetector; backend tạo session/lấy kết quả, frontend Amplify stream video. Đây là bước kiểm tra **một người** khi ghi danh, không áp dụng trực tiếp cho ảnh nhóm nhiều sinh viên. Kết quả có confidence, reference/audit images; xác suất không bảo đảm kết quả hoàn hảo và phải phối hợp yếu tố xác minh khác.

Phương án tương lai: tách bước ghi danh sang vùng được hỗ trợ, chọn vùng sau đo latency và duyệt dữ liệu; chỉ khi liveness đạt ngưỡng đã đánh giá mới so reference image với người đăng ký, rồi index vào collection lớp tại Singapore. Bucket audit nếu dùng phải cùng vùng Liveness theo FAQ. Cần thêm Amplify UI, quyền session, binding user/session, TTL, giới hạn replay và xử lý lỗi; **bản hardening này không thêm code hay dependency Liveness**.

Đánh đổi cần nhóm/trường và người tham gia đồng ý trước: dữ liệu video/reference chuyển qua vùng khác; thời gian truyền/latency cần đo; phí mỗi lượt và lưu audit; người thiết bị/camera kém hoặc không muốn tham gia cần luồng thủ công. Hạn giữ, vị trí lưu, ai truy cập và căn cứ xử lý phải cập nhật consent, không dùng checkbox cũ như đồng ý cross-region. Tra [pricing chính thức](https://aws.amazon.com/rekognition/pricing/) trước ước lượng chi phí, không điền giá chưa xác minh.
