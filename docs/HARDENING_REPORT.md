# Báo cáo hardening portfolio — 07/12/2026

Nhánh: hardening/portfolio-ready. Baseline: 1d4ee62. Không push/merge/deploy; master không đổi.

## Kết quả kiểm tra local

- Python 3.12.10 Windows x64: 129 pytest tests passed, 10 subtests; coverage 79%.
- Frontend Node 24.17.0: 16 Vitest tests passed; lint/typecheck/build passed.
- Playwright: 3 passed (CSP, full mock flow, no API/photo cache offline); 5 real mock screenshots captured.
- SAM validate --lint and cfn-lint passed; Ruff/pip check passed.
- pip-audit: no known vulnerabilities after Pillow 13.0.0 update.
- npm audit --audit-level=high: passed; 4 moderate advisories remain in Workbox/glob/minimatch.
- npm ci: passed in isolated fresh directory; original Vitest cache locked on Windows, restored from isolated install.
- Local Markdown targets checked; no missing local targets. External CI/AWS status is not inferred from local checks.

## Phạm vi và phần chưa xác minh

Đã thực hiện Phase 0–6; chi tiết: [HARDENING_PROGRESS.md](HARDENING_PROGRESS.md).
Không chạy đánh giá Rekognition thật; không commit ảnh/dataset người thật hoặc credential.
CI GitHub, headers trên AWS thật, deploy, độ chính xác, latency và chi phí chưa xác minh.
Chủ sở hữu cần điền tên ở LICENSE MIT, duyệt consent/thời hạn giữ và chạy đánh giá thật riêng.
Cần thu hẹp CSP API origin sau deploy đầu, lập kế hoạch import/adopt log group đã có nếu nâng stack cũ.
Không triển khai liveness; không cam kết SMTP exactly-once hoặc giao dịch xuyên Rekognition/DynamoDB.

## File thêm/sửa/xóa so với baseline

- .github/dependabot.yml
- .github/workflows/backend-ci.yml
- .github/workflows/ci.yml
- .gitignore
- LICENSE
- README.md
- SECURITY.md
- backend/layers/pillow/requirements.txt
- backend/requirements-dev.txt
- backend/src/common/attendance.py
- backend/src/common/dynamodb.py
- backend/src/common/images.py
- backend/src/common/recognition_config.py
- backend/src/common/rekognition.py
- backend/src/handlers/enrollment_handler.py
- backend/src/requirements.txt
- backend/template.yaml
- backend/tests/conftest.py
- backend/tests/jpeg_fixture.py
- backend/tests/test_abuse_controls.py
- backend/tests/test_all_handlers_and_rules.py
- backend/tests/test_predeploy_hardening.py
- backend/tests/test_privacy_infra.py
- backend/tests/test_recognition_evaluation.py
- docs/ARCHITECTURE.md
- docs/AUDIT.md
- docs/CLEANUP.md
- docs/DATA_POLICY.md
- docs/DEMO_EVALUATION.md
- docs/DEPLOY.md
- docs/DEPLOYMENT.md
- docs/DEPLOY_READINESS.md
- docs/EVALUATION_PROTOCOL.md
- docs/HARDENING_PROGRESS.md
- docs/HARDENING_REPORT.md
- docs/HARDENING_SOURCES.md
- docs/LIVENESS_ROADMAP.md
- docs/PREDEPLOY_STATUS.md
- docs/PRIVACY.md
- docs/QA_AWS_BAO_VE.md
- docs/THREAT_MODEL.md
- docs/TROUBLESHOOTING.md
- docs/screenshots/01-login-mock.png
- docs/screenshots/02-classes-mock.png
- docs/screenshots/03-enrollment-mock.png
- docs/screenshots/04-review-mock.png
- docs/screenshots/05-history-mock.png
- docs/screenshots/README.md
- docs/templates/consent-form.md
- frontend/e2e/csp.spec.ts
- frontend/e2e/mock-flow.spec.ts
- frontend/eslint.config.js
- frontend/package-lock.json
- frontend/package.json
- frontend/playwright.config.ts
- frontend/src/components/attendance/AttendanceReviewModal.tsx
- frontend/src/components/attendance/AttendanceScanModal.tsx
- frontend/src/pages/ClassDetailPage.tsx
- frontend/src/services/api.ts
- frontend/src/test/api.test.ts
- frontend/src/test/auth.test.tsx
- frontend/src/test/biometrics.test.tsx
- frontend/src/test/setup.ts
- frontend/src/types/index.ts
- frontend/src/utils/csvHelper.test.ts
- frontend/src/utils/imageCompressor.ts
- frontend/vitest.config.ts
- pyproject.toml
- scripts/check_docs_links.py
- scripts/check_evaluation_files.py
- scripts/evaluate_recognition.py
