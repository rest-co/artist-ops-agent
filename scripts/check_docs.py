"""문서 링크, 평가 데이터셋, API 명세의 기본 일관성을 검사한다."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.main import app  # noqa: E402


MARKDOWN_LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def markdown_files() -> list[Path]:
    top_level = [ROOT / "README.md", ROOT / "CHANGELOG.md", ROOT / "CONTRIBUTING.md"]
    return [*top_level, *sorted((ROOT / "docs").rglob("*.md"))]


def check_relative_links() -> tuple[int, list[str]]:
    checked = 0
    missing: list[str] = []
    for document in markdown_files():
        text = document.read_text(encoding="utf-8")
        for target in MARKDOWN_LINK.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            relative = target.split("#", 1)[0]
            if not relative:
                continue
            checked += 1
            resolved = (document.parent / relative).resolve()
            if not resolved.exists():
                missing.append(f"{document.relative_to(ROOT)} -> {target}")
    return checked, missing


def check_evaluation_json() -> int:
    path = ROOT / "evaluation" / "datasets" / "wiki-qa.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not payload:
        raise ValueError("평가 데이터셋은 비어 있지 않은 배열이어야 합니다.")
    required = {"id", "question", "scope", "should_find"}
    for index, case in enumerate(payload):
        missing = required - case.keys()
        if missing:
            raise ValueError(f"평가 항목 {index} 필드 누락: {sorted(missing)}")
    return len(payload)


def check_api_documentation() -> int:
    api_document = (ROOT / "docs" / "api.md").read_text(encoding="utf-8")
    public_paths = {
        path
        for path in app.openapi()["paths"]
        if path == "/health"
        or path.startswith(("/wiki", "/chat", "/news", "/youtube"))
    }
    missing = sorted(path for path in public_paths if path not in api_document)
    if missing:
        raise ValueError(f"API 명세에 없는 경로: {missing}")
    return len(public_paths)


def main() -> None:
    link_count, missing_links = check_relative_links()
    if missing_links:
        raise SystemExit("깨진 문서 링크:\n" + "\n".join(missing_links))
    evaluation_count = check_evaluation_json()
    api_count = check_api_documentation()
    print(
        "DOCS_CHECK_OK: "
        f"{len(markdown_files())} markdown files, "
        f"{link_count} relative links, "
        f"{evaluation_count} evaluation cases, "
        f"{api_count} API paths"
    )


if __name__ == "__main__":
    main()
