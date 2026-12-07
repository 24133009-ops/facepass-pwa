"""Bounded JPEG validation before sending untrusted uploads to Rekognition."""
import io
import warnings
from PIL import Image, UnidentifiedImageError
from common.operations import RequestError

MAX_BYTES = 5242880
MIN_BYTES = 1000
MAX_PIXELS = 20_000_000


def read_jpeg(s3_object):
    if s3_object.get("ContentType", "").split(";", 1)[0].strip().lower() != "image/jpeg":
        s3_object["Body"].close()
        raise RequestError("Ảnh tải lên phải có Content-Type image/jpeg", 415)
    stream = s3_object["Body"]
    try:
        data = stream.read(MAX_BYTES + 1)
    finally:
        stream.close()
    if not MIN_BYTES <= len(data) <= MAX_BYTES or not data.startswith(b"\xff\xd8\xff"):
        raise RequestError("Ảnh JPEG không hợp lệ hoặc vượt giới hạn dung lượng", 415)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format != "JPEG" or image.width * image.height > MAX_PIXELS:
                    raise RequestError("Định dạng/kích thước ảnh không hợp lệ", 415)
                image.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise RequestError("Không đọc được ảnh JPEG hợp lệ", 415) from None
    return data
