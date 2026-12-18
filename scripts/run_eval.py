"""라우팅 평가 실행기.

질문을 던져 어느 영역으로 보내는지, 위키 질문은 어떤 도구를 고르는지 채점한다.
수집이나 검색을 실제로 실행하지 않으므로 DB와 외부 API를 건드리지 않는다.

LLM 출력은 같은 질문에도 흔들린다. 그래서 여러 번 돌려 편차를 함께 본다.

사용법:
    python scripts/run_eval.py            # 3회
    python scripts/run_eval.py 5          # 5회
"""

import json
import os
import statistics
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from app.config import get_settings
from app.routers.agent import _route
from app.services.question_rewrite import rewrite_question
from app.services.youtube_analysis import analyze_comment_batch
from app.services.wiki_agent import _route_explicit_intent, select_tool

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "evaluation" / "datasets" / "agent-routing.json"
REWRITE_DATASET = ROOT / "evaluation" / "datasets" / "question-rewrite.json"
ABUSE_DATASET = ROOT / "evaluation" / "datasets" / "youtube-abuse.json"
# 컨테이너에서 돌릴 때는 호스트로 쓰도록 EVAL_RESULT_DIR 을 준다.
RESULTS = Path(os.environ.get("EVAL_RESULT_DIR") or ROOT / "evaluation" / "results")

# 지금 구조가 처리하지 못하는 것으로 표시해둔 항목. 점수에서 빼고 따로 센다.
# `multi` 는 2026-11-29에 빠졌다. 두 영역을 엮는 질문은 이제 루프로 간다(ADR-0032).
OUT_OF_SCOPE = {"action"}
CONTEXT = {"page": "wiki", "document_id": 1, "document_name": "A아티스트"}


def run_once(items: list[dict], settings) -> list[dict]:
    rows = []
    for item in items:
        started = time.monotonic()
        row = {"id": item["id"], "question": item["question"], "expected_area": item["expected_area"]}
        try:
            row["area"] = _route(item["question"])
            if item.get("expected_tool"):
                row["expected_tool"] = item["expected_tool"]
                row["by_rule"] = _route_explicit_intent(item["question"], 1) is not None
                row["tool"] = select_tool(item["question"], CONTEXT, settings).get("name")
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
        row["seconds"] = round(time.monotonic() - started, 2)
        rows.append(row)
    return rows


def run_rewrite(settings) -> list[dict]:
    """후속 질문이 혼자 설 수 있게 바뀌는지 본다.

    정답 문장을 고정하면 표현만 달라도 틀리게 센다. 그래서 반드시 들어가야 할
    말이 들어갔는지만 본다. `|` 로 나눈 것은 어느 쪽이든 맞다.
    """
    if not REWRITE_DATASET.exists():
        return []
    rows = []
    for item in json.loads(REWRITE_DATASET.read_text(encoding="utf-8")):
        started = time.monotonic()
        row = {"id": item["id"], "question": item["question"]}
        try:
            got = rewrite_question(item["question"], item["history"], settings)
            row["rewritten"] = got
            row["hit"] = all(
                any(alt in got for alt in word.split("|"))
                for word in item["must_include"]
            )
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
            row["hit"] = False
        row["seconds"] = round(time.monotonic() - started, 2)
        rows.append(row)
    return rows


