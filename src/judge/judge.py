"""판정 흐름.

길이 환산 → ①충실성 ∥ ②훅 기대 → ③시청 경험 → 인용 확인 → 판정·점수·진단.
보류는 ①만으로 정한다. ②③의 재미 점수는 영상을 막지 않는다.
단, 재미 축 하나가 바닥이면(볼 이유 없음, 답 없음 등) 통과를 주의로 올린다.

②는 첫 섹션만 본다. ②③을 한 번에 부르면 모델이 본문을 본 뒤 '첫 문장을 듣고 품은 기대'를
본문에 맞춰 적어서, 훅의 약속을 본문이 지켰는지 확인할 수 없게 된다.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from importlib.resources import files
from typing import Literal

from pydantic import BaseModel

from . import checks
from .llm import LLMError, call_json
from .schema import CallLog, Diagnosis, Finding, JudgeInput, JudgeResult, Kind, Scores, Verdict


def _prompt(name: str) -> str:
    return files("judge").joinpath(f"prompts/{name}.md").read_text(encoding="utf-8")


# --- LLM 출력 형태 ---------------------------------------------------------


class RawFinding(BaseModel):
    section: int
    kind: Kind
    severity: Literal["fatal", "unclear"]
    script_quote: str
    source_quote: str
    explanation: str


class FaithOut(BaseModel):
    findings: list[RawFinding]


class BaselineOut(BaseModel):
    verdict: Verdict
    findings: list[RawFinding]


class HookOut(BaseModel):
    expectation: str
    reason: Literal["clear", "weak", "none"]
    specificity: Literal["specific", "vague", "none"]
    empty_intro: bool
    note: str


class SectionRole(BaseModel):
    section: int
    contribution: Literal["new_info", "explains", "advances", "aids_understanding", "none"]
    lost_if_deleted: str


class FlowBreak(BaseModel):
    section: int
    kind: Literal["off_topic", "over_compressed"]
    quote: str
    why: str


class Blocker(BaseModel):
    section: int
    quote: str
    why: str


class Reward(BaseModel):
    fulfilled: Literal["full", "mostly", "partial", "none"]
    concreteness: Literal["specific", "vague", "none"]
    got: str
    missing: str


class ExperienceOut(BaseModel):
    sections: list[SectionRole]
    flow_breaks: list[FlowBreak]
    blockers: list[Blocker]
    reward: Reward


# --- 입력 문장 만들기 -------------------------------------------------------


def _script_block(inp: JudgeInput, secs: list[float]) -> str:
    return "\n".join(f"[{i}] ({secs[i - 1]}초) {s.text}" for i, s in enumerate(inp.sections, start=1))


def _faith_user(inp: JudgeInput, secs: list[float]) -> str:
    return "\n\n".join(
        [
            f"# 원문 제목\n{inp.source.title}",
            f"# 원문 본문\n{inp.source.body}",
            f"# 대본\n{_script_block(inp, secs)}",
        ]
    )


# --- 판정 ----------------------------------------------------------------


def _check_findings(raw: list[RawFinding], inp: JudgeInput) -> tuple[list[Finding], list[dict]]:
    """인용을 코드로 확인한다.

    대본 인용이 대본에 없으면 가리키는 곳이 없으니 버린다.
    원문 인용이 원문에 없으면 근거를 확인할 수 없으니 fatal이어도 보류 대신 주의로 낮춘다.
    """
    kept, dropped = [], []
    for f in raw:
        sec_ok = 1 <= f.section <= len(inp.sections)
        if not sec_ok or not checks.quote_found(f.script_quote, inp.sections[f.section - 1].text, min_len=2):
            dropped.append({"stage": "faithfulness", "reason": "대본 인용 불일치", **f.model_dump()})
            continue
        found = checks.quote_found(f.source_quote, inp.source.text)
        level = Verdict.HOLD if f.severity == "fatal" and found else Verdict.CAUTION
        kept.append(Finding(**f.model_dump(), source_quote_found=found, level=level))
    return kept, dropped


def _decide(findings: list[Finding]) -> tuple[Verdict, str]:
    if any(f.level == Verdict.HOLD for f in findings):
        return Verdict.HOLD, "원문과 뜻이 다릅니다."
    if findings:
        if any(f.severity == "fatal" and not f.source_quote_found for f in findings):
            return Verdict.CAUTION, "뜻이 다를 수 있습니다. 근거 문장이 원문에 없습니다."
        return Verdict.CAUTION, "원문과 뜻이 다를 수 있습니다."
    return Verdict.PASS, "원문과 다른 곳이 없습니다."


# --- 재미 점수 ------------------------------------------------------------

_REASON = {"clear": 2, "weak": 1, "none": 0}
_SPEC = {"specific": 2, "vague": 1, "none": 0}
_FULFILLED = {"full": 3, "mostly": 2, "partial": 1, "none": 0}


def _by_count(n: int) -> int:
    return 2 if n == 0 else 1 if n == 1 else 0


def _score(hook: HookOut, exp: ExperienceOut, inp: JudgeInput) -> tuple[Scores, ExperienceOut, list[dict]]:
    """점수는 LLM이 표시한 사건으로 코드가 계산한다. 인용이 대본에 없는 사건은 버린다."""
    n = len(inp.sections)
    dropped = []

    def valid(ev, stage):
        ok = 2 <= ev.section <= n and checks.quote_found(
            ev.quote, inp.sections[ev.section - 1].text, min_len=2
        )
        if not ok:
            dropped.append({"stage": stage, "reason": "대본 인용 불일치", **ev.model_dump()})
        return ok

    exp = exp.model_copy(
        update={
            "sections": [s for s in exp.sections if 2 <= s.section <= n],
            "flow_breaks": [b for b in exp.flow_breaks if valid(b, "flow_break")],
            "blockers": [b for b in exp.blockers if valid(b, "blocker")],
        }
    )
    idle = sum(1 for s in exp.sections if s.contribution == "none")
    reason = _REASON[hook.reason]
    scores = Scores(
        # 구체성은 볼 이유가 있는 만큼만 인정한다. 볼 이유가 약한데 이름·숫자만 구체적인 훅에 점수를 주지 않는다.
        intake=reason + min(_SPEC[hook.specificity], reason) + (0 if hook.empty_intro else 1),
        retention=_by_count(idle) + _by_count(len(exp.flow_breaks)) + (0 if exp.blockers else 1),
        reward=_FULFILLED[exp.reward.fulfilled] + _SPEC[exp.reward.concreteness],
    )
    return scores, exp, dropped


DIAGNOSE_AT = 2


def _floor_reason(scores: Scores) -> str | None:
    """재미 축이 바닥이면 통과를 주의로 올린다. 약한 정도는 점수와 진단으로만 알린다.

    유입 1점 이하는 볼 이유가 '없음'일 때만 나온다. 유지는 실행마다 1~2점씩 달라져서 0점으로 좁게 잡는다.
    """
    if scores.reward == 0:
        return "첫 문장이 꺼낸 질문에 답이 없습니다."
    if scores.intake <= 1:
        return "첫 문장에 볼 이유가 없습니다."
    if scores.retention == 0:
        return "섹션 대부분이 첫 문장과 이어지지 않습니다."
    return None


def _diagnose(scores: Scores, hook: HookOut, exp: ExperienceOut, secs: list[float]) -> Diagnosis | None:
    """가장 낮은 축 하나만 진단한다. 2점 이하일 때만, 근거가 있을 때만."""
    total = sum(secs)
    for axis in sorted(("reward", "retention", "intake"), key=lambda a: getattr(scores, a)):
        if getattr(scores, axis) > DIAGNOSE_AT:
            return None
        if axis == "reward" and exp.reward.missing:
            return Diagnosis(
                axis="reward",
                sections=[],
                message=f"답 없음: {exp.reward.missing}",
            )
        if axis == "retention":
            off = sorted(
                {b.section for b in exp.flow_breaks if b.kind == "off_topic"}
                | {s.section for s in exp.sections if s.contribution == "none"}
            )
            if off:
                lost = sum(secs[i - 1] for i in off)
                return Diagnosis(
                    axis="retention",
                    sections=off,
                    message=f"{', '.join(map(str, off))}번 섹션이 첫 문장과 이어지지 않습니다 "
                    f"({total:.0f}초 중 {lost:.0f}초).",
                )
            if exp.blockers:
                b = exp.blockers[0]
                return Diagnosis(
                    axis="retention", sections=[b.section], message=f"{b.section}번 섹션 '{b.quote}': {b.why}"
                )
        if axis == "intake":
            if hook.empty_intro:
                msg = "첫 문장에 볼 이유가 없습니다."
            else:
                msg = "첫 문장의 볼 이유가 약합니다."
            return Diagnosis(axis="intake", sections=[1], message=msg)
    return None


# --- 실행 ----------------------------------------------------------------


def judge(inp: JudgeInput) -> JudgeResult:
    started = time.monotonic()
    length = checks.check_length(inp)
    secs = length.section_seconds
    calls: list[CallLog] = []

    def run(name, system, user, out):
        try:
            res, log = call_json(name, system, user, out)
            calls.append(log)
            return res
        except LLMError as e:
            if e.log:
                calls.append(e.log)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        faith_f = pool.submit(
            run,
            "faithfulness",
            _prompt("distortion") + "\n\n" + _prompt("faithfulness"),
            _faith_user(inp, secs),
            FaithOut,
        )
        hook = run("hook", _prompt("hook"), f"첫 문장: {inp.sections[0].text}", HookOut)
        exp = None
        if hook:
            exp = run(
                "experience",
                _prompt("experience"),
                f"# 첫 문장을 듣고 품은 기대\n{hook.expectation}\n\n# 영상 대본\n{_script_block(inp, secs)}",
                ExperienceOut,
            )
        faith = faith_f.result()

    dropped: list[dict] = []
    if faith is None:
        findings, verdict, reason = (
            [],
            Verdict.CAUTION,
            "원문 대조에 실패했습니다.",
        )
    else:
        findings, dropped = _check_findings(faith.findings, inp)
        verdict, reason = _decide(findings)

    scores = diagnosis = fun_detail = None
    if hook and exp:
        scores, exp, fun_dropped = _score(hook, exp, inp)
        dropped += fun_dropped
        diagnosis = _diagnose(scores, hook, exp, secs)
        fun_detail = {"hook": hook.model_dump(), "experience": exp.model_dump()}

    faith_verdict = verdict
    if verdict == Verdict.PASS and scores:
        floor = _floor_reason(scores)
        if floor:
            verdict, reason = Verdict.CAUTION, floor

    return JudgeResult(
        id=inp.id,
        verdict=verdict,
        faith_verdict=faith_verdict,
        reason=reason,
        findings=findings,
        length=length,
        scores=scores,
        diagnosis=diagnosis,
        fun_detail=fun_detail,
        dropped=dropped,
        calls=calls,
        latency_ms=int((time.monotonic() - started) * 1000),
    )


def judge_baseline(inp: JudgeInput) -> JudgeResult:
    """A/B 비교용 기준선. 같은 정의·같은 입력·같은 출력 형식으로 한 번에 판정한다.

    인용 확인과 코드 판정이 없다는 것만 다르다.
    """
    started = time.monotonic()
    length = checks.check_length(inp)
    try:
        out, log = call_json(
            "baseline",
            _prompt("distortion") + "\n\n" + _prompt("baseline"),
            _faith_user(inp, length.section_seconds),
            BaselineOut,
        )
    except LLMError as e:
        return JudgeResult(
            id=inp.id,
            verdict=Verdict.CAUTION,
            reason=str(e),
            findings=[],
            length=length,
            calls=[e.log] if e.log else [],
            latency_ms=int((time.monotonic() - started) * 1000),
        )
    findings = [
        Finding(**f.model_dump(), level=Verdict.HOLD if f.severity == "fatal" else Verdict.CAUTION)
        for f in out.findings
    ]
    return JudgeResult(
        id=inp.id,
        verdict=out.verdict,
        reason="기준선(한 번 호출)",
        findings=findings,
        length=length,
        calls=[log],
        latency_ms=int((time.monotonic() - started) * 1000),
    )
