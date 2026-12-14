"""Prepare an unmeasured, private meeting workspace; never generate photos, consent or passing results."""
import argparse
import csv
import json
from pathlib import Path


CASES = (
    ("consent", "Xác nhận người trong ảnh đã đồng ý", "Có bằng chứng đồng ý và quyền rút lại; chưa có thì không upload"),
    ("split", "Chụp ảnh điểm danh riêng với ảnh ghi danh", "Không dùng lại ảnh ghi danh, kể cả đổi tên file"),
    ("ground-truth", "Ghi danh sách thực sự có mặt trước khi xem AI", "Điền expectedPresent của từng run và chốt tiêu chí nghiệm thu"),
    ("login", "Đăng nhập và đổi mật khẩu tạm", "Vào dashboard; reload yêu cầu đăng nhập lại"),
    ("camera", "Thử camera điện thoại, đổi camera, đóng/mở", "Xin quyền đúng; đóng/unmount dừng camera"),
    ("enroll-2", "Ghi danh hai ảnh riêng, mỗi ảnh đúng một mặt", "registeredCount=2, receipt consent, ảnh thô được purge"),
    ("enroll-3", "Ghi danh ba ảnh của người khác hoặc lớp test khác", "registeredCount=3; không chỉ dùng ảnh đầu"),
    ("single", "Quét một ảnh của nhóm đã ghi danh", "Lưu dự đoán trước review, lỗi không bị đổi thành vắng"),
    ("multi", "Quét 2–4 ảnh cùng buổi, cùng ground truth", "Một manifest sau đủ upload; kết quả gộp, không trùng sinh viên"),
    ("unknown", "Thử người đã đồng ý nhưng chưa ghi danh", "Hiện người lạ; không tự gán sang sinh viên gần giống"),
    ("no-face", "Thử ảnh không có mặt", "422; không có danh sách vắng và confirm bị chặn"),
    ("review", "Xử lý uncertain/cờ trùng mặt trên ảnh thật", "Người duyệt quyết định; giữ riêng số liệu AI trước sửa tay"),
    ("confirm", "Confirm và bấm lặp cùng nội dung", "Đủ roster, không còn uncertain; không reset checkpoint hoặc gửi lặp"),
    ("mail", "Gửi DEMO chỉ tới email nhận thử đã đồng ý", "Đối chiếu sent với Inbox/Spam; unknown phải đối soát trước retry"),
    ("csv", "Xuất báo cáo sau confirm", "Đúng roster, UTF-8 BOM, chống formula injection"),
    ("withdraw", "Thu hồi biometric của hồ sơ test", "Vector bị xóa, vẫn có thể điểm danh thủ công; kiểm lifecycle ảnh"),
    ("owner", "Giảng viên khác truy cập lớp test", "403; không đọc/sửa/export lớp không thuộc mình"),
    ("pwa", "Cài PWA, offline rồi thử API", "Tài nguyên tĩnh dùng được; API/ảnh không nằm trong SW cache"),
    ("cleanup", "Dọn đúng dữ liệu test của lượt họp", "Không còn job đang chạy; không xóa dữ liệu thật hoặc reset Lab"),
)


def prepare(data_dir, output_dir, participants=2, samples=3):
    root = Path(__file__).resolve().parents[1]
    data_dir, output_dir = data_dir.resolve(), output_dir.resolve()
    if not data_dir.is_relative_to(root / "evaluation-data") or not output_dir.is_relative_to(root / "evaluation-results"):
        raise ValueError("Meeting workspaces must stay inside ignored evaluation-data/ and evaluation-results/")
    if not 1 <= participants <= 20 or samples not in (2, 3):
        raise ValueError("Use 1..20 participants and 2 or 3 enrollment photos")
    manifest = data_dir / "acceptance.json"
    checklist = output_dir / "meeting-checklist.csv"
    if manifest.exists() or checklist.exists():
        raise ValueError("Workspace already has a manifest or checklist; existing files are preserved")
    ids = [f"S{index:03d}" for index in range(1, participants + 1)]
    payload = {"consentConfirmed": False, "participants": [
        {"id": sid, "enrollment": [f"enrollment/{sid}/{sample:02d}.jpg" for sample in range(1, samples + 1)]}
        for sid in ids], "runs": [
        {"id": "r001", "scenario": "normal-front", "photos": ["classroom/01.jpg"], "expectedPresent": None},
        {"id": "r002", "scenario": "normal-front", "photos": ["classroom/01.jpg", "classroom/02.jpg", "classroom/03.jpg"],
         "expectedPresent": None}]}
    for sid in ids:
        (data_dir / "enrollment" / sid).mkdir(parents=True, exist_ok=True)
    (data_dir / "classroom").mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    with manifest.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    with checklist.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["case_id", "action", "expected", "status", "observed", "evidence", "time"])
        writer.writerows((key, action, expected, "NOT_RUN", "", "", "") for key, action, expected in CASES)
    return manifest, checklist


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=root / "evaluation-data/meeting")
    parser.add_argument("--output-dir", type=Path, default=root / "evaluation-results/meeting")
    parser.add_argument("--participants", type=int, default=2)
    parser.add_argument("--samples", type=int, choices=(2, 3), default=3)
    args = parser.parse_args()
    try:
        prepare(args.data_dir, args.output_dir, args.participants, args.samples)
    except (OSError, ValueError):
        parser.exit(1, "Preparation stopped; check workspace paths, existing files and sample counts. Nothing is marked as passed.\n")
    print("Private meeting workspace prepared. No photos, consent or measured results generated.")
    print("Fill photos and expectedPresent yourself; set consentConfirmed only after obtaining permission.")
    print("All checklist cases remain NOT_RUN until the team actually tests them.")


if __name__ == "__main__":
    main()