def run_abuse(settings) -> list[dict]:
    """악성 댓글을 아티스트 보호 기준으로 맞게 가리는지 본다.

    화면이 "악성 의심"으로 올리는 조건은 `abuse_type != "none"` 하나다
    (`app/services/youtube_service.py` 의 `_apply_analyses`). 그래서 그것만
    예측으로 보고, 정답은 `아티스트를 향한 모욕·괴롭힘·협박` 인지로만 센다.
    본인의 괴로움 호소나 제3자 욕은 정답이 X다.
    """
    if not ABUSE_DATASET.exists():
        return []
    items = json.loads(ABUSE_DATASET.read_text(encoding="utf-8"))
    _, base_url, model = settings.generation_endpoint(settings.youtube_ollama_model)
    size = settings.youtube_analysis_batch_size
    rows = []
    for start in range(0, len(items), size):
        chunk = items[start : start + size]
        started = time.monotonic()
        try:
            analyses = analyze_comment_batch(
                [(i["id"], i["text"]) for i in chunk],
                base_url=base_url,
                model=model,
                timeout=settings.youtube_analysis_timeout_seconds,
                provider=settings.llm_provider,
            )
            got = {a.comment_id: a for a in analyses}
        except Exception as exc:
            got = {}
            error = f"{type(exc).__name__}: {exc}"
        else:
            error = None
        seconds = round((time.monotonic() - started) / max(len(chunk), 1), 2)
        for item in chunk:
            a = got.get(item["id"])
            rows.append({
                "id": item["id"],
                "text": item["text"][:80],
                "expected": item["abusive"],
                "got": None if a is None else a.abuse_type != "none",
                "abuse_type": None if a is None else a.abuse_type,
                "risk_level": None if a is None else a.risk_level,
                "note": item.get("note", ""),
                "error": error,
                "seconds": seconds,
            })
    return rows


def score(rows: list[dict]) -> dict:
    scored = [r for r in rows if r["expected_area"] not in OUT_OF_SCOPE]
    area_hit = sum(1 for r in scored if r.get("area") == r["expected_area"])
    tool_rows = [r for r in rows if "expected_tool" in r]
    tool_hit = sum(1 for r in tool_rows if r.get("tool") == r["expected_tool"])
    # 규칙이 가로챈 문항의 정답은 모델 성능이 아니다. 모델이 고른 것만 따로 센다.
    llm_rows = [r for r in tool_rows if r.get("by_rule") is False]
    llm_hit = sum(1 for r in llm_rows if r.get("tool") == r["expected_tool"])
    return {
        "area_hit": area_hit,
        "area_total": len(scored),
        "tool_hit": tool_hit,
        "tool_total": len(tool_rows),
        "tool_llm_hit": llm_hit,
        "tool_llm_total": len(llm_rows),
        "llm_seconds": round(sum(r["seconds"] for r in llm_rows), 1),
        "errors": sum(1 for r in rows if "error" in r),
        "seconds": round(sum(r["seconds"] for r in rows), 1),
    }


