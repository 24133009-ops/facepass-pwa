# Báo cáo vấn đề bảo mật

Đây là đồ án/portfolio, chưa cam kết SLA hoặc hỗ trợ production. Chỉ kiểm thử trong môi trường thuộc quyền của bạn, dùng dữ liệu giả hoặc dữ liệu được cho phép; không dò tài khoản AWS/ảnh sinh viên của người khác.

Nếu GitHub repo bật private vulnerability reporting, dùng tab Security → Report a vulnerability. Nếu chưa có kênh riêng, liên hệ maintainer qua kênh nhóm đã được xác nhận để thống nhất cách gửi; không đăng secret, token, ảnh, thông tin sinh viên hoặc khai thác đang hoạt động trong issue công khai.

Nội dung hữu ích: commit/phạm vi bị ảnh hưởng, bước tái hiện bằng dữ liệu giả, tác động, hành vi mong đợi và bản vá đề xuất. Che dữ liệu nhạy cảm; không yêu cầu người báo gửi credential hay ảnh sinh trắc thật.

Nếu nghi lộ secret thật, người quản trị cần thu hồi/rotate theo quy trình của dịch vụ trước, xác định phạm vi và làm sạch lịch sử có phối hợp. Xóa file ở commit mới không thu hồi secret hoặc xóa khỏi Git history. Không tự force push hay thay tài nguyên AWS trong tác vụ hardening.

Kiểm tra tự động hiện có: CI Gitleaks lịch sử Git (redact), pip-audit requirements runtime, npm audit gate high, lint/tests/infra validation. Đây không phải pentest hay chứng nhận bảo mật. Các rủi ro còn lại nằm trong [threat model](docs/THREAT_MODEL.md) và [privacy](docs/PRIVACY.md).
