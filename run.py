"""에이전트 팀을 터미널에서 실행한다.
  python run.py --mock                      API 없이 연습 (무료)
  python run.py --mock --set MAX_TASKS=2    설정 하나를 이번 실행에만 바꿔 실험
  python run.py --input A                   실제 API 예상 사용량만 보여 주고 멈춤
  python run.py --input A --yes             실제 API 호출 (비용 발생)"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import config
from config import CFG, ROOT

SAMPLE = {"id": "sample", "title": "연습용 입력", "text": "연습용 입력이다.", "params": {}}


def save(inp: dict, out: dict, seconds: float, mock: bool, kind: str = "team") -> Path:
    """실행 기록 전체를 JSON 으로, 결과물을 마크다운으로 남긴다. 연습 결과는 output/mock 에 따로 둔다."""
    folder = ROOT / "output" / ("mock" if mock else "runs")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{inp['id']}-{kind}.json"
    path.write_text(json.dumps({"kind": kind, "mock": mock, "seconds": round(seconds, 1), "config": vars(CFG), **out},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    path.with_suffix(".md").write_text(out["report"], encoding="utf-8")
    return path


def pick(input_id: str | None, mock: bool) -> dict:
    filled = [x for x in config.load_inputs() if x["text"]]
    if input_id is None:
        if filled:
            return filled[0]
        if mock:
            return SAMPLE
        sys.exit("data/inputs.json 에 입력이 없습니다.")
    found = next((x for x in filled if x["id"] == input_id), None)
    return found or sys.exit(f"없는 입력: {input_id}. 가능한 이름: {', '.join(x['id'] for x in filled)}")


def apply_settings(items: list) -> None:
    for item in items:
        key, _, value = item.partition("=")
        if key not in config.DEFAULTS:
            sys.exit(f"없는 설정: {key}. 가능한 이름: {', '.join(config.DEFAULTS)}")
        setattr(CFG, key, type(config.DEFAULTS[key])(value))


def confirm(need: dict, yes: bool) -> None:
    """실제 API 를 부르기 전에 최악의 사용량을 보여 주고, --yes 가 없으면 멈춘다."""
    print(f"예상 최대 사용량: Tavily 검색 {need['search']}번, LLM 호출 약 {need['llm']}번")
    missing = config.missing_keys(need)
    if missing:
        sys.exit(f"키가 없습니다: {', '.join(missing)}. .env 에 넣거나 --mock 으로 연습하세요.")
    if not yes:
        sys.exit("실제로 실행하려면 --yes 를 붙이세요.")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")   # Windows 에서도 한글이 깨지지 않게
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", help="data/inputs.json 의 id")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--yes", action="store_true", help="실제 API 호출을 승인한다")
    ap.add_argument("--set", action="append", default=[], metavar="이름=값")
    a = ap.parse_args()
    apply_settings(a.set)
    inp = pick(a.input, a.mock)
    if a.mock:
        config.use_mock()
        print("[연습 모드] 결과 내용은 모두 지어낸 예시입니다.\n")
    else:
        confirm(config.estimate(inp), a.yes)

    from graph import run
    t0 = time.time()
    out = run(inp)
    print("\n".join(out["log"]))
    path = save(inp, out, time.time() - t0, a.mock)
    print(f"\n결과물: {path.with_suffix('.md').relative_to(ROOT)}\n실행 기록: {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
