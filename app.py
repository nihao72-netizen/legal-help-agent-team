"""데모 화면. 실행: python -m streamlit run app.py
최종 결과 옆에 코디네이터가 나눈 과제, 워커마다 받은 지시와 돌려준 결과, 다시 맡긴 일, 시간 막대를 보여 준다."""
import json
import time

import altair as alt
import pandas as pd
import streamlit as st

import config
from config import CFG, ROOT, topic
from run import save
from state import latest

st.set_page_config(page_title="에이전트 팀 데모", layout="wide")
T = topic()
DARK = getattr(getattr(st.context, "theme", None), "type", "light") == "dark"
KINDS = {"워커 (처음)": "#338ced" if DARK else "#257de0", "워커 (다시 맡음)": "#e76624" if DARK else "#f47230",
         "코디네이터": "#00a888" if DARK else "#00b894"}


def time_rows(out: dict) -> list:
    """시간 막대에 그릴 줄. [{"이름", "구분", "시작", "끝", "토큰"}, ...] 시작과 끝은 실행을 시작한 뒤 지난 초"""
    jobs = [(f"{r['idx'] + 1}. {r['title']}", "워커 (처음)" if r["attempt"] == 1 else "워커 (다시 맡음)", r) for r in out["records"]]
    jobs += [(f"코디네이터: {u['node']}", "코디네이터", u) for u in out["usage"]]
    if not jobs:
        return []
    # 모두 같은 0초에서 재야 동시에 일한 워커의 막대가 겹쳐 보인다
    t0 = min(x["started"] for _, _, x in jobs)
    return [{"이름": name, "구분": kind, "시작": round(x["started"] - t0, 2), "끝": round(x["ended"] - t0, 2),
             "토큰": x["tokens"]} for name, kind, x in jobs]


def time_chart(rows: list):
    order = list(dict.fromkeys(r["이름"] for r in sorted(rows, key=lambda r: r["시작"])))
    return alt.Chart(pd.DataFrame(rows)).mark_bar(height=14, cornerRadius=4, minBandSize=3).encode(
        x=alt.X("시작:Q", title="실행을 시작한 뒤 지난 시간(초)"), x2="끝:Q",
        y=alt.Y("이름:N", sort=order, title=None, axis=alt.Axis(labelLimit=260)),
        color=alt.Color("구분:N", title=None, scale=alt.Scale(domain=list(KINDS), range=list(KINDS.values())),
                        legend=alt.Legend(orient="top")),
        tooltip=["이름", "구분", "시작", "끝", "토큰"]).properties(height=alt.Step(30))


def show(out: dict, seconds: float, mock: bool) -> None:
    if mock:
        st.warning("연습 모드 결과입니다. 내용은 모두 지어낸 예시입니다.")
    records, retried = out["records"], [r for r in out["records"] if r["attempt"] > 1]
    failed = [r for r in records if r["error"]]
    for col, (name, value) in zip(st.columns(5), {
            "나눈 과제": f"{len(out['tasks'])}개", "다시 맡긴 일": f"{len(retried)}번", "실패한 실행": f"{len(failed)}번",
            "토큰": f"{sum(x['tokens'] for x in records + out['usage']):,}", "걸린 시간": f"{seconds:.1f}초"}.items()):
        col.metric(name, value)
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("최종 결과")
        with st.container(border=True):
            st.markdown(out["report"])
    with right:
        st.subheader("코디네이터가 나눈 과제")
        for i, t in enumerate(out["tasks"], 1):
            st.markdown(f"**{i}. {t['title']}**  \n{t['brief']}")
        st.subheader("시간 막대")
        st.caption("막대가 겹치면 동시에 일한 것입니다. 겹친 구간은 가장 긴 막대만큼 걸립니다.")
        rows = time_rows(out)
        if rows:
            st.altair_chart(time_chart(rows), width="stretch")
            with st.expander("표로 보기"):
                st.dataframe(rows, hide_index=True)
    st.subheader("워커마다 받은 지시와 돌려준 결과")
    used = latest(records)
    for r in sorted(records, key=lambda r: (r["idx"], r["attempt"])):
        state = "실패" if r["error"] else "종합에 씀" if used[r["idx"]]["attempt"] == r["attempt"] else "다시 맡겨 대체됨"
        again = "" if r["attempt"] == 1 else f" · {r['attempt']}번째 (다시 맡음)"
        with st.expander(f"{r['idx'] + 1}. {r['title']}{again} · {state} · 도구 {sum(r['calls'].values())}번 · "
                         f"{r['tokens']:,}토큰 · {r['ended'] - r['started']:.1f}초", expanded=bool(r["error"])):
            if r["feedback"]:
                st.info("다시 맡긴 이유: " + " / ".join(r["feedback"]))
            if r["error"]:
                st.error(r["error"])
            a, b = st.columns(2)
            a.markdown("**받은 지시**")
            a.code(r["message"], language=None, wrap_lines=True)
            b.markdown("**돌려준 결과**")
            b.json(r["result"] or {})
            if r["tool_log"]:
                st.markdown("**도구 사용**")
                st.dataframe([{"도구": c["tool"], "입력": json.dumps(c["args"], ensure_ascii=False)} for c in r["tool_log"]],
                             hide_index=True)


