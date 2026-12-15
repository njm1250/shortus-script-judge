"""LLM 없이 코드로 하는 검사: 길이 환산, 인용 확인."""

from __future__ import annotations

import re

from .schema import JudgeInput, Length

# 쇼더스 대본 화면의 섹션별 예상 시간은 '공백 포함 글자 수 ÷ 7'(배속 1.1 기준)과 같다.
# 수집 대본 5개 23섹션에서 화면 값과 일치했고, 완성 영상 1개가 계산 43.9초 / 실제 44초였다.
CHARS_PER_SEC = 7.0
DEFAULT_SPEED = 1.1
TARGET_SEC = (30.0, 45.0)


def estimate_seconds(text: str, speed: float = DEFAULT_SPEED) -> float:
    return len(text) / CHARS_PER_SEC * (DEFAULT_SPEED / speed)


def check_length(inp: JudgeInput) -> Length:
    """판정에는 쓰지 않고 표시만 한다."""
    secs = [round(estimate_seconds(s.text, inp.speed), 1) for s in inp.sections]
    total = round(sum(secs), 1)
    lo, hi = TARGET_SEC
    note = None
    if total < lo:
        note = f"예상 {total}초로 {lo:.0f}초보다 짧습니다."
    elif total > hi:
        note = f"예상 {total}초로 {hi:.0f}초를 넘습니다."
    return Length(seconds=total, section_seconds=secs, in_range=note is None, note=note)


# --- 인용 확인 ------------------------------------------------------------

_DECIMAL = re.compile(r"(?<=\d)\.(?=\d)")
_STRIP = re.compile(r"[\s\"'“”‘’「」『』.,·…\-–—~!?()\[\]]+")


def _norm(s: str) -> str:
    # 소수점은 남긴다. 지우면 54.9%와 549%가 같아진다.
    return _STRIP.sub("", _DECIMAL.sub("․", s))


def quote_found(quote: str, text: str, min_len: int = 6) -> bool:
    q = _norm(quote or "")
    return len(q) >= min_len and q in _norm(text)
