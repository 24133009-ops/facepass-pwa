# Cleanup

> Migrated from the previous README. These are operator instructions, not evidence of deployment. See [DEPLOY.md](DEPLOY.md), [PRIVACY.md](PRIVACY.md) and [HARDENING_PROGRESS.md](HARDENING_PROGRESS.md) for current gates and limits. No commands in this document were executed against AWS during hardening.

## 🧹 9. Quy Trình Dọn Dẹp Toàn Diện Tránh Phát Sinh Chi Phí (Clean-Up / Teardown)

Khi môn học kết thúc hoặc không còn nhu cầu sử dụng, để đưa chi phí vận hành về 0 đồng và xóa toàn bộ dữ liệu:

### Bước 1: Xóa các Rekognition Collection
Liệt kê và xóa các collection nhận diện khuôn mặt của các lớp:
```powershell
# Liệt kê danh sách collections
aws rekognition list-collections --region ap-southeast-1

# Xóa từng collection (ví dụ: facepass-cls-01)
aws rekognition delete-collection --collection-id "facepass-cls-01" --region ap-southeast-1
```

### Bước 2: Làm Rỗng 2 S3 Bucket (Kiểm tra Versioning)
CloudFormation sẽ không thể xóa S3 Bucket nếu bên trong bucket còn chứa đối tượng. Mặc định template không bật tính năng Versioning:

```powershell
$FRONTEND_BUCKET = "facepass-frontend-123456789012-prod"
$PHOTO_BUCKET = "facepass-photos-123456789012-prod"

aws s3 rm "s3://$FRONTEND_BUCKET" --recursive --region ap-southeast-1
aws s3 rm "s3://$PHOTO_BUCKET" --recursive --region ap-southeast-1
```
> **Lưu ý về Bucket Versioning:** Nếu bạn đã bật thủ công tính năng Versioning trên AWS Console, lệnh `s3 rm` thông thường chỉ tạo delete-marker và không xóa sạch các phiên bản cũ. Trong trường hợp đó, bạn vào AWS S3 Console -> chọn từng bucket -> nhấn nút **Empty** -> gõ chữ *permanently delete* để xóa sạch toàn bộ các phiên bản.

### Bước 3: Xóa 2 Tham Số SSM Parameter Store
```powershell
aws ssm delete-parameter --name "/facepass/gmail/username" --region ap-southeast-1
aws ssm delete-parameter --name "/facepass/gmail/app_password" --region ap-southeast-1
```

### Bước 4: Xóa Các CloudWatch Log Groups
Kiểm tra cấu hình `FunctionName` trong template bằng lệnh:
```powershell
Select-String -Path backend\template.yaml -Pattern "FunctionName|DeletionPolicy|Versioning"
```
Xác nhận tên các hàm đã khớp đúng với danh sách `$FUNCTIONS` bên dưới và thực thi xóa sạch logs:
```powershell
$FUNCTIONS = @(
  "facepass-classes-prod",
  "facepass-students-prod",
  "facepass-enrollment-prod",
  "facepass-attendance-prod"
)

foreach ($fn in $FUNCTIONS) {
  aws logs delete-log-group --log-group-name "/aws/lambda/$fn" --region ap-southeast-1 2>$null
}
```

### Bước 5: Kiểm Tra DeletionPolicy & Xóa Stack Bằng SAM CLI
Trong `backend/template.yaml`, toàn bộ các tài nguyên DynamoDB, Cognito, API Gateway, CloudFront và S3 đều **không đặt `DeletionPolicy: Retain`** (toàn bộ sẽ tự động được xóa đồng bộ cùng CloudFormation Stack).

Thực hiện xóa toàn bộ hạ tầng:
```powershell
Set-Location -Path C:\dev\facepass-pwa\backend
sam delete --stack-name facepass-pwa-prod --region ap-southeast-1 --no-prompts
```

### Bước 6: Kiểm Tra Xác Nhận Cuối Cùng
Chạy lệnh kiểm tra xác nhận stack đã biến mất khỏi CloudFormation:
```powershell
aws cloudformation describe-stacks --stack-name facepass-pwa-prod --region ap-southeast-1
```
> **Kết quả mong đợi:** AWS CLI trả về thông báo lỗi:
> `ValidationError: Stack with id facepass-pwa-prod does not exist.`
>
> ⚠️ **Khuyến nghị tài chính:** Hãy **kiểm tra lại trang AWS Billing & Cost Management sau 1–2 ngày** để chắc chắn chi phí đã dừng phát sinh từ bất kỳ dịch vụ hay tài nguyên ngầm nào.

### Bước 7: Xóa Vĩnh Viễn AWS Access Key
Để triệt tiêu hoàn toàn mọi rủi ro rò rỉ thông tin xác thực sau khi hoàn thành môn học:
1. Đăng nhập AWS IAM Console -> chọn mục **Users** -> bấm vào user của bạn (`facepass-deployer`).
2. Chuyển sang tab **Security credentials** -> cuộn xuống mục **Access keys**.
3. Bấm vào nút hành động của Access Key -> chọn **Delete** để xóa vĩnh viễn key.
*(Chính sách thống nhất: Đặt **Inactive** khi tạm dừng/không sử dụng, và **Xóa vĩnh viễn (Delete)** ngay sau khi hoàn tất dọn dẹp).*

---
