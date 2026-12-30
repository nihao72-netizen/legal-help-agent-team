"""우리 주제: 전문가를 찾아가기 부담스러운 일반인을 위한 법률·행정 문제 정리.
2단계에서 확정한 분업 표(docs/team_state.json 의 design.division)를 코드로 옮긴 파일이다. 참고용 자료이며 법률 자문이 아니다."""
import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field

from config import CFG, search_limit, search_tool

EXAMPLE = False
NAME = "내 상황에 맞는 전문가 찾기와 법률 정보 정리"
INPUT_LABEL = "내 상황"
PARAMS = {}   # 입력마다 따로 정할 숫자 조건이 없다

EXPERTS = "변호사, 법무사, 노무사, 변리사, 세무사, 공인중개사"
REST_WORKER = True   # 과제를 나눌 때 한 명은 빠진 것을 찾는 나머지 담당으로 둔다
NOTICE = "이 자료는 상담 전에 보는 참고용 정리이며 법률 자문이 아닙니다. 결정하기 전에 출처를 확인하고 전문가와 상담하세요."


# ── 나누는 기준: 대표 전문가를 고르고, 그 전문가가 확인할 질문별로 나눈다 ──────────
class Task(BaseModel):
    title: str = Field(description="확인할 질문 하나. 예: 이사해도 내 권리가 지켜지는지")
    brief: str = Field(description="워커에게 주는 지시. 무엇을 알아볼지, 상황에서 꼭 볼 조건, 다루지 말아야 할 범위")
    expert: Literal["변호사", "법무사", "노무사", "변리사", "세무사", "공인중개사", "그 밖"] = Field(
        description="대표 전문가. 모든 과제에 같은 전문가를 적는다")
    also: str = Field(description="함께 찾아갈 수 있는 다른 전문가. expert 가 '그 밖'이면 알맞은 곳. 없으면 빈 문자열")
    rest: bool = Field(description="다른 과제에 들지 않은 것을 모두 살피는 나머지 담당이면 true, 아니면 false")


class Plan(BaseModel):
    tasks: list[Task]


def plan_prompt() -> str:
    return f"""너는 법률·행정 문제 상담소의 접수 실장이다. 손님의 상황을 읽고, 맞는 전문가를 정한 뒤 확인할 질문을 조사 담당에게 나눠 준다.
- 대표 전문가를 한 명만 고른다: {EXPERTS}. 다른 전문가도 가능하면 also 에 함께 적는다.
- 여섯 전문가 가운데 맞는 사람이 없으면 억지로 고르지 말고 '그 밖'으로 하고, also 에 알맞은 곳을 적는다.
- 그 전문가가 확인할 질문별로 나눈다. 가장 중요한 질문을 골라 서로 겹치지 않게 최대 {CFG.MAX_TASKS - 1}개까지 만들고 rest 는 false 로 한다.
- 그다음 마지막 과제 하나를 '나머지 담당'에게 준다. rest 는 true 로 한다. brief 에는 앞의 질문에 들지 않은 것 가운데 손님이 직접 묻지 않았더라도 이 상황에서 챙겨야 할 권리, 받을 수 있는 지원, 놓치면 안 되는 기한, 조심할 위험을 떠오르는 대로 모두 적고, 여기에 적지 않은 것도 스스로 찾게 한다.
- 확인할 질문이 하나뿐이면 나누지 말고 과제를 하나만 만든다. 이때는 나머지 담당을 두지 않고 rest 를 false 로 한다.
- 법률 답을 미리 단정하지 않는다. 답은 조사 담당이 근거를 찾은 뒤에 낸다. brief 에는 알아볼 것만 적는다."""


# ── 워커가 읽는 것과 돌려주는 것 ───────────────────────────────────
class Law(BaseModel):
    name: str = Field(description="법 이름. 예: 주택임대차보호법")
    article: str = Field(description="몇 조인지. 예: 제3조의3")
    gist: str = Field(description="그 조항의 요지를 쉬운 말로 한두 문장")
    url: str = Field(description="근거가 된 검색 결과의 주소")


class Case(BaseModel):
    summary: str = Field(description="실제 사례나 판례의 요약. 이 상황과 비슷한 점과 다른 점")
    url: str = Field(description="근거가 된 검색 결과의 주소")


class Result(BaseModel):
    question: str = Field(description="맡은 질문")
    expert: str = Field(description="대표 전문가와, 있다면 함께 찾아갈 수 있는 전문가. 예: 변호사 (법무사도 가능)")
    answer: str = Field(description="참고할 답. 법을 모르는 사람도 알 수 있는 쉬운 말로 두세 문장. 결과를 장담하지 않는다")
    laws: list[Law] = Field(description="근거가 되는 법 조항")
    cases: list[Case] = Field(description="실제 사례. 찾지 못했으면 빈 목록")
    prepare: list[str] = Field(description="상담 전에 챙길 준비물과 지켜야 할 기한")
    missing: str = Field(description="찾지 못했거나 확실하지 않은 점. 없으면 빈 문자열")