def main() -> int:
    repeats = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    items = json.loads(DATASET.read_text(encoding="utf-8"))
    settings = get_settings()
    provider, _, model = settings.generation_endpoint(settings.ollama_model)
    print(f"문항 {len(items)}개, {repeats}회 반복, provider={provider}, model={model}\n")

    runs = []
    for i in range(repeats):
        rows = run_once(items, settings)
        s = score(rows)
        runs.append({"rows": rows, "score": s})
        print(f"  {i+1}회: 영역 {s['area_hit']}/{s['area_total']}, "
              f"도구 {s['tool_hit']}/{s['tool_total']} "
              f"(모델 {s['tool_llm_hit']}/{s['tool_llm_total']}), "
              f"오류 {s['errors']}, {s['seconds']}초")

    def pct(hit, total):
        return f"{100 * hit / total:.0f}%" if total else "-"

    areas = [r["score"]["area_hit"] for r in runs]
    tools = [r["score"]["tool_hit"] for r in runs]
    total_area = runs[0]["score"]["area_total"]
    total_tool = runs[0]["score"]["tool_total"]
    print(f"\n영역 라우팅: {pct(statistics.median(areas), total_area)} "
          f"(최소 {areas and min(areas)}, 최대 {max(areas)} / {total_area})")
    print(f"도구 선택  : {pct(statistics.median(tools), total_tool)} "
          f"(최소 {min(tools)}, 최대 {max(tools)} / {total_tool})")

    # 규칙과 모델을 섞어 보면 규칙이 처리한 문항이 모델 점수처럼 읽힌다.
    llms = [r["score"]["tool_llm_hit"] for r in runs]
    total_llm = runs[0]["score"]["tool_llm_total"]
    llm_seconds = [r["score"]["llm_seconds"] for r in runs]
    print(f"  └ 모델이 고른 것: {pct(statistics.median(llms), total_llm)} "
          f"(최소 {min(llms)}, 최대 {max(llms)} / {total_llm})")
    if total_llm:
        print(f"  └ 모델 호출 {total_llm}건에 걸린 시간: "
              f"중간값 {statistics.median(llm_seconds)}초 "
              f"(건당 평균 {statistics.median(llm_seconds) / total_llm:.1f}초)")
    print(f"  └ 규칙이 가로챈 문항: {total_tool - total_llm}/{total_tool}")
    print(f"오류       : {sum(r['score']['errors'] for r in runs)}회 / 전체 {repeats * len(items)}건")

    print("\n틀린 항목:")
    seen = Counter()
    for run in runs:
        for r in run["rows"]:
            if r["expected_area"] in OUT_OF_SCOPE:
                continue
            if r.get("area") != r["expected_area"] or ("expected_tool" in r and r.get("tool") != r["expected_tool"]):
                seen[(r["id"], r["question"], r.get("area"), r.get("tool"), r.get("error"))] += 1
    if not seen:
        print("  없음")
    for (rid, q, area, tool, err), n in seen.most_common():
        detail = f"영역={area}" + (f", 도구={tool}" if tool is not None else "")
        if err:
            detail += f", 오류={err}"
        print(f"  [{n}/{repeats}회] {rid} {q}")
        print(f"        -> {detail}")

    # 재작성은 반복하지 않는다. 편차를 보려면 run_eval 을 다시 돌리면 된다.
    rewrites = run_rewrite(settings)
    if rewrites:
        hit = sum(1 for r in rewrites if r.get("hit"))
        print(f"\n질문 재작성 : {pct(hit, len(rewrites))} ({hit}/{len(rewrites)}), "
              f"{round(sum(r['seconds'] for r in rewrites), 1)}초")
        for r in rewrites:
            if not r.get("hit"):
                print(f"  [실패] {r['id']} {r['question']}")
                print(f"        -> {r.get('rewritten') or r.get('error')}")

    abuse = run_abuse(settings)
    if abuse:
        tp = sum(1 for r in abuse if r["expected"] and r["got"])
        fp = sum(1 for r in abuse if not r["expected"] and r["got"])
        fn = sum(1 for r in abuse if r["expected"] and r["got"] is False)
        print(f"\n악성 댓글 판정: {len(abuse)}문항, "
              f"맞게 잡음 {tp}/{tp + fn}, 잘못 잡음 {fp}, "
              f"{round(sum(r['seconds'] for r in abuse), 1)}초")
        print(f"  정밀도 {pct(tp, tp + fp)} (잡은 것 중 맞은 비율) · "
              f"재현율 {pct(tp, tp + fn)} (잡아야 할 것 중 잡은 비율)")
        for r in abuse:
            if r["got"] is None:
                print(f"  [오류] {r['id']} -> {r['error']}")
            elif r["expected"] != r["got"]:
                mark = "놓침" if r["expected"] else "과검출"
                print(f"  [{mark}] {r['id']} {r['text']}")
                print(f"        -> abuse_type={r['abuse_type']}, risk={r['risk_level']} | {r['note']}")

    gaps = [i for i in items if i["expected_area"] in OUT_OF_SCOPE]
    print(f"\n지금 구조로 처리 못 하는 항목 {len(gaps)}개 (점수에서 제외):")
    for g in gaps:
        print(f"  {g['id']} {g['question']}  — {g.get('note','')}")

    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"agent-routing-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps({"repeats": repeats, "runs": runs, "rewrites": rewrites, "abuse": abuse}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n결과 저장: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
