"""5단계: 공정한 비교. 실제 성능이 아니라 비교 방법이 맞는지 본다."""
import unittest

import compare
import config
import topic

INPUT = {"id": "t", "title": "시험", "text": "입력", "params": {}}


class Phase5(unittest.TestCase):
    def setUp(self):
        config.use_mock()
        config.use_topic("tests.fake_topic")

    def tearDown(self):
        config.use_mock(False)
        config.use_topic()

    def test_1_단일_에이전트에게_팀이_쓴_만큼_준다(self):
        row = compare.compare_once(INPUT, mock=True)
        self.assertEqual(row["single_error"], "")
        self.assertGreater(row["team"]["도구 호출"], 0)
        self.assertEqual(row["single"]["도구 호출"], row["team"]["도구 호출"])

    def test_2_같은_입력을_여러_번_돌린_평균을_낸다(self):
        rows = [{"input": "A", "team": {"점수": a}, "single": {"점수": b}} for a, b in ((1, 5), (2, 6))]
        rows.append({"input": "B", "team": {"점수": 7}, "single": {"점수": 8}})
        self.assertEqual(compare.averages(rows), [("A", "점수", 1.5, 5.5), ("B", "점수", 7, 8)])

    def test_3_내_주제의_지표가_숫자이고_이유가_있다(self):
        config.use_topic()
        for results in ([], [topic.mock_result("시험")]):
            m = topic.metrics({**INPUT, "params": {k: v for k, (_, v) in topic.PARAMS.items()}}, results)
            self.assertGreaterEqual(len(m), 2, "주제에 맞는 지표를 두 개 이상 만드세요")
            for name, value in m.items():
                self.assertIsInstance(value, (int, float), name)
                self.assertTrue(topic.METRIC_WHY.get(name), f"METRIC_WHY 에 고른 이유를 적으세요: {name}")

    def test_4_예산이_없는_도구는_주지_않는다(self):
        from baseline import run_single
        out = run_single(INPUT, {})
        self.assertEqual((out["error"], sum(out["calls"].values())), ("", 0))


if __name__ == "__main__":
    unittest.main()
