from judge.checks import check_length, estimate_seconds, quote_found
from judge.judge import ExperienceOut, FaithOut, HookOut, RawFinding, _check_findings, _decide, _score
from judge.llm import to_gemini_schema
from judge.schema import JudgeInput, Verdict


def _inp(*texts, title="", body="원문"):
    return JudgeInput(source={"title": title, "body": body}, sections=[{"text": t} for t in texts])


# 길이


def test_estimate_matches_shortus_screen():
    hook = "토트넘이 80%의 점유율과 21개의 슈팅을 기록하고도 골문을 열지 못해 무득점 패배를 당했습니다."
    assert len(hook) == 54
    assert round(estimate_seconds(hook), 1) == 7.7  # 001 훅, 쇼더스 화면 7.7초


def test_speed_scales_length():
    text = "가" * 245
    assert round(estimate_seconds(text, 1.1), 1) == 35.0
    assert estimate_seconds(text, 1.3) < estimate_seconds(text, 1.1) < estimate_seconds(text, 1.0)


def test_length_is_display_only():
    assert check_length(_inp("가" * 245)).in_range
    assert not check_length(_inp("가" * 150)).in_range
    assert not check_length(_inp("가" * 400)).in_range


def test_raw_format_with_korean_roles():
    raw = {
        "id": "x",
        "source": {"title": "제목", "body": "본문"},
        "settings": {"speed": "1.1x"},
        "script": {"sections": [{"role": "훅", "text": "첫 문장"}, {"role": "포인트", "text": "둘째"}]},
    }
    inp = JudgeInput.from_dict(raw)
    assert inp.speed == 1.1 and len(inp.sections) == 2
    assert inp.source.text.startswith("제목")


# 인용 확인


def test_quote_ignores_spacing_and_punct():
    src = 'BBC는 "토트넘이 집중적으로 보강해야 했던 곳은 공격진이 아니었을까"라고 의문을 제기했다.'
    assert quote_found("토트넘이 집중적으로 보강해야 했던 곳은 공격진이 아니었을까", src)
    assert not quote_found("토트넘은 수비진을 보강해야 했다", src)
    assert not quote_found("BBC", src)


def test_quote_keeps_decimal_point():
    assert not quote_found("점유율 549%를 기록", "점유율 54.9%를 기록했다")
    assert quote_found("점유율 54.9%를 기록", "점유율 54.9%를 기록했다")


# 판정


def _finding(severity, script_quote="매달 300만 원씩", source_quote="300만원 다달이 갚아 가겠다"):
    return RawFinding(
        section=1,
        kind="number",
        severity=severity,
        script_quote=script_quote,
        source_quote=source_quote,
        explanation="",
    )


def test_verdict_from_findings():
    inp = _inp("매달 300만 원씩 갚겠다고 했죠.", body="300만원 다달이 갚아 가겠다고 하네요.")
    assert _decide(_check_findings([], inp)[0])[0] == Verdict.PASS
    assert _decide(_check_findings([_finding("fatal")], inp)[0])[0] == Verdict.HOLD
    assert _decide(_check_findings([_finding("unclear")], inp)[0])[0] == Verdict.REVIEW


def test_fatal_without_source_evidence_is_review():
    inp = _inp("매달 300만 원씩 갚겠다고 했죠.", body="300만원 다달이 갚아 가겠다고 하네요.")
    kept, _ = _check_findings([_finding("fatal", source_quote="원문에 없는 문장을 지어냄")], inp)
    assert _decide(kept)[0] == Verdict.REVIEW


def test_finding_not_in_script_is_dropped():
    inp = _inp("매달 300만 원씩 갚겠다고 했죠.", body="300만원 다달이 갚아 가겠다고 하네요.")
    kept, dropped = _check_findings([_finding("fatal", script_quote="대본에 없는 말")], inp)
    assert kept == [] and len(dropped) == 1


def test_gemini_schema_has_no_refs():
    s = str(to_gemini_schema(FaithOut))
    assert "$ref" not in s and "$defs" not in s


# 재미 점수


def _intake(reason, specificity, empty_intro=False):
    hook = HookOut(expectation="", reason=reason, specificity=specificity, empty_intro=empty_intro, note="")
    exp = ExperienceOut(
        sections=[],
        flow_breaks=[],
        blockers=[],
        reward={"fulfilled": "full", "concreteness": "specific", "got": "", "missing": ""},
    )
    return _score(hook, exp, _inp("첫 문장", "둘째 문장"))[0].intake


def test_specificity_counts_only_up_to_reason():
    assert _intake("clear", "specific") == 5
    assert _intake("clear", "vague") == 4
    assert _intake("weak", "specific") == _intake("weak", "vague") == 3
    assert _intake("none", "specific") == 1
    assert _intake("none", "specific", empty_intro=True) == 0
