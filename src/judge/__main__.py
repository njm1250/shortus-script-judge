"""python -m judge <대본.json 또는 샘플 id> [--baseline]"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .data import load_sample
from .judge import judge, judge_baseline
from .schema import JudgeInput


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m judge")
    ap.add_argument("target", help="JSON 파일 경로 또는 data/raw의 샘플 id(예: m02a)")
    ap.add_argument("--baseline", action="store_true", help="한 번 호출하는 기준선으로 판정")
    args = ap.parse_args()

    path = Path(args.target)
    inp = (
        JudgeInput.from_dict(json.loads(path.read_text(encoding="utf-8")))
        if path.exists()
        else load_sample(args.target)
    )
    result = (judge_baseline if args.baseline else judge)(inp)
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
