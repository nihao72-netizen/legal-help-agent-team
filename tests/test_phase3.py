"""3단계: 팀의 뼈대와 내 주제 파일. API 를 부르지 않는다."""
import threading
import unittest
from unittest.mock import patch

import config
import graph
import topic
from config import CFG

INPUT = {"id": "t", "title": "시험", "text": "입력", "params": {}}
DONE = {"result": {"title": "가", "value": 1, "url": ""}, "calls": {}, "tool_log": [], "seen": []}


class Team(unittest.TestCase):
    """팀 구조. 작은 시험용 주제로 확인한다."""
    def setUp(self):
        config.use_mock()
        config.use_topic("tests.fake_topic")

    def tearDown(self):
        config.use_mock(False)
        config.use_topic()

    def one(self, **more):
        return graph.worker({"input": INPUT, "idx": 0, "task": {"title": "과제1", "brief": "지시"}, "others": [],
                             "attempt": 1, "feedback": [], "previous": {}, **more})["records"][0]

    def test_1_과제가_많아도_상한에서_자른다(self):
        self.assertEqual(len(graph.plan({"input": INPUT})["tasks"]), CFG.MAX_TASKS)

    def test_2_도구_호출을_코드로_막는다(self):
        self.assertEqual(self.one()["calls"], {"tavily_search": CFG.TOOL_BUDGET})

    def test_3_워커가_동시에_실행된다(self):
        together = threading.Barrier(CFG.MAX_TASKS, timeout=10)   # 모두 모여야 열리는 문

        def wait(state, message, m):
            together.wait()
            return dict(DONE)
        with patch.object(graph, "run_worker", wait):
            out = graph.run(INPUT)
        self.assertEqual([r["error"] for r in out["records"] if r["attempt"] == 1], [""] * CFG.MAX_TASKS)

    def test_4_한_명이_실패해도_나머지는_남는다(self):
        def fail_one(state, message, m):
            if state["idx"] == 0:
                raise RuntimeError("검색 서버 오류")
            return dict(DONE)
        with patch.object(graph, "run_worker", fail_one):
            try:
                out = graph.run(INPUT)
            except RuntimeError:
                self.fail("워커 한 명의 오류로 전체가 멈췄습니다 (TODO 3-1)")
        first = {r["idx"]: r for r in out["records"] if r["attempt"] == 1}
        self.assertIn("검색 서버 오류", first[0]["error"])
        self.assertIsNone(first[0]["result"])
        self.assertTrue(all(first[i]["result"] for i in range(1, CFG.MAX_TASKS)))

    def test_6_키가_없어도_예상_사용량을_센다(self):
        config.use_mock(False)
        with patch.dict("os.environ", {}, clear=True):
            need = config.estimate(INPUT)
        self.assertEqual(need["search"], CFG.MAX_TASKS * (1 + CFG.MAX_RETRIES) * CFG.TOOL_BUDGET)

    def test_5_워커가_한_일을_기록한다(self):
        r = self.one()
        self.assertIn("[맡은 일] 과제1", r["message"] or "", "받은 지시(message)가 없습니다 (TODO 3-2)")
        self.assertGreater(r["tokens"] or 0, 0)
        self.assertGreaterEqual(r["ended"] or 0, r["started"] or 1)


class MyTopic(unittest.TestCase):
    """내 주제 파일이 팀과 맞물리는지 확인한다."""
    def setUp(self):
        config.use_mock()

    def tearDown(self):
        config.use_mock(False)

    def test_1_예시를_내_주제로_바꿨다(self):
        self.assertFalse(topic.EXAMPLE, "topic.py 를 분업 표대로 바꾼 뒤 EXAMPLE 을 False 로 바꾸세요")

    def test_2_연습용_결과가_형식에_맞는다(self):
        topic.Plan(tasks=topic.mock_plan())
        self.assertGreater(len(topic.mock_plan()), CFG.MAX_TASKS, "mock_plan 은 상한보다 많이 만들어야 상한을 시험할 수 있습니다")
        for t in topic.tools(INPUT):
            self.assertIn(t.name, topic.MOCK_ARGS)

    def test_3_연습_모드로_끝까지_돈다(self):
        out = graph.run({**INPUT, "params": {k: v for k, (_, v) in topic.PARAMS.items()}})
        self.assertEqual([r["error"] for r in out["records"]], [""] * len(out["records"]))
        self.assertTrue(out["report"])

    def test_4_다른_워커의_범위를_알려_준다(self):
        text = topic.worker_input({"input": INPUT, "idx": 0, "task": topic.mock_plan()[0], "others": ["옆 워커의 범위"],
                                   "attempt": 1, "feedback": [], "previous": {}})
        self.assertIn("옆 워커의 범위", text)


if __name__ == "__main__":
    unittest.main()
