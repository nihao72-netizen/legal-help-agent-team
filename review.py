"""3. 점검과 4. 종합. 계산할 수 있는 기준은 코드가, 나머지 판단만 코디네이터가 맡는다."""
import json
import re

from pydantic import BaseModel, Field

from config import CFG, lead, topic
from state import Meter, find_urls, latest


class Issue(BaseModel):
    idx: int = Field(description="문제가 있는 과제 번호")
    reason: str = Field(description="무엇을 어떻게 고쳐야 하는지 한 문장")


class Judge(BaseModel):
    issues: list[Issue] = Field(description="고쳐야 할 과제. 없으면 빈 목록")


def dump(x) -> str:
    return json.dumps(x, ensure_ascii=False)


def unseen_urls(inp: dict, record: dict) -> set:
    """도구에서 받은 적도, 입력에 있지도 않은 주소. 모델이 지어냈을 수 있다."""
    return find_urls(dump(record["result"])) - set(record["seen"]) - find_urls(dump(inp))


def find_problems(inp: dict, tasks: list, records: list) -> dict:
    """코드로 찾는 문제. {과제 번호: [이유, ...]}"""
    good = latest(records)
    problems = {i: ["결과를 내지 못했다. 처음부터 다시 한다"] for i in range(len(tasks)) if i not in good}
    for i, r in good.items():
        bad = unseen_urls(inp, r)
        if bad:
            problems.setdefault(i, []).append(f"도구에서 받은 적 없는 주소가 있다: {', '.join(sorted(bad))}")
    for i, why in topic().check(inp, {i: r["result"] for i, r in good.items()}).items():
        problems.setdefault(i, []).extend(why)
    return problems


def judge(state: dict) -> tuple:
    """코드로 계산할 수 없는 기준을 코디네이터가 읽고 판단한다. JUDGE_PROMPT 가 비어 있으면 부르지 않는다."""
    T = topic()
    if not T.JUDGE_PROMPT:
        return {}, []
    good = {i: r["result"] for i, r in latest(state["records"]).items()}
    with Meter() as m:
        out = lead().with_structured_output(Judge).invoke(
            [{"role": "system", "content": T.JUDGE_PROMPT},
             {"role": "user", "content": f"{state['input']['text']}\n\n[과제 번호별 결과]\n{dump(good)}"}], config=m.config)
    return {x.idx: [x.reason] for x in out.issues if x.idx in good}, [m.row("점검")]


def review(state: dict) -> dict:
    problems = find_problems(state["input"], state["tasks"], state["records"])
    # 처음 맡긴 것은 다시 맡긴 횟수에 넣지 않는다. 상한만큼 다시 맡겼으면 문제가 남아 있어도 멈춘다
    stop = state["attempt"] - 1 >= CFG.MAX_RETRIES
    usage = []
    if not stop:   # 더 맡길 수 없으면 LLM 판단도 부르지 않는다
        opinions, usage = judge(state)
        for i, why in opinions.items():
            problems.setdefault(i, []).extend(why)
    todo = [] if stop else sorted(problems)
    if todo:
        lines = [f"3. 점검: 과제 {len(todo)}개를 다시 맡김"]
    else:
        lines = ["3. 점검: " + (f"상한에 닿아 문제 {len(problems)}건을 남기고 종합으로" if problems else "문제 없음, 종합으로")]
    lines += [f"     {i}. {w}" for i, why in sorted(problems.items()) for w in why]
    return {"problems": problems, "todo": todo, "attempt": state["attempt"] + bool(todo), "usage": usage, "log": lines}


def changed_facts(text: str, source: str) -> list:
    """글에는 있는데 근거 자료에는 없는 주소와 두 자리 이상의 수. 종합하면서 바뀌었거나 지어냈을 수 있다."""
    def numbers(s):
        return set(re.findall(r"\d{2,}(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{3})", "", re.sub(r"https?://\S+", " ", s))))
    return sorted((find_urls(text) - find_urls(source)) | (numbers(text) - numbers(source)))


def synthesize(state: dict) -> dict:
    T, inp, usage, intro, warnings = topic(), state["input"], [], "", []
    good = latest(state["records"])
    results = [r["result"] for _, r in sorted(good.items())]
    body = T.render(inp, results) if results else "워커가 모두 실패해 결과물을 만들지 못했다."
    left = [f"- {state['tasks'][i]['title']}: {w}" for i, why in sorted(state["problems"].items()) for w in why]
    if T.SYNTH_PROMPT and results:
        source = f"{inp['text']}\n{dump(inp.get('params', {}))}\n\n{body}\n\n[해결하지 못한 문제]\n" + ("\n".join(left) or "없음")
        with Meter() as m:
            intro = str(lead().invoke([{"role": "system", "content": T.SYNTH_PROMPT},
                                       {"role": "user", "content": source}], config=m.config).text)
        usage, warnings = [m.row("종합")], changed_facts(intro, source + dump(results))
    parts = [f"# {inp.get('title') or T.NAME}", intro, body]
    if left:
        parts.append("## 해결하지 못한 문제\n\n" + "\n".join(left))
    if warnings:
        parts.append("## 확인이 필요한 값\n\n머리말에 있지만 워커의 결과에는 없는 값이다: " + ", ".join(warnings))
    return {"report": "\n\n".join(p for p in parts if p), "warnings": warnings, "usage": usage,
            "log": [f"4. 종합: 결과 {len(results)}개, 확인이 필요한 값 {len(warnings)}개"]}
