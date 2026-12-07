"""One validated source for recognition thresholds; environment overrides at cold start."""
from dataclasses import dataclass
import math
import os


def number(name, default, low, high):
    value = float(os.environ.get(name, default))
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"Invalid recognition setting: {name}")
    return value


@dataclass(frozen=True)
class RecognitionConfig:
    search: float = 80
    present: float = 90
    brightness: float = 30
    sharpness: float = 30
    confidence: float = 99
    min_face_pixels: float = 80
    max_pose: float = 25
    occlusion_confidence: float = 80
    duplicate_similarity: float = 90
    ambiguity_margin: float = 5

    @classmethod
    def from_environment(cls):
        result = cls(**{name: number(f"FACE_{name.upper()}", default, 0, 10000 if name == "min_face_pixels" else 100)
                        for name, default in cls().__dict__.items()})
        if result.search > result.present:
            raise ValueError("FACE_SEARCH must be <= FACE_PRESENT")
        return result


settings = RecognitionConfig.from_environment()
