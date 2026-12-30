"""6단계: 데모 화면. 연습 모드로 버튼을 눌러 오류 없이 나오는지 본다. 보기 좋은지는 직접 열어 확인한다."""
import unittest

from streamlit.testing.v1 import AppTest

from config import CFG, ROOT


class Phase6(unittest.TestCase):
    def test_1_버튼을_누르면_워커마다_지시와_결과가_보인다(self):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
        self.assertFalse(at.exception)
        if at.button(key="go").disabled:   # 저장된 입력이 비어 있을 때
            at.text_area[0].set_value("연습 입력").run()
        at.button(key="go").click().run()
        self.assertFalse(at.exception)
        self.assertFalse(at.error)
        text = " ".join(m.value for m in at.markdown)
        self.assertGreaterEqual(text.count("받은 지시"), CFG.MAX_TASKS)
        self.assertGreaterEqual(text.count("돌려준 결과"), CFG.MAX_TASKS)

    def test_2_시간_막대가_0초에서_시작한다(self):
        import app
        out = {"records": [{"idx": 0, "title": "가", "attempt": 1, "started": 101.0, "ended": 104.0, "tokens": 5},
                           {"idx": 0, "title": "가", "attempt": 2, "started": 105.0, "ended": 106.5, "tokens": 5}],
               "usage": [{"node": "기획", "started": 100.0, "ended": 101.0, "tokens": 5}]}
        rows = {(r["이름"], r["구분"]): (r["시작"], r["끝"]) for r in app.time_rows(out)}
        self.assertEqual(rows, {("1. 가", "워커 (처음)"): (1.0, 4.0), ("1. 가", "워커 (다시 맡음)"): (5.0, 6.5),
                                ("코디네이터: 기획", "코디네이터"): (0.0, 1.0)})
        self.assertEqual(app.time_rows({"records": [], "usage": []}), [])


if __name__ == "__main__":
    unittest.main()
