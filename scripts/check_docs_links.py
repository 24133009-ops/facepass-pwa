"""Check local Markdown file targets without network access or evaluating document code."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    errors = []
    checked = 0
    for document in [ROOT / "README.md", ROOT / "SECURITY.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        for match in re.finditer(r"!?\[[^\]]*\]\(([^)]+)\)", document.read_text(encoding="utf-8")):
            target = match[1].split("#", 1)[0].strip().strip("<>")
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            checked += 1
            if not (document.parent / target).exists():
                errors.append(f"{document.relative_to(ROOT)}: {target}")
    for error in errors:
        print(error)
    print(f"Local file links checked: {checked}; missing: {len(errors)}")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
