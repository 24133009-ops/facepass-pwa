# Đánh giá sẵn sàng deploy AWS cá nhân

Phạm vi: đọc mã tại `master`, commit `e8ee743`; mục tiêu `ap-southeast-1`. Không chạy AWS/SAM/npm/script, không sửa mã nguồn. Đây là đánh giá tĩnh, không phải biên bản deploy thành công. Các kết quả môi trường thực tế được ghi `(chưa xác minh)`. Runbook thực hiện sau nằm trong [DEPLOY.md](DEPLOY.md); kiến trúc trong [ARCHITECTURE.md](ARCHITECTURE.md).

## Kết luận trước khi triển khai

| Mức | Điều cần xử lý/chốt | Bằng chứng |
| --- | --- | --- |
| Chặn nghiệm thu backend | `common/rekognition.py` dùng `Optional` trong annotation nhưng không import; runtime template là Python 3.12. Có nguy cơ `NameError` khi import module, ảnh hưởng các handler dùng module này. Chưa chạy import trên Python 3.12/Lambda `(chưa xác minh)`. Cần nhóm cho phép xử lý riêng hoặc cung cấp bằng chứng runtime trước demo; tài liệu này không sửa lỗi. | [backend/src/common/rekognition.py:14](../backend/src/common/rekognition.py#L14), [dòng 163](../backend/src/common/rekognition.py#L163), [backend/template.yaml:26](../backend/template.yaml#L26); các import tại classes_handler.py:8, students_handler.py:10, enrollment_handler.py:21, attendance_handler.py:24. |
| Chặn kết nối production nếu dùng mặc định | `VITE_API_URL=/api` sẽ gọi domain frontend, trong khi CloudFront chỉ có origin S3, không có behavior chuyển API. Phải cấu hình API Gateway URL lúc build theo runbook. | [frontend/.env.production:3](../frontend/.env.production#L3), [frontend/src/services/api.ts:15](../frontend/src/services/api.ts#L15), [backend/template.yaml:243](../backend/template.yaml#L243). |
| Chặn đăng nhập nếu thiếu cấu hình | Phải có `VITE_COGNITO_CLIENT_ID` thật lấy từ output; nếu trống, frontend gọi fallback `/api/auth/login` trong khi template không khai báo route auth này. | [frontend/src/services/api.ts:18](../frontend/src/services/api.ts#L18), [dòng 75](../frontend/src/services/api.ts#L75), [dòng 112](../frontend/src/services/api.ts#L112), [backend/template.yaml:321](../backend/template.yaml#L321). |
| Cần quyết định nghiệp vụ | Đăng ký yêu cầu 2–3 ảnh nhưng chỉ upload/index ảnh đầu; không được trình bày là đã index đa góc. Các phương án ở mục cuối. | [FaceEnrollmentModal.tsx:59](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L59), [dòng 78](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L78). |
| Cần kiểm tra cấu hình cục bộ | Khi đọc workspace, `backend/samconfig.toml` bị Git ignore, có region `us-east-1` và Stage `dev`. Không dùng cấu hình default đó cho tài khoản cá nhân. | Quan sát file cục bộ backend/samconfig.toml:4–14; `git status --short --ignored -- backend/samconfig.toml` trả `!!`; [.gitignore:28](../.gitignore#L28). File này có thể khác trên máy khác. |

## (a) Tài nguyên và chuẩn bị trước

| Template tạo gì | Nội dung và phụ thuộc | Nguồn |
| --- | --- | --- |
| Cognito User Pool + App Client | Tài khoản giảng viên do admin tạo; username email; client không secret; cho phép USER_PASSWORD_AUTH. Không tự tạo giảng viên cụ thể. | [backend/template.yaml:47](../backend/template.yaml#L47), [dòng 69](../backend/template.yaml#L69). |
| HTTP API Gateway | Stage `$default`, JWT authorizer Cognito, CORS localhost và domain CloudFront; cấu hình burst 20/rate 10. Tổng 14 route nghiệp vụ. | [backend/template.yaml:84](../backend/template.yaml#L84), các events dòng 321–501. |
| Bốn bảng DynamoDB | Classes: PK classId; Students: PK classId/SK studentId; Sessions: PK classId/SK sessionId; Attendance: PK sessionId/SK studentId. Đều PAY_PER_REQUEST. | [backend/template.yaml:119](../backend/template.yaml#L119), dòng 131, 147, 163. |
| Bucket ảnh riêng tư | SSE-S3 AES256, chặn public, CORS POST, lifecycle hết hạn sau 1 ngày; không khai báo versioning. | [backend/template.yaml:182](../backend/template.yaml#L182). |
| Bucket frontend + CloudFront + OAC + bucket policy | Bucket riêng tư, CloudFront đọc bằng OAC; HTTPS redirect; lỗi S3 403/404 trả index.html. Không có API origin. | [backend/template.yaml:212](../backend/template.yaml#L212), dòng 226, 235, 269. |
| Pillow Layer | Python 3.12, được gắn vào AttendanceFunction. CodeUri của các function cũng có requirements boto3/Pillow; không kết luận ba function còn lại chắc chắn thiếu Pillow. | [backend/template.yaml:289](../backend/template.yaml#L289), [dòng 425](../backend/template.yaml#L425), [backend/src/requirements.txt:1](../backend/src/requirements.txt#L1), [backend/layers/pillow/requirements.txt:1](../backend/layers/pillow/requirements.txt#L1). |
| Bốn Lambda + IAM do SAM sinh từ Policies | Classes 256 MB/10s; Students 256 MB/15s; Enrollment 1024 MB/25s; Attendance 1024 MB/25s. Runtime chung Python 3.12/x86_64. Quyền được phân theo function, không dùng LabRole ở master. | [backend/template.yaml:22](../backend/template.yaml#L22), dòng 303, 341, 379, 419. Bản transform/role ARN thực tế `(chưa xác minh)`. |
| MonthlyCostBudget | Mặc định 5 USD/tháng, cảnh báo ACTUAL lớn hơn 80%; email do người deploy nhập. Không có CostFilters giới hạn riêng stack, không phải công tắc ngắt dịch vụ. | [backend/template.yaml:14](../backend/template.yaml#L14), [dòng 506](../backend/template.yaml#L506). |

Không có tài nguyên SSM Parameter hoặc Rekognition Collection khai báo trong template: SSM cần chuẩn bị trước; collection `facepass-<CLASS_ID>` được handler tạo khi tạo lớp, nằm ngoài vòng đời tài nguyên stack. Nguồn: [backend/template.yaml:37](../backend/template.yaml#L37), [classes_handler.py:42](../backend/src/handlers/classes_handler.py#L42), [dòng 66](../backend/src/handlers/classes_handler.py#L66).

Chuẩn bị thủ công:

- Tài khoản AWS cá nhân, danh tính deploy không phải root, MFA và quyền tạo stack/IAM cùng các dịch vụ trong bảng trên. Quyền Billing/Budgets, quota, SCP/boundary, phương thức thanh toán và danh tính đang đăng nhập `(chưa xác minh)`. Không mặc định phải cấp AdministratorAccess. Template yêu cầu quyền IAM khi SAM tạo execution roles; tham khảo [backend/template.yaml:311](../backend/template.yaml#L311), [dòng 429](../backend/template.yaml#L429).
- Gmail gửi riêng và App Password còn hiệu lực. Khả năng tạo App Password, chính sách xác minh hai bước và hạn mức gửi của Gmail được chọn `(chưa xác minh)`; không khẳng định một hạn mức cố định. Repo hướng dẫn chuẩn bị tại [README.md:39](../README.md#L39); mailer thực sự kết nối `smtp.gmail.com:587` bằng STARTTLS, timeout mặc định 10s tại [mailer.py:21](../backend/src/common/mailer.py#L21), [dòng 75](../backend/src/common/mailer.py#L75).
- Hai tham số SSM **SecureString** tại **ap-southeast-1**, giá trị chỉ nhập trong Console: `/facepass/gmail/username` = `<GMAIL_USERNAME>`; `/facepass/gmail/app_password` = `<GMAIL_APP_PASSWORD>`. Template chỉ tham chiếu tên; mailer đọc với giải mã và cache trong memory theo container. KMS key/policy thực tế `(chưa xác minh)`. Nguồn: [backend/template.yaml:37](../backend/template.yaml#L37), [dòng 451](../backend/template.yaml#L451), [mailer.py:42](../backend/src/common/mailer.py#L42).
- Email nhận ngân sách `<BUDGET_ALERT_EMAIL>`, ngân sách `<BUDGET_LIMIT_USD>`, Stage `prod` hoặc Stage đã thống nhất. Tên nhiều tài nguyên chứa Stage; hai stack cùng Stage trong cùng tài khoản/vùng có thể xung đột tên. Nguồn: [backend/template.yaml:8](../backend/template.yaml#L8), dòng 122, 185, 215, 306, 510.
- AWS CLI/SAM CLI, Node/npm, Docker chạy được; build container phù hợp Python 3.12/x86_64. Phiên bản, tương thích đăng nhập với SAM/botocore, Docker và kết quả build `(chưa xác minh)`. Nguồn yêu cầu runtime/dependencies: [backend/template.yaml:26](../backend/template.yaml#L26), [backend/src/requirements.txt:1](../backend/src/requirements.txt#L1), [scripts/preflight.ps1:60](../scripts/preflight.ps1#L60).

## (b) /api và phương án đưa frontend lên

CloudFront **có thật**, nhưng `Origins` chỉ chứa `S3FrontendOrigin` và `DefaultCacheBehavior` chỉ trỏ S3; không có `CacheBehaviors` cho `/api/*`. Origin S3 chỉ cho GET/HEAD/OPTIONS qua distribution. Do đó không thể dùng mặc định `/api` như một proxy API Gateway: GET có thể nhận HTML fallback 200; POST không có behavior/API origin phù hợp. Đây là suy luận từ [backend/template.yaml:243](../backend/template.yaml#L243), [dòng 249](../backend/template.yaml#L249), [dòng 259](../backend/template.yaml#L259); chưa gọi CloudFront thật `(chưa xác minh)`.

**Phương án runbook chọn, không sửa nguồn:** build với `VITE_API_URL=<API_URL>` (origin API Gateway lấy từ output), `VITE_COGNITO_REGION=ap-southeast-1`, `VITE_COGNITO_CLIENT_ID=<USER_POOL_CLIENT_ID>`, `VITE_USE_MOCK=false`. `api.ts` tự bỏ hậu tố /api nếu có rồi nối đúng một /api; `ApiUrl` không kèm /api. Browser gọi API trực tiếp khác origin; CORS template đã cho domain CloudFront do chính stack tạo. Nguồn: [api.ts:14](../frontend/src/services/api.ts#L14), [backend/template.yaml:91](../backend/template.yaml#L91), [dòng 527](../backend/template.yaml#L527). Biến này là cấu hình public khi build, không chứa Gmail/AWS credentials. CORS end-to-end `(chưa xác minh)`.

Nếu nhóm muốn giữ `/api` cùng domain thì cần một thay đổi hạ tầng riêng: thêm API origin/behavior, chuyển Authorization và request/body, tắt cache API, xử lý lỗi API không bị thay bằng SPA HTML và thiết kế lại phụ thuộc giữa API/CORS/distribution. **Không có sẵn và không được làm trong đợt tài liệu này.** Không dùng sơ đồ dự kiến đó để mô tả kiến trúc hiện tại.

Workbox hiện precache tài nguyên tĩnh; API và ảnh dùng NetworkOnly. Điều này không tạo proxy /api và không làm API offline được. Nguồn: [frontend/vite.config.ts:43](../frontend/vite.config.ts#L43).

## (c) Outputs và nơi sử dụng

| Output | Dùng ở đâu sau deploy | Nguồn |
| --- | --- | --- |
| ApiUrl | Gán VITE_API_URL khi build; smoke test 14 route dưới /api. | [backend/template.yaml:527](../backend/template.yaml#L527). |
| UserPoolId | Chọn đúng pool để tạo giảng viên, kiểm tra user; không phải giá trị VITE_COGNITO_CLIENT_ID. | [backend/template.yaml:530](../backend/template.yaml#L530). |
| UserPoolClientId | VITE_COGNITO_CLIENT_ID; JWT audience của API authorizer. | [backend/template.yaml:533](../backend/template.yaml#L533), [dòng 112](../backend/template.yaml#L112). |
| FrontendBucketName | Upload dist tĩnh; kiểm tra và làm rỗng khi teardown. | [backend/template.yaml:536](../backend/template.yaml#L536). |
| DistributionId | Theo dõi distribution, invalidate sau upload. | [backend/template.yaml:539](../backend/template.yaml#L539). |
| CloudFrontDomain | HTTPS truy cập PWA; CORS allowed origin; không phải API endpoint. | [backend/template.yaml:542](../backend/template.yaml#L542), [dòng 94](../backend/template.yaml#L94). |
| PhotoBucketName | Kiểm tra ảnh tạm/lifecycle và làm rỗng khi teardown; không upload dist vào đây. | [backend/template.yaml:545](../backend/template.yaml#L545). |

Không điền output thật vào các tài liệu đã commit. Stack output thực tế `(chưa xác minh)`.

## (d) Vùng, tài khoản và khác biệt sandbox

Đã đối chiếu bằng `git diff master..sandbox` và `git show sandbox:<PATH>`, không checkout/merge sandbox. Mốc đọc sandbox là `073e76b`. Lệnh tái kiểm tra:

```powershell
git diff master..sandbox -- backend/template.yaml
git diff master..sandbox -- backend/src/common/dynamodb.py backend/src/common/mailer.py backend/src/common/rekognition.py backend/src/handlers/enrollment_handler.py backend/src/handlers/attendance_handler.py frontend/src/services/api.ts scripts/preflight.ps1 scripts/check.ps1
git show sandbox:backend/template.yaml
```

| Khác biệt/rủi ro | Master cá nhân | Sandbox / lưu ý |
| --- | --- | --- |
| Execution role | Policies theo function; ARN dùng AWS::Region/AWS::AccountId. [template.yaml:311](../backend/template.yaml#L311), dòng 349, 387, 429. | `sandbox:backend/template.yaml:304,333,362,387` gắn role/LabRole; template không tạo role này. Không mang cấu hình LabRole sang tài khoản cá nhân. |
| Budget | Có MonthlyCostBudget và hai tham số ngân sách/email. [template.yaml:506](../backend/template.yaml#L506). | Sandbox bỏ cả budget và hai tham số; quyền lab không chứng minh tài khoản cá nhân tạo được budget. |
| Region mặc định clients | Singapore: dynamodb.py:7, mailer.py:21, rekognition.py:17, enrollment_handler.py:23, attendance_handler.py:27, api.ts:17. | Cùng các dòng trên ở sandbox đổi sang us-east-1. Biến AWS_REGION của Lambda được clients sử dụng; không tự đặt biến reserved này trong template. |
| Script | Preflight mong ap-southeast-1; check SAM lint chỉ định ap-southeast-1. [preflight.ps1:169](../scripts/preflight.ps1#L169), [check.ps1:63](../scripts/check.ps1#L63). | Sandbox đổi kiểm tra region sang us-east-1 và checklist AWS Academy. |
| Cấu hình bỏ qua Git | `backend/samconfig.toml:7,14` đang us-east-1 trên workspace đã đọc. | Runbook dùng config-env personal và chỉ định region/Stage tường minh; không dùng default của lab. Cấu hình máy người deploy `(chưa xác minh)`. |
| Tên bucket | Có AccountId + Stage, **không có region**. [template.yaml:185](../backend/template.yaml#L185), [dòng 215](../backend/template.yaml#L215). | Nếu cùng account/Stage đã tạo bucket trong vùng khác, deploy Singapore có thể vướng tên bucket. Kiểm tra Console trước, không tự xóa dữ liệu lab. |
| SMTP/SSM | Tên tham số cố định, dùng chung giữa các Stage trong một account/region. [template.yaml:37](../backend/template.yaml#L37). | Không giả định có sẵn secret từ tài khoản lab; chuẩn bị riêng. |

Preflight không thay thế IAM/runtime smoke test: chỉ đọc metadata SSM, không xác minh mật khẩu; nhãn “IAM User” cũng không kiểm chứng MFA. Ngoài ra dòng 170–171 ghép `--profile <NAME>` thành một chuỗi có nguy cơ truyền sai đối số; hành vi trên CLI máy deploy `(chưa xác minh)`. Script in nguyên ARN ở dòng 160 nên không chia sẻ output thô dù phần Account riêng có mask. Nguồn: [scripts/preflight.ps1:148](../scripts/preflight.ps1#L148), [dòng 170](../scripts/preflight.ps1#L170), [dòng 185](../scripts/preflight.ps1#L185). Nếu FAIL, dừng và chẩn đoán riêng, không dùng -SkipAws như bằng chứng AWS đã sẵn sàng.

## (e) Chi phí và dọn dẹp

Không có ước lượng giá hiện hành đã xác minh. Budget 5 USD là giá trị cấu hình, **không phải lời hứa tổng chi phí** hay hard cap. Lambda, API, DynamoDB PAY_PER_REQUEST, Rekognition gọi theo khuôn mặt, lưu vector collection, S3, CloudFront/invalidation và log có khả năng phát sinh phí; số tiền, free tier, quota, độ trễ billing `(chưa xác minh)`. Căn cứ thành phần: [template.yaml:119](../backend/template.yaml#L119), [dòng 235](../backend/template.yaml#L235), [dòng 303](../backend/template.yaml#L303), [dòng 506](../backend/template.yaml#L506), [attendance_handler.py:118](../backend/src/handlers/attendance_handler.py#L118).

Giới hạn burst/rate không chặn tổng tiền; quét nhiều khuôn mặt và gửi SMTP tuần tự có thể vượt timeout 25s, dẫn đến retry/tính phí thêm. Requirements dùng `>=` nên phiên bản phụ thuộc khi build chưa được khóa chính xác. Nguồn: [template.yaml:88](../backend/template.yaml#L88), [dòng 427](../backend/template.yaml#L427), [attendance_handler.py:118](../backend/src/handlers/attendance_handler.py#L118), [dòng 269](../backend/src/handlers/attendance_handler.py#L269), [backend/src/requirements.txt:1](../backend/src/requirements.txt#L1). Kiểm thử tải/lớp lớn `(chưa xác minh)`.

Thứ tự teardown chi tiết có trong DEPLOY.md:

1. Ngừng sử dụng app, ghi lại output và collection thuộc đợt demo trước khi xóa bảng lớp.
2. Xóa đúng các collection do app tạo; chúng không phải tài nguyên CloudFormation. Xóa sinh viên chỉ DeleteFaces và xóa hồ sơ, không xóa collection. [classes_handler.py:43](../backend/src/handlers/classes_handler.py#L43), [students_handler.py:92](../backend/src/handlers/students_handler.py#L92).
3. Làm rỗng **hai** bucket trước `sam delete`; xác minh versioning/versions/delete markers nếu từng bật thủ công. Template không bật versioning hay cơ chế tự empty khi xóa stack: [template.yaml:182](../backend/template.yaml#L182), [dòng 212](../backend/template.yaml#L212). Trạng thái bucket thật `(chưa xác minh)`.
4. `sam delete` đúng stack/profile/region; kiểm tra tài nguyên sót, artifact bucket/build artifacts và phiên bản layer được giữ. Không mặc định mọi thứ đều biến mất: template không quản lý SSM/collection/log group tường minh; hành vi SAM transform/retention thực tế `(chưa xác minh)`. [template.yaml:43](../backend/template.yaml#L43), [dòng 289](../backend/template.yaml#L289).
5. Xóa SSM nếu không ứng dụng khác dùng; thu hồi Gmail App Password, credentials dành riêng cho demo khi không còn cần. Kiểm tra Billing/Budgets sau teardown; không cam kết “0 đồng” chỉ vì stack đã mất. Nguồn về secret được dùng: [mailer.py:26](../backend/src/common/mailer.py#L26).

Ảnh enrollment chỉ được **cố gắng xóa** trong finally của bước xử lý; delete lỗi được log nhưng response vẫn có rawPhotoPurged=true. Ảnh bị bỏ giữa upload và submit còn chờ lifecycle; ảnh attendance không có delete_object trong handler scan, cũng dựa lifecycle. Không tuyên bố mọi ảnh đều xóa tức thì. Nguồn: [enrollment_handler.py:116](../backend/src/handlers/enrollment_handler.py#L116), [dòng 122](../backend/src/handlers/enrollment_handler.py#L122), [attendance_handler.py:87](../backend/src/handlers/attendance_handler.py#L87), [template.yaml:195](../backend/template.yaml#L195). Thời điểm xóa thực tế `(chưa xác minh)`.

## (f) Quyết định quan trọng: 2–3 ảnh đăng ký nhưng chỉ một ảnh được index

**Hiện trạng đã đọc được:**

- State giữ tối đa 3 ảnh; submit bắt tối thiểu 2. [FaceEnrollmentModal.tsx:39](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L39), [dòng 59](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L59).
- Submit chỉ xin **một** presigned POST, upload `capturedPhotos[0].blob` và gọi processEnrollment một lần. [FaceEnrollmentModal.tsx:71](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L71), [dòng 78](../frontend/src/components/enrollment/FaceEnrollmentModal.tsx#L78).
- API gửi một `s3Key`, không gửi danh sách ảnh. Backend cấp key cố định theo student, đọc một object, kiểm tra một khuôn mặt và gọi IndexFaces với MaxFaces=1. FaceIds mới được hợp với danh sách cũ; đây là tích lũy qua các lần đăng ký, không phải tự index 2–3 thumbnail trong một lần submit. [api.ts:472](../frontend/src/services/api.ts#L472), [enrollment_handler.py:63](../backend/src/handlers/enrollment_handler.py#L63), [dòng 107](../backend/src/handlers/enrollment_handler.py#L107), [rekognition.py:66](../backend/src/common/rekognition.py#L66).
- Backend đòi consentAgreed/consentAt, nhưng hàm update_student_face_ids chỉ ghi faceIds/updatedAt; consentAt của lần đăng ký này chưa được hàm đó lưu. Không khẳng định đã có audit consent đầy đủ. [enrollment_handler.py:93](../backend/src/handlers/enrollment_handler.py#L93), [dynamodb.py:69](../backend/src/common/dynamodb.py#L69), [dòng 82](../backend/src/common/dynamodb.py#L82).

**Chỉ phân tích phương án, chưa thực hiện bất kỳ sửa đổi nào:**

| Phương án | File có thể cần sửa sau khi được giao riêng | Lợi ích và việc phải quyết định |
| --- | --- | --- |
| A. Chấp nhận một ảnh mẫu và làm yêu cầu sản phẩm trung thực | frontend/src/components/enrollment/FaceEnrollmentModal.tsx; tài liệu/yêu cầu tương ứng. | Ít thay đổi backend nhất; phải bỏ yêu cầu tối thiểu 2 ảnh và không hứa đa góc. Không cải thiện nhận diện bằng ảnh thứ hai/thứ ba. Đây là thay đổi ngoài nhiệm vụ tài liệu hiện tại. |
| B. Xử lý tuần tự từng ảnh bằng endpoint hiện có | FaceEnrollmentModal.tsx; có thể tách orchestration trong frontend/src/services/api.ts; cập nhật test ở đợt được phép riêng. | Mỗi ảnh lần lượt xin URL → upload → process/purge xong rồi mới ảnh kế. **Không chạy song song** vì key student.jpg cố định và read/append/update faceIds có thể ghi đè nhau. Cần quy tắc thành công từng phần, retry không tạo vector trùng, số ảnh tối thiểu thực sự được index và lưu consent. Backend bổ sung idempotency/audit nếu cần sẽ liên quan enrollment_handler.py và dynamodb.py. |
| C. Thiết kế batch nhiều ảnh rõ ràng | FaceEnrollmentModal.tsx, api.ts, backend/src/handlers/enrollment_handler.py, backend/src/common/rekognition.py, backend/src/common/dynamodb.py; template nếu đổi thời gian/quyền, và test liên quan. | Key riêng cho mỗi ảnh, contract danh sách s3Keys, tối đa 3, ràng buộc teacher/class/student, validate từng ảnh, merge faceIds và cleanup toàn bộ. Phải thiết kế rollback vector khi batch thất bại, idempotency và timeout; không coi giao dịch DynamoDB là giao dịch xuyên cả Rekognition/S3. Chi phí và lợi ích độ chính xác cần đo `(chưa xác minh)`. |

**Nhóm cần chốt trước bảo vệ:** sản phẩm hiện tại tuyên bố “một ảnh được index” hay sẽ giao một đợt triển khai đa ảnh riêng; tiêu chí thành công 1/2/3 ảnh, xử lý lỗi từng phần và bằng chứng consent. Không được dùng số thumbnail làm bằng chứng đa ảnh đã được index.

Điểm tương tự ở attendance: cho chụp tối đa 4 ảnh nhưng upload ảnh đầu; photoCount chỉ ảnh hưởng mock, request production chỉ có sessionId/s3Key. [AttendanceScanModal.tsx:34](../frontend/src/components/attendance/AttendanceScanModal.tsx#L34), [dòng 59](../frontend/src/components/attendance/AttendanceScanModal.tsx#L59), [api.ts:554](../frontend/src/services/api.ts#L554), [dòng 646](../frontend/src/services/api.ts#L646). Không giới thiệu là đã ghép nhiều góc ảnh trên AWS.

## Những việc chưa xác minh

- Danh tính/quyền account cá nhân, MFA, region/profile thực tế, quota và Billing/Budgets.
- AWS CLI có hỗ trợ aws login, SAM đọc được phiên đăng nhập đó, Docker/build container/Python 3.12 và lỗi Optional nêu trên.
- SSM/KMS/Gmail thật, STARTTLS từ Lambda, khả năng nhận email, hạn mức gửi.
- Stack/Outputs đã tạo, JWT/CORS/upload/PWA thực tế, 14 route đều khóa khi thiếu token.
- Chi phí/free tier, tốc độ xử lý lớp thật, tỷ lệ nhận diện, lifecycle/teardown/retention thực tế.

Tất cả các mục trong danh sách này: **(chưa xác minh)**. Không lấy README, mock hoặc test local làm bằng chứng các mục này đã pass trên AWS.
