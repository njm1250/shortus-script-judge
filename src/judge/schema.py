from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Source(BaseModel):
    title: str = ""
    body: str

    @property
    def text(self) -> str:
        return f"{self.title}\n\n{self.body}".strip()


class Section(BaseModel):
    role: str = ""
    text: str


class JudgeInput(BaseModel):
    id: str | None = None
    source: Source
    sections: list[Section] = Field(min_length=1)
    speed: float = Field(default=1.1, gt=0)

    @classmethod
    def from_dict(cls, d: dict) -> JudgeInput:
        """수집한 raw 형식({source, script: {sections}})과 단순 형식({source, sections}) 둘 다 받는다."""
        sections = d["script"]["sections"] if "script" in d else d["sections"]
        speed = str(d.get("settings", {}).get("speed") or d.get("speed") or "1.1").rstrip("x")
        return cls(
            id=d.get("id"),
            source=Source(title=d["source"].get("title", ""), body=d["source"]["body"]),
            sections=[Section(role=s.get("role", ""), text=s["text"]) for s in sections],
            speed=float(speed),
        )


class Verdict(StrEnum):
    PASS = "pass"
    CAUTION = "caution"
    HOLD = "hold"


Kind = Literal["number", "subject", "conclusion"]


class Finding(BaseModel):
    section: int
    kind: Kind
    severity: Literal["fatal", "unclear"]
    script_quote: str
    source_quote: str
    explanation: str
    source_quote_found: bool = False
    level: Verdict = Verdict.CAUTION


class Length(BaseModel):
    seconds: float
    section_seconds: list[float]
    in_range: bool
    note: str | None = None


class Scores(BaseModel):
    intake: int
    retention: int
    reward: int


class Diagnosis(BaseModel):
    axis: Literal["intake", "retention", "reward"]
    sections: list[int]
    message: str


class CallLog(BaseModel):
    name: str
    model: str
    ok: bool
    attempts: int
    latency_ms: int
    input_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    cost_usd: float = 0.0
    error: str | None = None


class JudgeResult(BaseModel):
    id: str | None = None
    verdict: Verdict
    faith_verdict: Verdict | None = None
    reason: str
    findings: list[Finding]
    length: Length
    scores: Scores | None = None
    diagnosis: Diagnosis | None = None
    fun_detail: dict | None = None
    dropped: list[dict] = Field(default_factory=list)
    calls: list[CallLog] = Field(default_factory=list)
    latency_ms: int = 0
