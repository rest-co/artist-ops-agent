"""두 시점의 문서를 문단 제목 기준으로 비교한다.

이 파일에는 DB도 네트워크도 없다. 입력을 주면 항상 같은 결과가 나오는 함수만
있다. 이런 걸 **순수 함수**라고 하고, 테스트가 가장 쉽다. 실제로 이 파일의
테스트는 DB를 띄우지 않는다.

핵심 아이디어 하나. 문서를 통짜 텍스트로 비교하면 "3번째 줄이 바뀜" 같은 결과가
나와서 무엇이 바뀐 건지 알 수 없다. 그래서 문서를 `{문단 제목: 본문}` 형태로
만들어두고 **제목을 열쇠 삼아** 비교한다. 그러면 "'논란' 문단이 수정됨"처럼
사람이 읽을 수 있는 결과가 된다.
"""

from difflib import SequenceMatcher, unified_diff


def _line_diff(before: str, after: str) -> dict:
    lines = list(
        unified_diff(
            before.splitlines(),
            after.splitlines(),
            fromfile="before",
            tofile="after",
            lineterm="",
        )
    )
    return {"before": before, "after": after, "diff": "\n".join(lines)}


def compare_sections(
    previous: dict[str, str], current: dict[str, str]
) -> list[dict]:
    """이전 문단들과 현재 문단들을 비교해 변경 목록을 만든다.

    dict의 키끼리는 집합처럼 뺄셈과 교집합을 할 수 있다. 이 성질만으로 세 가지를
    구분할 수 있다.

        previous - current   이전에만 있음  → 삭제됨
        current - previous   지금만 있음    → 추가됨
        previous & current   둘 다 있음     → 내용이 다르면 수정됨

    수정된 경우에는 얼마나 달라졌는지도 함께 남긴다(similarity). 0에 가까우면
    거의 새로 쓴 것이고 1에 가까우면 몇 글자만 고친 것이다.
    """
    changes: list[dict] = []

    for heading in previous.keys() - current.keys():
        changes.append(
            {
                "section": heading,
                "change_type": "deleted",
                "before": previous[heading],
                "after": None,
                "similarity": 0.0,
            }
        )

    for heading in current.keys() - previous.keys():
        changes.append(
            {
                "section": heading,
                "change_type": "added",
                "before": None,
                "after": current[heading],
                "similarity": 0.0,
            }
        )

    for heading in previous.keys() & current.keys():
        before = previous[heading]
        after = current[heading]
        if before != after:
            similarity = SequenceMatcher(None, before, after).ratio()
            changes.append(
                {
                    "section": heading,
                    "change_type": "modified",
                    **_line_diff(before, after),
                    "similarity": round(similarity, 4),
                }
            )

    # 추가 → 수정 → 삭제 순으로 정렬한다. 운영자가 먼저 봐야 할 것이 새로 생긴
    # 내용이기 때문이다. 같은 종류끼리는 제목 순으로 두어 매번 같은 순서가 되게 한다.
    order = {"added": 0, "modified": 1, "deleted": 2}
    return sorted(changes, key=lambda item: (order[item["change_type"]], item["section"]))