def run_page() -> None:
    with st.sidebar:
        mode = st.radio("실행 방식", ["연습 모드 (무료)", "실제 API (비용 발생)"], key="mode")
        saved = [x for x in config.load_inputs() if x["text"]]
        names = [x["title"] for x in saved] + ["직접 입력"]
        choice = st.selectbox("입력", names, key="choice")
        base = next((x for x in saved if x["title"] == choice), {"id": "custom", "title": "", "text": "", "params": {}})
        text = st.text_area(T.INPUT_LABEL, base["text"], height=200, key=f"text-{base['id']}")
        params = {k: st.number_input(label, value=base["params"].get(k, default), key=f"{k}-{base['id']}")
                  for k, (label, default) in T.PARAMS.items()}
        inp = {**base, "text": text, "params": {**base["params"], **params}}
        mock, ready = mode.startswith("연습"), True
        if not mock:
            need = config.estimate(inp)
            st.caption(f"예상 최대 사용량: 검색 {need['search']}번, LLM 호출 약 {need['llm']}번")
            missing = config.missing_keys(need)
            if missing:
                st.error(f"키가 없습니다: {', '.join(missing)}. .env 에 넣으세요.")
            ready = st.checkbox("비용이 드는 것을 확인했습니다", key="ok") and not missing
        go = st.button("팀 실행", type="primary", disabled=not (ready and text.strip()), key="go")
    if go:
        from graph import build_graph, initial
        config.use_mock(mock)
        t0, out = time.time(), None
        try:
            with st.status("팀이 일하는 중", expanded=True) as box:
                for kind, chunk in build_graph().stream(initial(inp), stream_mode=["updates", "values"]):
                    if kind == "values":
                        out = chunk
                    else:
                        for change in chunk.values():
                            box.write("\n\n".join(change.get("log", [])))
                box.update(label="끝났습니다", state="complete", expanded=False)
        except Exception as e:   # 기획이나 종합이 실패한 경우. 워커의 실패는 graph.py 가 처리한다
            st.error(f"실행하지 못했습니다. {type(e).__name__}: {e}")
            return
        finally:
            config.use_mock(False)
        seconds = time.time() - t0
        save(inp, out, seconds, mock)
        st.session_state["last"] = (out, seconds, mock)
    if "last" in st.session_state:
        show(*st.session_state["last"])
    elif not go:
        st.info("왼쪽에서 입력을 고르고 ‘팀 실행’을 누르세요.")


def saved_page() -> None:
    files = sorted((ROOT / "output" / "runs").glob("*-team.json"), reverse=True)
    if not files:
        st.info("아직 실제 API로 실행한 기록이 없습니다.")
        return
    path = st.selectbox("실행 기록", files, format_func=lambda p: p.stem)
    out = json.loads(path.read_text(encoding="utf-8"))
    show(out, out["seconds"], out["mock"])


def compare_page() -> None:
    from compare import averages
    path = ROOT / "output" / "compare.json"
    if not path.exists():
        st.info("아직 비교한 결과가 없습니다. 터미널에서 python compare.py 를 실행하세요.")
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    st.caption(f"실행 {len(data)}번의 입력별 평균입니다. 숫자만으로는 내용이 좋은지 알 수 없어 두 결과물을 직접 읽어야 합니다.")
    st.dataframe([{"입력": i, "지표": n, "팀": a, "단일": b, "고른 이유": T.METRIC_WHY.get(n, "")}
                  for i, n, a, b in averages(data)], hide_index=True)


st.title(f"{T.NAME} 에이전트 팀")
for tab, page in zip(st.tabs(["실행", "저장된 실행 보기", "단일 에이전트와 비교"]), [run_page, saved_page, compare_page]):
    with tab:
        page()
