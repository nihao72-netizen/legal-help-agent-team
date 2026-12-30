"""4단계: 점검과 종합."""
import unittest

import config
import graph
import review
import topic
from config import CFG
from state import latest

INPUT = {"id": "t", "title": "시험", "text": "입력", "params": {}}


def rec(idx, attempt, value, url="https://ok.example"):
    result = None if value is None else {"title": str(idx), "value": value, "url": url}
    return {"idx": idx, "attempt": attempt, "result": result, "error": "" if result else "오류", "seen": ["https://ok.example"]}


class Phase4(unittest.TestCase):
    def setUp(self):
        config.use_mock()
        config.use_topic("tests.fake_topic")

    def tearDown(self):
        config.use_mock(False)
        config.use_topic()

    def test_1_다시_맡기는_횟수에_상한이_있다(self):
        state = {"input": INPUT, "tasks": [{"title": "가"}], "records": [rec(0, 1, 999)]}
        self.assertEqual(review.review({**state, "attempt": 1})["todo"], [0] if CFG.MAX_RETRIES else [])
        self.assertEqual(review.review({**state, "attempt": CFG.MAX_RETRIES + 1})["todo"], [])

    def test_2_종합에는_마지막_성공_결과를_쓴다(self):
        good = latest([rec(0, 2, 10), rec(0, 1, 999), rec(1, 1, 20), rec(1, 2, None), rec(2, 1, None)])
        self.assertEqual({i: r["result"]["value"] for i, r in good.items()}, {0: 10, 1: 20})

    def test_3_문제가_있는_과제만_찾는다(self):
        records = [rec(0, 1, 10), rec(1, 1, 999), rec(2, 1, 10, "https://fake.example"), rec(3, 1, None)]
        self.assertEqual(sorted(review.find_problems(INPUT, [{}] * 4, records)), [1, 2, 3])

    def test_4_바뀐_수치와_주소를_찾는다(self):
        source = "비용 12,000원, 30분 https://ok.example"
        self.assertEqual(review.changed_facts("12000원에 30분", source), [])
        self.assertEqual(review.changed_facts("비용 13,000원 https://no.example", source), ["13000", "https://no.example"])

    def test_5_팀_전체가_돌고_걸린_일만_다시_맡긴다(self):
        self.assertIs(graph.review, review.review, "graph.py 의 빈 점검·종합을 지우고 from review import review, synthesize 를 넣으세요")
        out = graph.run(INPUT)
        again = [r for r in out["records"] if r["attempt"] == 2]
        self.assertEqual([r["idx"] for r in again], [0])
        self.assertIn("[다시 맡은 이유]", again[0]["message"])
        self.assertNotIn("500", out["report"])            # 다시 맡긴 결과가 쓰였다
        self.assertIn("987654", out["warnings"])          # 지어낸 수치를 잡았다

    def test_6_내_주제의_점검이_연습_모드에서_작동한다(self):
        config.use_topic()
        out = graph.run({**INPUT, "params": {k: v for k, (_, v) in topic.PARAMS.items()}})
        self.assertTrue([r for r in out["records"] if r["attempt"] == 2],
                        "topic.mock_result 의 첫 결과 하나는 check 에 걸리게 만들어 다시 맡기는 흐름을 확인하세요")
        self.assertEqual(out["problems"], {}, "다시 맡은 결과(메시지에 [다시 맡은 이유] 가 있음)는 check 를 통과해야 합니다")


if __name__ == "__main__":
    unittest.main()
