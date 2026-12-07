# Kiểm toán portfolio — 07/12/2026

Baseline `master@1d4ee62`; thực hiện tại **D:\dev\facepass-pwa**. Đường dẫn C: trong yêu cầu không phải checkout Git. Nhánh: `hardening/portfolio-ready`. Không deploy, không đọc credential. Số 58 trong yêu cầu là số cũ: đã chạy `python 3.12.10 -B -m unittest discover -s backend/tests -q`: **109 test pass**. TypeScript baseline `tsc --noEmit -p frontend/tsconfig.json`: exit 0. Frontend chưa có test runner, lint script hoặc test tự động; không ghi là frontend tests pass.

| Phase | Đã có ở baseline | Thiếu cần bổ sung |
| --- | --- | --- |
| 1 CI | `.github/workflows/backend-ci.yml`: Python 3.12, unittest, dependencies pin; chưa có CI từ xa được xác minh | Workflow tổng hợp backend/frontend/infra/security, Ruff/pytest/coverage, npm scripts, action SHA, Dependabot, badge |
| 2 Đánh giá | `backend/tools/evaluate_attendance.py`: metric từ CSV, unit test; `docs/DEMO_EVALUATION.md`: quy trình, chưa có kết quả thật | Ngưỡng chung/env, harness ảnh + ground truth + Rekognition tùy chọn/mock, threshold sweep, điều kiện, consent form, chặn dữ liệu ảnh trong Git |
| 3 Chống lạm dụng | Batch đa ảnh, consent receipt/thu hồi, prefix/key validation, presigned size/type, ownership, confirm digest/locks/checkpoint, crop multi-face và dedup (`common/attendance.py`, `operations.py`, `rekognition.py`) | Check mặt trùng người khác, quality đầy đủ/config, ambiguity/duplicate flags, bắt buộc duyệt flags + audit thay đổi, magic bytes; threat model/liveness roadmap |
| 4 Vòng đời | S3 private 4 flags/SSE-S3/lifecycle 1 ngày; finally best-effort purge; logger bỏ PII; tài liệu DATA_POLICY | Deny HTTP, lifecycle configurable/results 7 ngày/multipart, TTL phiên tạm, log retention, CloudFront security headers/CSP, PRIVACY và căn cứ chính thống |
| 5 Frontend test | Auth memory, NEW_PASSWORD_REQUIRED, consent checkbox, manual review, NetworkOnly API/ảnh trong Workbox | Vitest/RTL, test 429, test storage/consent/review, Playwright mock E2E + service-worker cache |
| 6 Portfolio | README dài + runbook DEPLOY.md, ARCHITECTURE, QA, status và mock data | README ngắn/mermaid/screenshots mock thật, tài liệu deployment/troubleshooting/cleanup, LICENSE/SECURITY |

Các mốc local trước đây không chứng minh bản AWS của thành viên khác cùng commit. Mọi kết quả cloud, CI GitHub và độ chính xác lớp thật vẫn chưa xác minh. Các thay đổi đã có không được viết lại chỉ để đánh dấu hoàn thành.
