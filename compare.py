"""팀과 단일 에이전트를 같은 입력으로 여러 번 돌려 지표를 비교한다.
  python compare.py --mock              API 없이 흐름만 확인 (무료)
  python compare.py --runs 2            예상 최대 사용량만 보여 주고 멈춤
  python compare.py --runs 2 --yes      실제 API 호출 (비용 발생)
  python compare.py --input A --yes     입력 하나만. 결과는 output/compare.json 에 이어서 쌓인다"""
import argparse
import json
import sys
import time
from collections import Counter

import config
from config import ROOT, topic
from run import confirm, pick, save
from state import latest


def measure(inp: dict, results: list, seen: list, calls: dict, tokens: int, seconds: float) -> dict:
    """LLM 을 부르지 않고 기록만 센다. 내용이 좋은지는 사람이 읽어야 안다."""
    from review import unseen_urls
    T = topic()
    problems = T.check(inp, dict(enumerate(results)))
    return {"토큰 합계": tokens, "걸린 시간(초)": round(seconds, 1), "도구 호출": sum(calls.values()),
            "점검에 걸린 과제": len(problems), "받은 적 없는 주소": len(unseen_urls(inp, {"result": results, "seen": seen})),
            **T.metrics(inp, results)}


def team_calls(records: list) -> dict:
    """팀 전체가 도구를 실제로 쓴 횟수. 다시 맡긴 것도 더한다."""
    total = Counter()
    for r in records:
        total.update(r["calls"])
    return dict(total)


def compare_once(inp: dict, mock: bool) -> dict:
    from baseline import run_single
    from graph import run
    t0 = time.time()
    team = run(inp)
    seconds, calls = time.time() - t0, team_calls(team["records"])
    good = [r["result"] for _, r in sorted(latest(team["records"]).items())]
    seen = sorted({u for r in team["records"] for u in r["seen"]})
    tokens = sum(x["tokens"] for x in team["records"] + team["usage"])
    row = {"input": inp["id"], "models": {k: v for k, v in vars(config.CFG).items() if k.endswith("MODEL")},
           "team": measure(inp, good, seen, calls, tokens, seconds),
           "team_file": save(inp, team, seconds, mock).with_suffix(".md").relative_to(ROOT).as_posix(),
           "team_failed": len(team["tasks"]) - len(good)}
    # 허용받은 횟수가 아니라 팀이 실제로 쓴 횟수를 준다. 팀이 안 쓴 몫까지 주면 단일 쪽이 유리해진다
    budget = dict(calls)
    one = run_single(inp, budget)
    row["single"] = measure(inp, one["results"], one["seen"], one["calls"], one["tokens"], one["ended"] - one["started"])
    row["single_file"] = save(inp, one, one["ended"] - one["started"], mock, "single").with_suffix(".md").relative_to(ROOT).as_posix()
    row["single_error"] = one["error"]
    return row


def averages(rows: list) -> list:
    """입력마다, 지표마다 팀과 단일의 평균을 낸다. [(입력, 지표, 팀 평균, 단일 평균), ...]"""
    out = []
    for input_id in dict.fromkeys(r["input"] for r in rows):
        same = [r for r in rows if r["input"] == input_id]
        for name in same[0]["team"]:   # 같은 입력도 돌릴 때마다 결과가 달라서 평균을 본다
            team, single = (round(sum(r[side][name] for r in same) / len(same), 1) for side in ("team", "single"))
            out.append((input_id, name, team, single))
    return out


def show(v: float) -> str:
    return f"{v:,.0f}" if v == int(v) else f"{v:,.1f}"


def table(rows: list) -> str:
    count = Counter(r["input"] for r in rows)
    lines = ["| 입력 | 지표 | 팀 (평균) | 단일 (평균) |", "| --- | --- | ---: | ---: |"]
    return "\n".join(lines + [f"| {i} ({count[i]}번) | {name} | {show(a)} | {show(b)} |" for i, name, a, b in averages(rows)])


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", action="append", help="여러 번 쓸 수 있다. 없으면 모든 입력")
    ap.add_argument("--runs", type=int, default=1, help="입력마다 몇 번 돌릴지")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args()
    ids = a.input or [x["id"] for x in config.load_inputs() if x["text"]] or [None]
    inputs = [pick(i, a.mock) for i in ids]
    if a.mock:
        config.use_mock()
        print("[연습 모드] 숫자는 비교표가 동작하는지 보는 용도입니다. 어느 구조가 나은지 알려 주지 않습니다.\n")
    else:
        needs = [config.estimate(inp, a.runs) for inp in inputs]
        confirm({k: sum(n[k] for n in needs) for k in ("search", "llm")}, a.yes)

    path = ROOT / "output" / ("mock/compare.json" if a.mock else "compare.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() and not a.mock else []
    for inp in inputs:
        for n in range(a.runs):
            print(f"{inp['id']} {n + 1}/{a.runs} 실행 중")
            rows.append(compare_once(inp, a.mock))
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")   # 중간에 멈춰도 남는다
            for key, name in (("team_failed", "팀에서 실패한 워커"), ("single_error", "단일 에이전트 오류")):
                if rows[-1][key]:
                    print(f"  주의: {name} {rows[-1][key]}")
    print("\n" + table(rows) + f"\n\n저장: {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
