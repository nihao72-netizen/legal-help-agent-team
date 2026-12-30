"""1단계: 주제와 판별. 답의 내용이 좋은지는 사람이 판단하고, 여기서는 빠진 것만 찾는다."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESIGN = json.loads((ROOT / "docs" / "team_state.json").read_text(encoding="utf-8"))["design"]
INPUTS = json.loads((ROOT / "data" / "inputs.json").read_text(encoding="utf-8"))


class Phase1(unittest.TestCase):
    def test_1_주제를_한_문장으로_적었다(self):
        self.assertGreater(len(DESIGN["sentence"]), 20, "design.sentence 에 '나는 (누가)의 (어떤 일)을 ...' 문장을 적으세요")

    def test_2_입력이_세_개_이상이고_손으로_나눠_보았다(self):
        self.assertGreaterEqual(len(INPUTS), 3)
        self.assertEqual(len({x["id"] for x in INPUTS}), len(INPUTS), "id 가 겹칩니다")
        for x in INPUTS:
            self.assertTrue(x["title"] and x["text"], f"입력 {x['id']} 의 title 과 text 를 채우세요")
            self.assertTrue(x["human_split"], f"입력 {x['id']} 을 손으로 나눈 결과(human_split)를 적으세요")

    def test_3_작은_입력이_하나_이상_있다(self):
        self.assertTrue(any(x["small"] for x in INPUTS), "나누지 않아도 될 만큼 작은 입력에 small: true 를 적으세요")

    def test_4_판별_질문에_입력을_근거로_답했다(self):
        for q in DESIGN["screening"]:
            self.assertIn(q["answer"], ("예", "아니요"), q["question"])
            self.assertGreater(len(q["evidence"]), 15, f"근거를 적으세요: {q['question']}")
            self.assertTrue(any(f"입력 {x['id']}" in q["evidence"] for x in INPUTS),
                            f"근거에 '입력 A'처럼 어느 입력을 보고 판단했는지 적으세요: {q['question']}")


if __name__ == "__main__":
    unittest.main()
