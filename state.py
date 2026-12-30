"""노드끼리 주고받는 데이터의 모양과 함께 쓰는 작은 도구."""
import operator
import re
import time
from typing import Annotated, TypedDict

from langchain_core.callbacks import UsageMetadataCallbackHandler


class TeamState(TypedDict):
    """그래프 전체가 함께 보는 공용 게시판. 코디네이터 쪽 노드가 읽고 쓴다."""
    input: dict       # data/inputs.json 의 입력 하나
    tasks: list       # 코디네이터가 나눈 과제. 과제마다 {"title": 제목, "brief": 지시, ...}
    todo: list        # 이번에 워커를 보낼 과제 번호
    attempt: int      # 1이면 처음, 2면 한 번 다시 맡긴 것
    problems: dict    # 점검에서 걸린 과제 번호와 이유
    records: Annotated[list, operator.add]   # 워커 기록. 동시에 올라오므로 덮어쓰지 않고 이어 붙인다
    usage: Annotated[list, operator.add]     # 코디네이터가 쓴 토큰과 시간
    report: str       # 완성된 결과물
    warnings: list    # 종합하면서 바뀐 것으로 의심되는 수치와 주소
    log: Annotated[list, operator.add]


class WorkerState(TypedDict):
    """워커 한 명에게만 건네는 업무 메모. 워커는 공용 게시판을 보지 못한다."""
    input: dict
    idx: int          # 맡은 과제 번호
    task: dict        # 맡은 과제
    others: list      # 다른 워커가 맡은 과제 제목. 범위가 겹치지 않게 하려고 준다
    attempt: int
    feedback: list    # 다시 맡은 일이면 점검에서 걸린 이유
    previous: dict    # 다시 맡은 일이면 앞서 낸 결과


class Meter:
    """시작과 끝 시각, 토큰을 잰다. with Meter() as m: 안에서 config=m.config 로 부른다."""
    def __enter__(self):
        self._cb = UsageMetadataCallbackHandler()
        self.config = {"callbacks": [self._cb]}
        self.started = time.time()
        return self

    def __exit__(self, *_):
        self.ended = time.time()

    @property
    def tokens(self) -> int:
        return sum(u.get("total_tokens", 0) for u in self._cb.usage_metadata.values())

    def row(self, node: str) -> dict:
        return {"node": node, "tokens": self.tokens, "started": self.started, "ended": self.ended}


# TODO(학습) 4-2: 다시 맡기면 같은 과제의 기록이 두 개가 된다. 종합에는 무엇을 넘겨야 할까?
#   입력: records 는 워커 기록 전체다. 기록마다 "idx"(과제 번호), "attempt"(몇 번째), "result", "error" 가 있다.
#   기대: {과제 번호: 기록}. 실패하지 않은(result 가 있는) 기록 가운데 attempt 가 가장 큰 것 하나씩.
#   힌트: attempt 순으로 정렬한 뒤 dict 에 차례로 넣으면 뒤에 온 것이 앞의 것을 대신한다.
def latest(records: list) -> dict:
    """과제마다 종합에 쓸 기록 하나를 고른다. 처음 기록도 records 에는 그대로 남아 있다."""
    return {r["idx"]: r for r in records if r["attempt"] == 1 and r["result"]}


def has_quote(text: str, quote: str) -> bool:
    """근거 문장이 원문에 실제로 있는지 본다. 띄어쓰기와 줄바꿈 차이는 무시한다."""
    flat = re.sub(r"\s+", "", quote)
    return bool(flat) and flat in re.sub(r"\s+", "", text)


URL_RE = re.compile(r"https?://[^\s\"'<>\])}\\|]+")


def find_urls(text: str) -> set:
    return {u.rstrip(".,;:") for u in URL_RE.findall(text)}
