"""같은 조건의 단일 에이전트. 도구, 결과 형식, 점검 함수, 도구 호출 예산을 팀과 똑같이 준다."""
from langchain.agents import create_agent
from pydantic import Field, create_model

from config import answer_format, single_model, topic
from graph import request, tool_limits, trace
from state import Meter


def run_single(inp: dict, budget: dict) -> dict:
    """budget 은 {도구 이름: 최대 횟수}. 돌려주는 모양은 팀의 기록과 비슷하게 맞춘다."""
    T = topic()
    Final = create_model("Final", summary=(str, Field(description="결과 전체에 붙일 머리말")),
                         results=(list[T.Result], Field(description="과제마다 하나씩")))
    tools = [t for t in T.tools(inp) if budget.get(t.name)]   # 팀이 한 번도 안 쓴 도구는 주지 않는다
    agent = create_agent(single_model(), tools=tools, system_prompt=T.SINGLE_PROMPT + "".join(
        f"\n- {t.name} 도구는 최대 {budget[t.name]}번 쓸 수 있다." for t in tools),
        response_format=answer_format(Final), middleware=tool_limits(tools, budget))
    message = request(inp)
    results, out, error, report = [], {"calls": {}, "tool_log": [], "seen": []}, "", ""
    with Meter() as m:
        try:
            raw = agent.invoke({"messages": [{"role": "user", "content": message}]}, config=m.config)
            final = raw["structured_response"].model_dump()
            results, out = final["results"], trace(raw["messages"], tools)
            report = f"# {inp.get('title') or T.NAME}\n\n{final['summary']}\n\n{T.render(inp, results)}"
        except Exception as e:
            error = f"{type(e).__name__}: {e}"[:500]
            report = f"단일 에이전트가 실패했다. {error}"
    return {"input": inp, "results": results, "report": report, "error": error, "tokens": m.tokens,
            "started": m.started, "ended": m.ended, "budget": budget, **out}
