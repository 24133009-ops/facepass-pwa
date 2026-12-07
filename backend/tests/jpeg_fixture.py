"""Synthetic solid-color JPEG and complete DetectFaces response; no real face data."""
import io
from PIL import Image

buffer = io.BytesIO()
Image.new("RGB", (400, 400), "navy").save(buffer, format="JPEG")
JPEG = buffer.getvalue()
FACE = {"Confidence": 99.9, "Quality": {"Brightness": 90, "Sharpness": 90},
        "BoundingBox": {"Width": .5, "Height": .5, "Left": .2, "Top": .2},
        "Pose": {"Yaw": 0, "Pitch": 0, "Roll": 0}, "FaceOccluded": {"Value": False, "Confidence": 99.9}}
