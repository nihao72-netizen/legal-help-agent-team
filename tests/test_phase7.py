"""7단계: 제출 전 점검. 채점 기준 가운데 코드로 셀 수 있는 것만 본다. 판단의 내용은 사람이 확인한다."""
import json
import re
import subprocess
import unittest
from collections import Counter

import topic
from config import ROOT

NEED = ["data/inputs.json", "graph.py", "topic.py", "review.py", "state.py", "config.py", "baseline.py", "compare.py",
        "run.py", "app.py", "requirements.txt", "REPORT.md"]
KEY = re.compile(r"sk-[A-Za-z0-9_-]{20,}|tvly-[A-Za-z0-9_-]{16,}")


def committed() -> list:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True)
    return [p for p in out.stdout.decode("utf-8").split("\0") if p]


class Phase7(unittest.TestCase):
    def test_1_제출할_파일이_모두_커밋되었다(self):
        files = committed()
        self.assertEqual([p for p in NEED + ["output/compare.json"] if p not in files], [], "커밋되지 않은 파일")
        self.assertFalse(topic.EXAMPLE)

    def test_2_API_키가_들어_있지_않다(self):
        files = committed()
        self.assertNotIn(".env", files)
        found = [p for p in files if (ROOT / p).is_file() and KEY.search((ROOT / p).read_bytes().decode("utf-8", "ignore"))]
        self.assertEqual(found, [], "키로 보이는 글자가 있는 파일. 커밋 이력에도 남아 있는지 확인하세요")

    def test_3_입력_세_개를_두_번씩_실제로_비교했다(self):
        path = ROOT / "output" / "compare.json"
        self.assertTrue(path.exists(), "python compare.py --runs 2 --yes 로 만든 결과가 없습니다")
        rows = json.loads(path.read_text(encoding="utf-8"))
        ok = Counter(r["input"] for r in rows if not r["single_error"])
        self.assertGreaterEqual(sum(1 for n in ok.values() if n >= 2), 3, f"성공한 비교 횟수: {dict(ok)}")

    def test_4_보고서의_모든_칸을_채웠다(self):
        text = (ROOT / "REPORT.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\(채우기[^)]*\)", text), [])
        for title in ("만든 것", "분업 구조", "에이전트 구조", "비교 결과", "데모와 회고"):
            self.assertRegex(text, rf"(?m)^## .*{title}")

    def test_5_화면_캡처가_있다(self):
        images = re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", (ROOT / "REPORT.md").read_text(encoding="utf-8"))
        self.assertTrue(images, "REPORT.md 에 화면 캡처를 넣으세요")
        files = committed()
        self.assertEqual([p for p in images if not p.startswith("http") and p not in files], [], "커밋되지 않은 그림")


if __name__ == "__main__":
    unittest.main()