def worker_prompt(task: dict) -> str:
    """모두 같은 일을 하고 맡은 질문만 다르다. 전문가의 관점은 메모에 적힌 대표 전문가를 따른다."""
    expert = task["also"] if task["expert"] == "그 밖" and task["also"] else task["expert"]
    scope = (f"""- 너는 나머지 담당이다. 먼저 [다른 담당이 맡은 질문]을 보고, 이 상황에서 거기에 들지 않은 권리, 받을 수 있는 지원, 기한, 위험을 모두 떠올린다. [지시]에 없는 것도 찾는다.
- {expert}의 관점에서 이 사람에게 중요한 것부터 조사한다. 다른 담당이 맡은 질문은 다루지 않는다.
- answer 에는 찾은 것을 하나씩 나누어 적는다. 이때는 두세 문장보다 길어도 된다. 떠올렸지만 조사하지 못한 것은 missing 에 적는다."""
             if task.get("rest") else f"- {expert}의 관점에서 맡은 질문만 조사한다. 다른 담당이 맡은 질문은 다루지 않는다.")
    return f"""너는 {expert} 사무실의 조사 담당이다. 법을 모르는 일반인이 상담 전에 읽을 참고 자료를 만든다.
{scope}
- tavily_search 로 찾는다. 검색은 최대 {search_limit(task)}번이다. 법 조항을 먼저 찾고, 그다음 실제 사례를 찾는다.
- 법 조항에는 법 이름과 몇 조인지를 꼭 적는다. url 에는 검색 결과에 나온 주소만 쓴다.
- 찾지 못했거나 확실하지 않은 것은 지어내지 말고 missing 에 적는다.
- 쉬운 말로 쓴다. "반드시 이긴다"처럼 결과를 장담하지 않는다."""


def worker_input(state: dict) -> str:
    """워커가 읽는 것. 여기에 없는 것은 워커가 모른다."""
    task = state["task"]
    return (f"[상황]\n{state['input']['text']}\n\n"
            f"[대표 전문가] {task['expert']}\n[함께 찾아갈 수 있는 곳] {task['also'] or '없음'}\n"
            f"[맡은 질문] {task['title']}\n[지시] {task['brief']}\n"
            f"[다른 담당이 맡은 질문] {', '.join(state['others']) or '없음'}")


def tools(inp: dict) -> list:
    """워커와 단일 에이전트가 쓰는 도구"""
    return [search_tool()]


# ── 점검 기준: 코드로 계산할 수 있는 것 ─────────────────────────────
ARTICLE_RE = re.compile(r"\d+\s*조")


def check(inp: dict, results: dict) -> dict:
    """results 는 {과제 번호: Result 의 dict}. 다시 맡길 {과제 번호: [이유, ...]} 를 돌려준다.
    검색에서 받은 적 없는 주소는 review.py 가 모든 주제에 공통으로 찾는다. 여기서는 빈 주소만 본다."""
    problems = {}
    for i, r in results.items():
        why = []
        if not r["laws"]:
            why.append("근거가 되는 법 조항이 하나도 없다. 법 이름, 조 번호, 출처 주소를 갖춘 조항을 하나 이상 찾아 넣는다")
        for law in r["laws"]:
            if not ARTICLE_RE.search(law["article"]):
                why.append(f"'{law['name']}' 항목에 조 번호가 없다. article 에 '제3조'처럼 적는다")
        if any(not x["url"].strip() for x in r["laws"] + r["cases"]):
            why.append("출처 주소가 빈 법 조항이나 사례가 있다. 검색 결과의 주소를 넣고, 없으면 그 항목을 뺀다")
        if not r["cases"] and not r["missing"].strip():
            why.append("실제 사례가 없는데 찾지 못했다고 밝히지 않았다. 사례를 하나 이상 찾거나, 찾지 못했다고 missing 에 적는다")
        if why:
            problems[i] = why
    return problems


# 코드로 계산할 수 없는 기준만 적는다. 비워 두면 코디네이터(LLM)는 점검하지 않는다
JUDGE_PROMPT = ""


# ── 종합: 본문은 코드가 만들고, 코디네이터는 머리말만 쓴다 ──────────────────
SYNTH_PROMPT = """너는 법률·행정 문제 상담소의 접수 실장이다. 조사 담당들의 결과를 읽고, 손님에게 줄 머리말을 3~5문장으로 쓴다.
- 어느 전문가를 찾아가면 좋은지와 그 이유, 가장 먼저 할 일, 담당들이 찾지 못한 점을 쉬운 말로 알려 준다.
- 담당들의 답이 서로 다르면 어느 부분이 다른지 밝힌다.
- 주어진 결과에 있는 내용과 숫자만 쓴다. 본문은 따로 붙으므로 다시 쓰지 않는다. 결과를 장담하지 않는다."""


