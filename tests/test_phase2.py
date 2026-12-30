"""2단계: 분업 표. 여섯 칸이 모두 찼고, 상한이 숫자로 적혔는지 본다."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = json.loads((ROOT / "docs" / "team_state.json").read_text(encoding="utf-8"))


class Phase2(unittest.TestCase):
    def test_1_여섯_칸을_모두_채웠다(self):
        for row in STATE["design"]["division"]:
            self.assertGreater(len(row["value"]), 10, f"비어 있거나 너무 짧습니다: {row['label']}")
            self.assertNotEqual(row["value"], row["example"], f"예시를 그대로 옮겼습니다: {row['label']}")

    def test_2_상한이_설정값과_같다(self):
        limits = next(r["value"] for r in STATE["design"]["division"] if r["id"] == "limits")
        numbers = {int(n) for n in re.findall(r"\d+", limits)}
        for key in ("TOOL_BUDGET", "MAX_RETRIES"):
            self.assertIn(STATE["config"][key], numbers, f"표의 '코드로 막는 것'에 {key} 값 {STATE['config'][key]} 이 없습니다")


if __name__ == "__main__":
    unittest.main()
