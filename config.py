"""설정과 모델. 설정값은 docs/team_state.json 의 config 에서 읽는다.
그래서 대시보드에 보이는 값과 코드가 실제로 쓰는 값이 항상 같다."""
import importlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
DEFAULTS = {
    "LEAD_MODEL": "gpt-5.6-terra",    # 코디네이터
    "WORKER_MODEL": "gpt-5.6-terra",  # 워커. 공정한 비교를 위해 모두 같은 모델을 쓴다
    "SINGLE_MODEL": "gpt-5.6-terra",  # 비교할 단일 에이전트
    "MAX_TASKS": 4,        # 과제 최대 개수 = 동시에 일하는 워커 수
    "TOOL_BUDGET": 4,      # 워커 한 명이 도구 하나를 부를 수 있는 최대 횟수
    "REST_BUDGET": 8,      # 나머지 담당이 도구 하나를 부를 수 있는 최대 횟수
    "MAX_RETRIES": 1,      # 점검 뒤 다시 맡기는 최대 횟수
    "SEARCH_RESULTS": 5,   # 검색 한 번에 받는 결과 수
}


def _load() -> dict:
    path = ROOT / "docs" / "team_state.json"
    saved = json.loads(path.read_text(encoding="utf-8")).get("config", {}) if path.exists() else {}
    return {**DEFAULTS, **saved}


CFG = SimpleNamespace(**_load())
_flags = {"mock": False, "topic": "topic"}


def load_env() -> None:
    """.env 의 KEY=VALUE 를 환경 변수로 올린다. 이미 있는 값은 바꾸지 않는다."""
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and value.strip() and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def use_mock(on: bool = True) -> None:
    """True 면 API 를 부르지 않는 가짜 모델과 가짜 검색을 쓴다. 비용이 들지 않는다."""
    _flags["mock"] = on


def use_topic(name: str = "topic") -> None:
    """테스트에서 주제 파일을 바꿔 끼울 때 쓴다."""
    _flags["topic"] = name


def topic():
    """주제마다 달라지는 것(프롬프트, 형식, 도구, 점검 기준)을 모은 모듈"""
    return importlib.import_module(_flags["topic"])


def load_inputs() -> list:
    return json.loads((ROOT / "data" / "inputs.json").read_text(encoding="utf-8"))


def _chat(model: str):
    if _flags["mock"]:
        from mock import MockChat
        return MockChat()
    load_env()
    if not model.startswith("claude"):
        from langchain_openai import ChatOpenAI
        # gpt-5.6 모델은 Responses API 로 불러야 추론과 도구 호출을 함께 쓸 수 있다
        return ChatOpenAI(model=model, use_responses_api=True, timeout=300, max_retries=3)
    from langchain_anthropic import ChatAnthropic

    class Claude(ChatAnthropic):
        """새 Claude 모델은 도구를 강제로 부르게 하면 거부한다. 그래서 정해진 칸은 도구가 아니라 구조화 출력으로 받는다."""
        def with_structured_output(self, schema, *, method="json_schema", **kwargs):
            return super().with_structured_output(schema, method=method, **kwargs)
    return Claude(model=model, max_tokens=16000, timeout=300, max_retries=3)


def answer_format(schema):
    """에이전트의 마지막 답을 정해진 칸으로 받는 방법. 가짜 모델은 도구 방식만 흉내 낼 수 있어 연습 모드에서만 다르다."""
    from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
    if _flags["mock"]:
        return ToolStrategy(schema)
    # GPT는 엄격하게 받겠다고 해야 칸이 빠지지 않는다. Claude는 늘 정해진 칸을 지킨다
    return ProviderStrategy(schema, strict=None if CFG.WORKER_MODEL.startswith("claude") else True)


def lead():
    return _chat(CFG.LEAD_MODEL)


def worker_model():
    return _chat(CFG.WORKER_MODEL)


def single_model():
    return _chat(CFG.SINGLE_MODEL)


def search_tool():
    """Tavily 웹 검색. 검색이 필요한 주제에서 topic.tools 가 가져다 쓴다."""
    if _flags["mock"]:
        from mock import tavily_search
        return tavily_search
    from langchain_tavily import TavilySearch
    load_env()
    return TavilySearch(max_results=CFG.SEARCH_RESULTS)


def search_limit(task: dict) -> int:
    """이 과제를 맡은 워커의 도구 횟수. 나머지 담당은 여러 가지를 살펴야 해서 더 많이 준다."""
    return CFG.REST_BUDGET if task.get("rest") else CFG.TOOL_BUDGET


def estimate(inp: dict, compare_runs: int = 0) -> dict:
    """최악의 경우 사용량(대략). 재시도와 토큰 수는 세지 않는다."""
    before = _flags["mock"]
    use_mock()   # 도구의 이름만 필요하다. 키가 없어도 셀 수 있게 가짜 검색으로 만든다
    try:
        tools = [t.name for t in topic().tools(inp)]
    finally:
        use_mock(before)
    workers = CFG.MAX_TASKS * (1 + CFG.MAX_RETRIES)
    per_round = CFG.MAX_TASKS * CFG.TOOL_BUDGET
    if getattr(topic(), "REST_WORKER", False):   # 한 명은 나머지 담당이라 횟수가 다르다
        per_round += CFG.REST_BUDGET - CFG.TOOL_BUDGET
    calls = per_round * (1 + CFG.MAX_RETRIES) * len(tools)
    llm = 2 + CFG.MAX_RETRIES + workers + calls
    searches = per_round * (1 + CFG.MAX_RETRIES) if "tavily_search" in tools else 0
    if compare_runs:   # 단일 에이전트는 팀이 쓴 만큼 도구를 쓴다
        return {"search": searches * 2 * compare_runs, "llm": (llm + calls + 1) * compare_runs}
    return {"search": searches, "llm": llm}


def missing_keys(need: dict) -> list:
    load_env()
    models = (CFG.LEAD_MODEL, CFG.WORKER_MODEL, CFG.SINGLE_MODEL)
    keys = sorted({"ANTHROPIC_API_KEY" if m.startswith("claude") else "OPENAI_API_KEY" for m in models}) + (["TAVILY_API_KEY"] if need["search"] else [])
    return [k for k in keys if not os.environ.get(k)]
