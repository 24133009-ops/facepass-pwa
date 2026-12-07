# Tiến độ hardening portfolio

- Nhánh: `hardening/portfolio-ready`; baseline `1d4ee62`; checkout thực `D:\dev\facepass-pwa`.
- Quy tắc: tuần tự 0→6, test hai phía sau mỗi phase; không chuyển phase khi gate lỗi; commit nhỏ, không push/merge master. Không chạy evaluation thật hoặc AWS mutation.
- Phase 0: kiểm toán [AUDIT.md](AUDIT.md), backend **109 pass**, typecheck pass. Frontend chưa có unit tests ở baseline. Build kiểm tra dùng `.portfolio-build` để tránh `dist`.
- Phase 1–6: chưa thực hiện. Cập nhật mục này và số kiểm tra sau mỗi phase; không dùng số liệu synthetic thay benchmark thật.
