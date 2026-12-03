# Biên bản hardening trước deploy — 03/12/2026

Phạm vi đã thực hiện ở local: tích hợp nhánh runtime `bf2f0a2`, tài liệu deploy, sửa luồng lỗi nhận diện/consent/đa ảnh/confirm/mail và chuẩn bị đo thực nghiệm. Nhánh làm việc `feat/predeploy-hardening`. Chưa push, chưa chạy AWS/SAM/deploy/build frontend/check.ps1. **Không xác nhận CI GitHub xanh hoặc demo AWS thành công.**

Commit mã nguồn đã kiểm tra: `7b43fd8` — `fix: harden biometric batches and attendance confirmation`. Các thay đổi tài liệu được commit tiếp theo để không gắn số liệu AWS chưa có vào kết quả test local.

## Kết quả kiểm tra local

| Kiểm tra đã chạy | Kết quả | Giới hạn |
| --- | --- | --- |
| Python 3.12.10 Windows AMD64 cô lập | Import được 4 handler; toàn bộ **109 test pass** | Không phải Python Linux chạy trong Lambda. Runtime thử nằm trong backend/.runtime-py312, bị Git ignore. [test_handlers_import.py:1](../backend/tests/test_handlers_import.py#L1), [backend/.gitignore:1](../backend/.gitignore#L1). |
| Runtime dependencies | Cài đúng 8 phiên bản; pip check: No broken requirements found | Chưa chạy SAM packaging/container. [requirements.txt:1](../backend/src/requirements.txt#L1), [test_runtime_dependencies.py:1](../backend/tests/test_runtime_dependencies.py#L1). |
| Wheel Linux cp312/x86_64 | Tải được tất cả; Pillow 12.3.0 có wheel manylinux_2_27/manylinux_2_28 x86_64 | Chỉ chứng minh artifact có sẵn, chưa thực thi Linux. CI bổ sung bước này. [backend-ci.yml:36](../.github/workflows/backend-ci.yml#L36). |
| Frontend | `npx tsc --noEmit` pass | Chưa build hay kiểm tra camera/browser trên bản mới. CameraCapture, CSS/layout/nav không sửa. |
| Công cụ thực nghiệm | Chạy CSV synthetic thành công; 4 test kiểm tra công thức/dữ liệu lỗi | Không có benchmark người thật. [evaluate_attendance.py:1](../backend/tools/evaluate_attendance.py#L1), [test_evaluation.py:1](../backend/tests/test_evaluation.py#L1). |
| Git | `git diff --check` pass | Đây là kiểm tra whitespace, không thay cho review hay test cloud. |

Giữ đủ 58 test method ban đầu và 4 test import của Task 1; thêm 47 test cho hành vi mới/công cụ/runtime. Test cũ được cập nhật fixture cho repository lock, trạng thái confirmed, UTC, cùng kỳ vọng có chủ đích: HTTP service failure 503, SMTP mất kết nối giữa gửi là DeliveryUncertain, SMTP timeout mặc định 3s. Không xóa test cũ để làm suite xanh. Chi tiết: [test_all_handlers_and_rules.py:33](../backend/tests/test_all_handlers_and_rules.py#L33), [test_predeploy_hardening.py:1](../backend/tests/test_predeploy_hardening.py#L1).

Các phiên bản runtime và layer cùng ghim: boto3 1.43.125, botocore 1.43.125, Pillow 12.3.0, s3transfer 0.19.3, jmespath 1.1.0, python-dateutil 2.9.0.post0, six 1.17.0, urllib3 2.8.0. [requirements.txt:1](../backend/src/requirements.txt#L1), [layer requirements.txt:1](../backend/layers/pillow/requirements.txt#L1).

## Các thay đổi chính

- Lỗi search AWS được propagate; ảnh không mặt/ảnh sau lỗi/deadline không trả danh sách vắng một phần. Sinh viên chưa có mẫu phải review thủ công. Session ID chốt được scope theo lớp; export kiểm tra session thuộc lớp trước đọc Attendance. [rekognition.py:167](../backend/src/common/rekognition.py#L167), [attendance.py:11](../backend/src/common/attendance.py#L11), [attendance_handler.py:45](../backend/src/handlers/attendance_handler.py#L45).
- Import roster không tự tạo consent hoặc ghi đè vector. Consent intent được ghi cùng khóa trước IndexFaces; receipt hoàn tất có server/client time, version và actor. Có thu hồi chỉ biometric, khóa xóa và quy trình đối soát. Lịch sử vẫn cần chính sách riêng. [dynamodb.py:91](../backend/src/common/dynamodb.py#L91), [dynamodb.py:223](../backend/src/common/dynamodb.py#L223), [DATA_POLICY.md](DATA_POLICY.md).
- Upload/index thật mọi ảnh enrollment, scan thật mọi ảnh attendance; key ràng buộc từng đối tượng/thao tác. Khóa enrollment đọc snapshot mới nhất để không làm mất faceIds do đọc cũ. Retry cùng batch không nhân vector, thay batch cùng ID bị chặn; rollback và purge best effort có trạng thái đúng. [enrollment_handler.py:29](../backend/src/handlers/enrollment_handler.py#L29), [FaceEnrollmentModal.tsx:77](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L77), [AttendanceScanModal.tsx:58](../frontend/src/components/attendance/AttendanceScanModal.tsx#L58).
- Confirm khóa digest, đủ roster và hết uncertain; canonical email/name/actor/score ở server; conditional row init giữ checkpoint. Điểm danh chốt trước SMTP, pending retry riêng, delivery_unknown không tự gửi lại. Timestamp mới dùng UTC có timezone; mail dùng thời gian buổi học UTC+7. [attendance.py:92](../backend/src/common/attendance.py#L92), [dynamodb.py:323](../backend/src/common/dynamodb.py#L323), [operations.py:69](../backend/src/common/operations.py#L69).
- Frontend chỉ đổi nối API/khóa thao tác/thông điệp/trạng thái nghiệp vụ; không thiết kế lại giao diện, không lazy CameraCapture hoặc thay lifecycle camera. API history lỗi không còn giả danh sách rỗng; trạng thái scan lỗi không hiển thị 0 như kết quả thật; CSV chính thức chỉ xuất khi confirmed. [api.ts:443](../frontend/src/services/api.ts#L443), [ClassDetailPage.tsx:95](../frontend/src/pages/ClassDetailPage.tsx#L95).
- Hạ tầng chỉ thêm quyền DeleteFaces cho EnrollmentFunction để rollback vector mới; không thêm dịch vụ hay thư viện runtime/frontend. [template.yaml:397](../backend/template.yaml#L397).

## Những việc chưa thể xác nhận khi không push/deploy

1. **CI GitHub Linux Python 3.12 xanh trên commit cuối — (chưa xác minh).** Workflow đã có push/pull_request; bản local không chứng minh trạng thái GitHub. Khi nhóm chủ động push, chờ workflow hoàn tất trước phát hành. [backend-ci.yml:1](../.github/workflows/backend-ci.yml#L1).
2. **SAM build/container, Lambda runtime, IAM, Cognito/CORS, Gmail, PWA trên cloud — (chưa xác minh).** Docker daemon chưa truy cập được trong phiên này; không chạy AWS/SAM để thử. Runbook ở [DEPLOY.md](DEPLOY.md).
3. **Demo trọn luồng/độ chính xác/latency/chi phí — (chưa xác minh).** Có checklist 18 kịch bản, giao thức đo và công cụ CSV trong [DEMO_EVALUATION.md](DEMO_EVALUATION.md); chưa có số liệu thực.
4. **Hạn giữ lịch sử, chứng cứ consent, người duyệt xóa/đối soát và ngưỡng nghiệm thu — cần nhóm xác nhận.** Chưa có liveness/GPS enforcement, queue cho lớp lớn hoặc exactly-once SMTP. Xem [DATA_POLICY.md](DATA_POLICY.md), [ARCHITECTURE.md](ARCHITECTURE.md).

## Tiếp tục sau khi nhóm cho phép deploy

Xác nhận CI commit cuối → duyệt chính sách dữ liệu → [DEPLOY_READINESS.md](DEPLOY_READINESS.md) → [DEPLOY.md](DEPLOY.md) → chạy checklist và đo theo [DEMO_EVALUATION.md](DEMO_EVALUATION.md) → thay trạng thái “chưa xác minh” bằng bằng chứng thật đã ẩn danh. Không bỏ qua tỷ lệ lượt lỗi, uncertain hay cửa sổ SMTP chưa rõ kết quả khi trình bày bảo vệ.
