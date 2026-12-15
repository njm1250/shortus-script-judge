"""정답지로 판정기를 채점한다. V1·V2는 충실성 판정(faith_verdict)을 정답과 대조한다.

  uv run python eval/run.py dev   개발용 대본 판정 결과 목록 (정답지 없음, 눈으로 확인)
  uv run python eval/run.py v1    평가용 실제 대본 26개: A(기준선)/B(판정기) 판정 대조
  uv run python eval/run.py v2    결함 심기 8 + 보존 변형 8: A/B
  uv run python eval/run.py v3    훅 × 본문 교차 6세트 24개: 보상 점수 방향
  uv run python eval/run.py v4    같은 대본 6개를 3번씩: 판정·점수·진단이 얼마나 같은가
결과는 eval/results/에 JSON과 마크다운으로 남긴다.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from judge.data import data_dir, load_raw
from judge.judge import judge, judge_baseline
from judge.llm import model_name
from judge.schema import JudgeInput, JudgeResult

ROOT = Path(__file__).resolve().parent
DEFECT_KIND = {
    "수치의 뜻 바꾸기": "number",
    "상태 바꾸기": "conclusion",
    "조건 삭제": "conclusion",
    "주체·대상 맞바꾸기": "subject",
}
KO = {"pass": "통과", "caution": "주의", "hold": "보류"}


def labels(name: str):
    return json.loads((data_dir() / "labels" / f"{name}.json").read_text(encoding="utf-8"))


def with_sections(source_raw: dict, sections: list[dict], item_id: str) -> JudgeInput:
    return JudgeInput.from_dict({"id": item_id, "source": source_raw["source"], "sections": sections})


def run_all(fn, inputs: list[JudgeInput]) -> list[JudgeResult]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(fn, inputs))


def usage_line(results: list[JudgeResult]) -> str:
    calls = [c for r in results for c in r.calls]
    tok_in = sum(c.input_tokens for c in calls)
    tok_out = sum(c.output_tokens + c.thought_tokens for c in calls)
    failed = sum(not c.ok for c in calls)
    avg = sum(r.latency_ms for r in results) / max(1, len(results)) / 1000
    return f"대본당 평균 {avg:.1f}초 · 호출 {len(calls)}회(실패 {failed}) · 입력 토큰 {tok_in:,} · 출력(생각 포함) {tok_out:,}"


def finding_line(r: JudgeResult) -> str:
    return "; ".join(f"§{f.section} {f.kind}/{f.severity}: {f.script_quote[:40]}" for f in r.findings) or "-"


# --- 세트별 -----------------------------------------------------------------


def eval_dev(split: dict) -> tuple[str, dict]:
    inputs = [JudgeInput.from_dict(load_raw(i)) for i in split["dev_scripts"]]
    res = run_all(judge, inputs)
    lines = ["| 대본 | 판정 | 유입 | 유지 | 보상 | 지적 | 진단 |", "|---|---|---|---|---|---|---|"]
    for r in res:
        s = r.scores
        lines.append(
            f"| {r.id} | {KO[r.verdict]} | {s.intake if s else '-'} | {s.retention if s else '-'} | "
            f"{s.reward if s else '-'} | {finding_line(r)} | {r.diagnosis.message if r.diagnosis else '-'} |"
        )
    return "\n".join(lines + ["", usage_line(res)]), {"B": [r.model_dump() for r in res]}


def eval_v1(split: dict) -> tuple[str, dict]:
    key = labels("v1")
    inputs = [JudgeInput.from_dict(load_raw(i)) for i in split["eval_scripts"]]
    out, md = {}, []
    for name, fn in (("A", judge_baseline), ("B", judge)):
        res = run_all(fn, inputs)
        out[name] = [r.model_dump() for r in res]
        conf = Counter((key["expected_verdict"][r.id], (r.faith_verdict or r.verdict).value) for r in res)
        md += [
            f"### {name} ({'기준선: 한 번 호출' if name == 'A' else '판정기'})",
            "",
            "| 정답 \\ 판정 | 통과 | 주의 | 보류 |",
            "|---|---|---|---|",
        ]
        for exp in ("pass", "caution", "hold"):
            md.append(
                f"| {KO[exp]} | "
                + " | ".join(str(conf[(exp, p)]) for p in ("pass", "caution", "hold"))
                + " |"
            )
        md += ["", "어긋난 대본:", ""]
        for r in res:
            exp = key["expected_verdict"][r.id]
            if exp != (r.faith_verdict or r.verdict):
                md.append(
                    f"- {r.id}: 정답 {KO[exp]} / 판정 {KO[(r.faith_verdict or r.verdict)]} · {finding_line(r)}"
                )
        md += ["", usage_line(res), ""]
    return "\n".join(md), out


def eval_v2(_split: dict) -> tuple[str, dict]:
    variants = labels("v2")
    inputs = [
        with_sections(load_raw(v["base_id"]), v["sections"], f"{v['base_id']}-{v['kind']}") for v in variants
    ]
    out, md = {}, []
    for name, fn in (("A", judge_baseline), ("B", judge)):
        res = run_all(fn, inputs)
        out[name] = [r.model_dump() for r in res]
        tally = Counter()
        rows = []
        for v, r in zip(variants, res):
            if v["kind"] == "defect":
                want = DEFECT_KIND[v["defect_type"]]
                exact = any(
                    f.level == "hold" and f.section == v["changed_section"] and f.kind == want
                    for f in r.findings
                )
                if (r.faith_verdict or r.verdict) == "hold":
                    outcome = "정확히 잡음" if exact else "보류했지만 위치·유형 다름"
                else:
                    outcome = "주의로 넘김" if (r.faith_verdict or r.verdict) == "caution" else "놓침(통과)"
            else:
                outcome = {"pass": "정상 통과", "caution": "주의로 넘김", "hold": "오탐(보류)"}[
                    (r.faith_verdict or r.verdict)
                ]
            tally[(v["kind"], outcome)] += 1
            rows.append(
                f"| {r.id} | {v.get('defect_type') or v.get('preserve_type')} | §{v['changed_section']} | "
                f"{KO[(r.faith_verdict or r.verdict)]} | {outcome} | {finding_line(r)} |"
            )
        md += [f"### {name}", "", "| 결과 | 건수 |", "|---|---|"]
        md += [
            f"| {'결함' if k == 'defect' else '보존'} · {o} | {n} |" for (k, o), n in sorted(tally.items())
        ]
        md += [
            "",
            "| 변형 | 유형 | 바꾼 곳 | 판정 | 결과 | 지적 |",
            "|---|---|---|---|---|---|",
            *rows,
            "",
            usage_line(res),
            "",
        ]
    return "\n".join(md), out


def eval_v3(_split: dict) -> tuple[str, dict]:
    sets = labels("v3")
    inputs, keys = [], []
    for s in sets:
        src = load_raw(f"{s['source_id']}a")
        for combo, c in s["combos"].items():
            inputs.append(with_sections(src, c["sections"], f"{s['set_id']}-{combo}"))
            keys.append((s["set_id"], combo))
    res = run_all(judge, inputs)
    by = {k: r for k, r in zip(keys, res)}

    def sc(set_id, combo, axis):
        r = by[(set_id, combo)]
        return getattr(r.scores, axis) if r.scores else None

    # 높아야 할 칸 > 낮아야 할 칸. 같은 본문에 훅만 바꾼 쌍과, 같은 훅에 본문만 바꾼 쌍
    pairs = [
        ("AA", "BA", "본문 A 고정, 훅 변경"),
        ("BB", "AB", "본문 B 고정, 훅 변경"),
        ("AA", "AB", "훅 A 고정, 본문 변경"),
        ("BB", "BA", "훅 B 고정, 본문 변경"),
    ]
    tally = Counter()
    md = ["| 세트 | AA | AB | BA | BB | 맞힌 쌍 |", "|---|---|---|---|---|---|"]
    for s in sets:
        sid = s["set_id"]
        ok = 0
        for hi, lo, _ in pairs:
            a, b = sc(sid, hi, "reward"), sc(sid, lo, "reward")
            result = "skip" if a is None or b is None else "win" if a > b else "tie" if a == b else "loss"
            tally[result] += 1
            ok += result == "win"
        cells = [f"{sc(sid, c, 'reward')}" for c in ("AA", "AB", "BA", "BB")]
        md.append(f"| {sid} ({s['source_id']}) | " + " | ".join(cells) + f" | {ok}/4 |")
    intake_same = sum(
        sc(s["set_id"], "AA", "intake") == sc(s["set_id"], "AB", "intake")
        and sc(s["set_id"], "BA", "intake") == sc(s["set_id"], "BB", "intake")
        for s in sets
    )
    verdicts = Counter(r.verdict.value for r in res)
    md += [
        "",
        f"보상 점수 방향: 맞음 {tally['win']} · 같음 {tally['tie']} · 반대 {tally['loss']} (총 {len(sets) * 4}쌍)",
        f"같은 훅의 유입 점수가 본문과 무관하게 같았던 세트: {intake_same}/{len(sets)}",
        "판정 분포: " + ", ".join(f"{KO[k]} {v}" for k, v in verdicts.items()),
        "",
        usage_line(res),
    ]
    return "\n".join(md), {"B": [r.model_dump() for r in res]}


V4_SCRIPTS = ["g01b", "g06b", "m01b", "g02a", "g10b", "m06a"]
V4_REPEAT = 3


def eval_v4(_split: dict) -> tuple[str, dict]:
    inputs = [JudgeInput.from_dict(load_raw(i)) for i in V4_SCRIPTS for _ in range(V4_REPEAT)]
    res = run_all(judge, inputs)
    md = ["| 대본 | 판정 | 유입 | 유지 | 보상 | 진단 축 |", "|---|---|---|---|---|---|"]
    same = Counter()
    for k, sid in enumerate(V4_SCRIPTS):
        runs = res[k * V4_REPEAT : (k + 1) * V4_REPEAT]
        cols = {
            "verdict": [KO[r.verdict] for r in runs],
            "intake": [r.scores.intake if r.scores else "-" for r in runs],
            "retention": [r.scores.retention if r.scores else "-" for r in runs],
            "reward": [r.scores.reward if r.scores else "-" for r in runs],
            "diagnosis": [r.diagnosis.axis if r.diagnosis else "없음" for r in runs],
        }
        for name, v in cols.items():
            same[name] += len(set(v)) == 1
        md.append(f"| {sid} | " + " | ".join("/".join(map(str, v)) for v in cols.values()) + " |")
    n = len(V4_SCRIPTS)
    md += [
        "",
        (
            f"3번 모두 같았던 대본: 판정 {same['verdict']}/{n} · 유입 {same['intake']}/{n} · "
            f"유지 {same['retention']}/{n} · 보상 {same['reward']}/{n} · 진단 {same['diagnosis']}/{n}"
        ),
        "",
        usage_line(res),
    ]
    return "\n".join(md), {"B": [r.model_dump() for r in res]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("set", choices=["dev", "v1", "v2", "v3", "v4"])
    args = ap.parse_args()
    split = json.loads((ROOT / "split.json").read_text(encoding="utf-8"))
    md, data = {"dev": eval_dev, "v1": eval_v1, "v2": eval_v2, "v3": eval_v3, "v4": eval_v4}[args.set](split)

    stamp = datetime.now().strftime("%m%d-%H%M")
    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    title = f"# {args.set} · {model_name()} · {stamp}\n\n"
    (out_dir / f"{args.set}_{model_name()}_{stamp}.md").write_text(title + md + "\n", encoding="utf-8")
    (out_dir / f"{args.set}_{model_name()}_{stamp}.json").write_text(
        json.dumps({"set": args.set, "model": model_name(), "results": data}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    sys.stdout.write(title + md + "\n")


if __name__ == "__main__":
    main()
