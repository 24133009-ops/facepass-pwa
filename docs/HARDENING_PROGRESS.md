# Tiến độ hardening portfolio

- Nhánh: `hardening/portfolio-ready`; baseline `1d4ee62`; checkout thực `D:\dev\facepass-pwa`.
- Quy tắc: tuần tự 0→6, test hai phía sau mỗi phase; không chuyển phase khi gate lỗi; commit nhỏ, không push/merge master. Không chạy evaluation thật hoặc AWS mutation.
- Phase 0: kiểm toán [AUDIT.md](AUDIT.md), backend **109 pass**, typecheck pass. Frontend chưa có unit tests ở baseline. Build kiểm tra dùng `.portfolio-build` để tránh `dist`.
- Phase 1: hoàn tất local. Backend pytest **109 pass**, coverage **77%**; frontend Vitest **7 pass**, lint/typecheck/build pass (Vite 7.3.8, Node 24.17.0). `npm ci` pass trong `.portfolio-tools/frontend-ci` (cache Vitest ở checkout bị Windows khóa; đã khôi phục node_modules bằng bản cài cô lập). SAM validate --lint và cfn-lint pass với APPDATA riêng; Ruff/pip check/gitleaks/git hygiene pass. pip-audit sau nâng Pillow 13.0.0: không có advisory đã biết. npm audit --audit-level=high: exit 0, còn **4 moderate** thuộc Workbox/glob/minimatch; không ignore/force. CI GitHub chưa chạy vì chưa push. Nguồn phiên bản ở HARDENING_SOURCES.md.
- Phase 2–6: chưa thực hiện. Chỉ chuyển phase khi gate hai phía pass; không dùng số liệu synthetic thay benchmark thật.
