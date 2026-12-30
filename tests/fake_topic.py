"""테스트에서 topic.py 대신 끼우는 아주 작은 주제. 내 주제가 바뀌어도 팀 구조의 테스트는 그대로 쓴다."""
from pydantic import BaseModel

from config import CFG, search_tool

NAME, INPUT_LABEL, PARAMS = "시험용", "입력", {}
JUDGE_PROMPT, SYNTH_PROMPT, SINGLE_PROMPT = "", "머리말을 쓴다", "혼자 한다"
MOCK_ARGS = {"tavily_search": {"query": "시험"}}


class Task(BaseModel):
    title: str
    brief: str


class Plan(BaseModel):
    tasks: list[Task]


class Result(BaseModel):
    title: str
    value: int
    url: str


def plan_prompt():
    return "나눈다"


def worker_prompt(task):
    return "일한다"


def worker_input(state):
    return f"[맡은 일] {state['task']['title']}"


def tools(inp):
    return [search_tool()]


def check(inp, results):
    return {i: ["값이 100을 넘는다"] for i, r in results.items() if r["value"] > 100}


def render(inp, results):
    return "\n".join(f"- {r['title']}: {r['value']}" for r in results)


def metrics(inp, results):
    return {"값의 합": sum(r["value"] for r in results)}


METRIC_WHY = {"값의 합": "시험"}


def mock_plan():
    return [{"title": f"과제{i}", "brief": "지시"} for i in range(CFG.MAX_TASKS + 2)]


def mock_result(text):
    first = "과제0" in text and "[다시 맡은 이유]" not in text
    return {"title": "과제", "value": 500 if first else 10, "url": "https://site1.example/page"}
