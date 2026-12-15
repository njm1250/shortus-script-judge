"""웹 화면: 서버에 있는 샘플을 고르거나 JSON을 올리면 판정 결과를 보여 준다.

uvicorn judge.web:app
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import date
from importlib.resources import files

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ValidationError

from .data import list_samples, load_raw
from .judge import judge
from .schema import JudgeInput, JudgeResult

app = FastAPI(title="ShortUs 대본 품질 판정기")

# 공개 링크로 1주일 띄워 두므로 같은 입력은 다시 부르지 않고, 하루 호출 수에 상한을 둔다.
_cache: dict[str, JudgeResult] = {}
_count = {"day": date.today(), "n": 0}
_lock = threading.Lock()


class JudgeRequest(BaseModel):
    sample_id: str | None = None
    input: dict | None = None


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return files("judge").joinpath("static/index.html").read_text(encoding="utf-8")


@app.get("/api/samples")
def samples() -> list[dict]:
    return list_samples()


@app.get("/api/samples/{sample_id}")
def sample(sample_id: str) -> dict:
    try:
        return JudgeInput.from_dict(load_raw(sample_id)).model_dump()
    except FileNotFoundError:
        raise HTTPException(404, "샘플이 없습니다.")


@app.post("/api/judge")
def run_judge(req: JudgeRequest) -> JudgeResult:
    try:
        raw = load_raw(req.sample_id) if req.sample_id else req.input
        if raw is None:
            raise HTTPException(400, "sample_id나 input이 필요합니다.")
        inp = JudgeInput.from_dict(raw)
    except FileNotFoundError:
        raise HTTPException(404, "샘플이 없습니다.")
    except (KeyError, TypeError, ValueError, ValidationError) as e:
        raise HTTPException(400, f"입력 형식이 맞지 않습니다: {e}")

    key = hashlib.sha256(
        json.dumps(inp.model_dump(), ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    if key in _cache:
        return _cache[key]
    with _lock:
        if _count["day"] != date.today():
            _count.update(day=date.today(), n=0)
        if _count["n"] >= int(os.environ.get("DAILY_LIMIT", "300")):
            raise HTTPException(429, "오늘 판정 횟수를 다 썼습니다. 내일 다시 시도해 주세요.")
        _count["n"] += 1
    result = judge(inp)
    if all(c.ok for c in result.calls):
        _cache[key] = result
    return result
