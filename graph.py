"""기획, 워커, 점검, 종합 노드를 연결한 에이전트 팀. 주제에 따라 달라지는 것은 모두 topic.py 에 있다."""
from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallLimitMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from config import CFG, answer_format, lead, topic, worker_model
from state import Meter, TeamState, find_urls, latest


# ── 1. 기획 ──────────────────────────────────────────────
def plan(state: TeamState) -> dict:
    """코디네이터가 입력을 과제로 나눈다. 도구는 쓰지 않는다."""
    T, inp = topic(), state["input"]
    with Meter() as m:
        p = lead().with_structured_output(T.Plan).invoke(
            [{"role": "system", "content": T.plan_prompt()},
             {"role": "user", "content": f"{inp['text']}\n\n상한: {inp.get('params', {})}"}], config=m.config)
    tasks = [t.model_dump() for t in p.tasks][:CFG.MAX_TASKS]   # 모델이 많이 만들어도 코드가 자른다
    return {"tasks": tasks, "todo": list(range(len(tasks))), "attempt": 1, "usage": [m.row("기획")],
            "log": [f"1. 기획: 과제 {len(tasks)}개"] + [f"     {i}. {t['title']}" for i, t in enumerate(tasks)]}


def assign(state: TeamState):
    """기획과 점검 뒤의 갈림길. 할 일이 있으면 워커를 동시에 띄우고, 없으면 종합으로 간다."""
    if not state["todo"]:
        return "synthesize"
    titles, done = [t["title"] for t in state["tasks"]], latest(state["records"])
    return [Send("worker", {
        "input": state["input"], "idx": i, "task": state["tasks"][i],
        "others": [t for j, t in enumerate(titles) if j != i], "attempt": state["attempt"],
        "feedback": state["problems"].get(i, []), "previous": done[i]["result"] if i in done else {},
    }) for i in state["todo"]]


# ── 2. 워커 ──────────────────────────────────────────────
def tool_limits(tools: list, budget) -> list:
    """정한 횟수를 넘는 도구 호출은 코드가 막는다. budget 은 숫자 또는 {도구 이름: 횟수}"""
    return [ToolCallLimitMiddleware(tool_name=t.name, run_limit=budget if isinstance(budget, int) else budget[t.name])
            for t in tools]


def trace(messages: list, tools: list) -> dict:
    """대화 기록에서 실제로 실행된 도구 호출과 돌려받은 주소를 꺼낸다. 막힌 호출은 세지 않는다."""
    names, asked = {t.name for t in tools}, {}
    out = {"calls": {n: 0 for n in names}, "tool_log": [], "seen": set()}
    for m in messages:
        if isinstance(m, AIMessage):
            asked.update({c["id"]: c["args"] for c in m.tool_calls})
        if isinstance(m, ToolMessage) and m.name in names and m.status != "error":
            out["calls"][m.name] += 1
            out["tool_log"].append({"tool": m.name, "args": asked.get(m.tool_call_id, {})})
            out["seen"] |= find_urls(str(m.content))
    return {**out, "seen": sorted(out["seen"])}


def run_worker(state: dict, message: str, m: Meter) -> dict:
    """워커 한 명을 실행한다. 언제 도구를 쓰고 언제 끝낼지는 모델이 정하고, 횟수는 코드가 막는다."""
    T = topic()
    tools = T.tools(state["input"])
    agent = create_agent(worker_model(), tools=tools, system_prompt=T.worker_prompt(state["task"]),
                         response_format=answer_format(T.Result), middleware=tool_limits(tools, CFG.TOOL_BUDGET))
    out = agent.invoke({"messages": [{"role": "user", "content": message}]}, config=m.config)
    return {"result": out["structured_response"].model_dump(), **trace(out["messages"], tools)}


def worker(state: dict) -> dict:
    T, i = topic(), state["idx"]
    message = T.worker_input(state)
    if state["feedback"]:
        message += (f"\n\n[다시 맡은 이유]\n- " + "\n- ".join(state["feedback"]) +
                    f"\n\n[앞서 낸 결과]\n{state['previous'] or '없음'}\n문제가 된 부분만 고친다.")
    # 워커 한 명이 실패해도 멈추지 않는다. 오류는 이 워커의 기록에만 남고 다른 워커의 결과는 그대로 산다
    out, error = {"result": None, "calls": {}, "tool_log": [], "seen": []}, ""
    with Meter() as m:
        try:
            out = run_worker(state, message, m)
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
    # 받은 지시, 토큰, 시간을 함께 남겨야 이상한 결과가 어느 워커의 어떤 지시에서 나왔는지 되짚을 수 있다
    record = {"idx": i, "title": state["task"]["title"], "attempt": state["attempt"], "feedback": state["feedback"],
              **out, "error": error,
              "message": message, "tokens": m.tokens, "started": m.started, "ended": m.ended}
    note = f"실패 ({error[:60]})" if error else f"도구 {sum(out['calls'].values())}번"
    return {"records": [record], "log": [f"   2. 워커 <{record['title'][:20]}> {state['attempt']}번째: {note}"]}


# ── 3, 4. 점검과 종합 (빈 노드) - 4단계에서 이 두 함수를 지우고 from review import review, synthesize 를 넣는다 ──
def review(state: TeamState) -> dict:
    return {"todo": [], "problems": {}, "log": [f"3. 점검: 기록 {len(state['records'])}개 (빈 노드)"]}


def synthesize(state: TeamState) -> dict:
    results = [r["result"] for _, r in sorted(latest(state["records"]).items())]
    return {"report": topic().render(state["input"], results), "log": ["4. 종합: 이어 붙이기만 함 (빈 노드)"]}


# ── 연결 ────────────────────────────────────────────────
def build_graph():
    g = StateGraph(TeamState)
    g.add_node("plan", plan)
    g.add_node("worker", worker)
    g.add_node("review", review)
    g.add_node("synthesize", synthesize)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", assign, ["worker", "synthesize"])
    g.add_edge("worker", "review")   # 동시에 띄운 워커가 모두 끝나야 점검으로 모인다
    g.add_conditional_edges("review", assign, ["worker", "synthesize"])
    g.add_edge("synthesize", END)
    return g.compile()


def initial(inp: dict) -> dict:
    return {"input": inp, "tasks": [], "todo": [], "attempt": 0, "problems": {}, "records": [], "usage": [],
            "report": "", "warnings": [], "log": []}


def run(inp: dict) -> dict:
    return build_graph().invoke(initial(inp))