def render(inp: dict, results: list) -> str:
    """결과물 본문. 워커가 돌려준 값을 코드로 옮기므로 조항과 주소가 바뀌지 않는다."""
    def bullets(items: list, empty: str) -> str:
        return "\n".join(f"- {x}" for x in items) or f"- {empty}"

    parts = []
    for r in results:
        laws = [f"**{x['name']} {x['article']}**: {x['gist']} ([출처]({x['url']}))" for x in r["laws"]]
        cases = [f"{x['summary']} ([출처]({x['url']}))" for x in r["cases"]]
        parts.append(f"## {r['question']}\n\n{r['answer']}\n\n"
                     f"**찾아갈 전문가:** {r['expert']}\n\n"
                     f"### 법 조항\n\n{bullets(laws, '찾지 못함')}\n\n"
                     f"### 실제 사례\n\n{bullets(cases, '찾지 못함')}\n\n"
                     f"### 준비물과 기한\n\n{bullets(r['prepare'], '없음')}\n\n"
                     f"### 찾지 못한 점\n\n{r['missing'] or '없음'}")
    return "\n\n".join(parts + [f"> {NOTICE}"])


# ── 비교 (지표는 5단계에서 다시 정한다) ─────────────────────────────────
SINGLE_PROMPT = f"""너는 혼자 일하는 법률·행정 문제 조사 담당이다. 법을 모르는 일반인이 상담 전에 읽을 참고 자료를 만든다.
- 상황을 읽고 대표 전문가를 한 명 고른다: {EXPERTS}. 맞는 사람이 없으면 그 밖에 알맞은 곳을 적는다.
- 그 전문가가 확인할 질문을 서로 겹치지 않게 정하고 모두 조사한다. 질문이 하나뿐이면 나누지 않는다.
- 손님이 직접 묻지 않았더라도 이 상황에서 챙겨야 할 권리, 받을 수 있는 지원, 놓치면 안 되는 기한, 조심할 위험이 있으면 함께 조사한다.
- tavily_search 로 법 조항을 먼저 찾고, 그다음 실제 사례를 찾는다.
- 법 조항에는 법 이름과 몇 조인지를 꼭 적는다. url 에는 검색 결과에 나온 주소만 쓴다.
- 찾지 못했거나 확실하지 않은 것은 지어내지 말고 missing 에 적는다. 쉬운 말로 쓰고 결과를 장담하지 않는다.
- results 에는 질문마다 하나씩 넣는다. summary 에는 찾아갈 전문가와 이유, 먼저 할 일, 찾지 못한 점을 3~5문장으로 쓴다."""


def _law_keys(results: list) -> list:
    """질문마다 쓴 법 조항. 띄어쓰기와 '제' 표기의 차이는 무시한다."""
    def key(x):
        return re.sub(r"\s|제(?=\d)", "", x["name"] + x["article"])
    return [k for r in results for k in {key(x) for x in r["laws"] if ARTICLE_RE.search(x["article"]) and x["url"].strip()}]


def metrics(inp: dict, results: list) -> dict:
    """주제에 맞는 지표. 값은 숫자여야 하고, 고른 이유는 METRIC_WHY 에 적는다."""
    counts = Counter(_law_keys(results))
    return {"근거를 갖춘 법 조항 수": len(counts),
            "질문끼리 겹친 조항 수": sum(1 for n in counts.values() if n > 1)}


METRIC_WHY = {"근거를 갖춘 법 조항 수": "조 번호와 출처가 있어야 답이 맞는지 직접 확인할 수 있다",
              "질문끼리 겹친 조항 수": "조사 담당끼리는 서로의 결과를 못 봐서, 같은 것을 또 조사하며 검색을 낭비할 수 있다"}


# ── 연습 모드가 쓰는 가짜 응답 ──────────────────────────────────
MOCK_ARGS = {"tavily_search": {"query": "연습용 검색"}}


def mock_plan() -> list:
    """일부러 상한보다 2개 많이 만든다."""
    return [{"title": f"연습 질문 {i + 1}", "brief": f"{i + 1}번 질문만 다룬다.", "expert": "변호사", "also": "법무사",
             "rest": i == CFG.MAX_TASKS + 1}   # 맨 뒤의 나머지 담당은 잘리지 않아야 한다
            for i in range(CFG.MAX_TASKS + 2)]


def mock_result(text: str) -> dict:
    """연습 질문 1의 첫 결과는 일부러 법 조항을 빠뜨려 점검에 걸리게 한다. 다시 맡으면 고친다."""
    mine = re.search(r"\[맡은 질문\] (.+)", text)
    title = mine[1] if mine else text.split("\n")[0]
    bad = bool(mine) and title == "연습 질문 1" and "[다시 맡은 이유]" not in text
    return {"question": title, "expert": "변호사 (법무사도 가능)", "answer": f"{title}에 대한 연습용 답이다.",
            "laws": [] if bad else [{"name": "연습용 법", "article": f"제{title[-1]}조", "gist": "연습용 요지다.",
                                     "url": "https://site1.example/page"}],
            "cases": [{"summary": "연습용 사례다.", "url": "https://site2.example/page"}],
            "prepare": ["연습용 계약서"], "missing": ""}
