"""API 없이 연습하기 위한 가짜 모델과 가짜 검색. 결과 내용은 모두 지어낸 예시다.
가짜 모델은 일부러 말을 안 듣는다: 과제를 너무 많이 만들고, 막힐 때까지 도구를 쓰고,
첫 결과는 점검에 걸리게 낸다. 코드로 정한 규칙이 이를 막는지 보기 위해서다."""
import re

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool

from config import topic


@tool("tavily_search")
def tavily_search(query: str) -> dict:
    """웹을 검색한다. (연습용 가짜 검색)"""
    return {"query": query, "results": [
        {"title": f"{query} 자료 {i}", "url": f"https://site{i}.example/page",
         "content": f"{query}에 대한 연습용 본문 {i}. " * 10, "score": 0.9} for i in range(1, 4)]}


class MockChat(BaseChatModel):
    tool_names: list = []

    @property
    def _llm_type(self) -> str:
        return "mock"

    def bind_tools(self, tools, **kwargs):
        names = [getattr(t, "name", None) or (t.get("function", t).get("name") if isinstance(t, dict) else t.__name__)
                 for t in tools]
        return MockChat(tool_names=names)

    def with_structured_output(self, schema, **kwargs):
        T = topic()

        def answer(_):
            if schema.__name__ == "Plan":
                return schema(tasks=T.mock_plan())
            return schema(issues=[])   # 코디네이터의 판단 점검(Judge)
        return RunnableLambda(answer)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        T = topic()
        text = "\n".join(str(m.content) for m in messages)
        tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]
        blocked = {m.name for m in tool_msgs if m.status == "error"}
        n, calls, content = len(tool_msgs), [], ""
        usable = [t for t in self.tool_names if t in T.MOCK_ARGS and t not in blocked]
        if usable:   # 막힐 때까지 계속 부른다
            calls = [{"name": usable[0], "args": T.MOCK_ARGS[usable[0]], "id": f"call_{n}"}]
        elif T.Result.__name__ in self.tool_names:
            calls = [{"name": T.Result.__name__, "args": T.mock_result(text), "id": f"call_{n}"}]
        elif "Final" in self.tool_names:
            results = [T.mock_result(f"{t['title']}\n{t['brief']}") for t in T.mock_plan()[:3]]
            calls = [{"name": "Final", "args": {"summary": "연습용 요약이다.", "results": results}, "id": f"call_{n}"}]
        else:   # 종합: 워커 결과에 없는 수치를 일부러 끼워 넣는다
            content = "연습용 머리말이다. 지어낸 수치 987654를 끼워 넣었다."
        n_in, n_out = len(text) // 4, 50 + len(re.sub(r"\s", "", content + str(calls))) // 4
        msg = AIMessage(content=content, tool_calls=calls,
                        usage_metadata={"input_tokens": n_in, "output_tokens": n_out, "total_tokens": n_in + n_out},
                        response_metadata={"model_name": "mock"})
        return ChatResult(generations=[ChatGeneration(message=msg)])
