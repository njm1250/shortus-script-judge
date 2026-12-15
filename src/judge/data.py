from __future__ import annotations

import json
import os
from pathlib import Path

from .schema import JudgeInput


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "data"))


def _split() -> dict[str, str]:
    path = Path(os.environ.get("SPLIT_FILE", "eval/split.json"))
    if not path.exists():
        return {}
    s = json.loads(path.read_text(encoding="utf-8"))
    return {**{i: "dev" for i in s["dev_scripts"]}, **{i: "eval" for i in s["eval_scripts"]}}


def list_samples() -> list[dict]:
    split = _split()
    out = []
    for p in sorted((data_dir() / "raw").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        out.append(
            {
                "id": d["id"],
                "title": d["source"].get("title", ""),
                "type": d["source"].get("type", ""),
                "split": split.get(d["id"], ""),
            }
        )
    return out


def load_raw(sample_id: str) -> dict:
    path = data_dir() / "raw" / f"{Path(sample_id).name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_sample(sample_id: str) -> JudgeInput:
    return JudgeInput.from_dict(load_raw(sample_id))
