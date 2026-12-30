"""진행 기록과 대시보드 도구. 표준 라이브러리만 쓴다.

  python scripts/tracker.py start 가이드.md    기본 파일을 꺼내고 대시보드를 만든다 (처음 한 번)
  python scripts/tracker.py status            지금 단계, 남은 일, 열린 질문을 본다 (세션을 이어 갈 때)
  python scripts/tracker.py apply 변경.json    기록을 추가하고 대시보드를 다시 만든다
  python scripts/tracker.py extract 1         Phase 1 실습 파일을 꺼낸다 (승인된 단계만)
  python scripts/tracker.py test 1            Phase 1 테스트를 실제로 돌리고 결과를 기록한다
  python scripts/tracker.py answer 1          Phase 1 정답을 본다 (학습자가 시도한 뒤에만)
  python scripts/tracker.py check | build     상태 파일 검사 | 대시보드 다시 만들기
"""
import copy
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "docs" / "team_state.json"
HTML = ROOT / "docs" / "dashboard.html"
LOGS = {"changelog": "C", "test_results": "T", "notes": "N", "learning_log": "L"}   # 추가만 되는 기록
TABLES = {"phases": "id", "files": "path", "blockers": "id", "next_questions": "id"}
REQUIRED = {
    "changelog": ["id", "timestamp", "phase", "interview_qa", "reason", "before", "after", "diff_summary",
                  "affected_files", "status"],
    "test_results": ["id", "timestamp", "phase", "command", "mode", "result", "limitations"],
    "learning_log": ["id", "timestamp", "phase", "concept", "question", "answer", "confusion", "review_later"],
    "notes": ["id", "timestamp", "phase", "choice", "reason"],
    "phases": ["id", "title", "status", "goals", "checklist"],
    "files": ["path", "role", "status", "phase"],
    "blockers": ["id", "text", "status"],
    "next_questions": ["id", "phase", "question", "recommendation", "reason", "status"],
}
CHOICES = {
    ("phases", "status"): {"pending", "in_progress", "done", "skipped"},
    ("files", "status"): {"planned", "in_progress", "done"},
    ("blockers", "status"): {"open", "resolved"},
    ("next_questions", "status"): {"open", "answered", "later"},
    ("test_results", "mode"): {"mock", "live", "check"},
    ("test_results", "result"): {"success", "failure", "not_run"},
}
BLOCK = re.compile(r"^<!-- (file|answer): (\S+) phase=(\d+) -->\n~~~~\w*\n(.*?)^~~~~$", re.S | re.M)


class Problem(Exception):
    """기록 규칙에 어긋난 요청"""


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load() -> dict:
    if not STATE.exists():
        raise Problem("상태 파일이 없습니다. 먼저 start 를 실행하세요.")
    return json.loads(STATE.read_text(encoding="utf-8"))


def find(items: list, key: str, value: str) -> dict | None:
    return next((x for x in items if x.get(key) == value), None)


def validate(s: dict) -> None:
    errors = [f"필수 항목 없음: {k}" for k in ("project", "design", "grading", "architecture", "config",
                                        "config_defaults", "concepts", "glossary", *REQUIRED) if k not in s]
    if errors:
        raise Problem("\n".join(errors))
    for table, keys in REQUIRED.items():
        for n, row in enumerate(s[table]):
            name = row.get("id") or row.get("path") or n
            errors += [f"{table}[{name}] 에 {k} 가 없습니다" for k in keys if k not in row]
            errors += [f"{table}[{name}].{f} 값은 {sorted(ok)} 중 하나여야 합니다"
                       for (t, f), ok in CHOICES.items() if t == table and f in row and row[f] not in ok]
        ids = [r.get(TABLES.get(table, "id")) for r in s[table]]
        errors += [f"{table} 에 같은 이름이 두 번 있습니다: {i}" for i in {i for i in ids if ids.count(i) > 1}]
    node_ids = {n["id"] for n in s["architecture"]["nodes"]}
    errors += [f"연결선이 없는 노드를 가리킵니다: {e['from']} -> {e['to']}" for e in s["architecture"]["edges"]
               if not {e["from"], e["to"]} <= node_ids]
    phase_ids = {p["id"] for p in s["phases"]}
    errors += [f"{t}[{r['id']}] 가 없는 단계를 가리킵니다: {r['phase']}" for t in LOGS for r in s[t]
               if r.get("phase") not in phase_ids]
    if errors:
        raise Problem("\n".join(errors))


def check_gate(old: dict, new: dict) -> None:
    """단계를 건너뛰거나, 확인하지 않은 단계를 완료로 적는 일을 막는다."""
    for n, p in enumerate(new["phases"]):
        before = find(old["phases"], "id", p["id"])
        if before and before["status"] == p["status"]:
            continue
        if p["status"] == "skipped" and not p.get("optional"):
            raise Problem(f"{p['id']} 는 선택 단계가 아니라 건너뛸 수 없습니다")
        if p["status"] == "in_progress":
            waiting = [q["id"] for q in new["phases"][:n] if q["status"] not in ("done", "skipped")]
            if waiting:
                raise Problem(f"{p['id']} 를 시작하려면 먼저 끝내야 합니다: {', '.join(waiting)}")
            if n and "승인" not in p.get("approval", ""):
                raise Problem(f"{p['id']} 시작에는 사용자의 승인 문장이 필요합니다 (approval 에 그대로 적기)")
        if p["status"] == "done":
            left = [c["text"] for c in p["checklist"] if not c["done"]]
            if left:
                raise Problem(f"{p['id']} 에 남은 일이 있습니다:\n- " + "\n- ".join(left))
            asks = [q["id"] for q in new["next_questions"] if q["phase"] == p["id"] and q["status"] == "open"]
            if asks:
                raise Problem(f"{p['id']} 에 답하지 않은 질문이 있습니다: {', '.join(asks)} (미루려면 later 로)")
            if p.get("needs_note") and not any(r["phase"] == p["id"] for r in new["notes"]):
                raise Problem(f"{p['id']} 에서 고른 방법과 이유(notes)가 없습니다. REPORT.md 의 재료가 됩니다")
            if n and not any(r["phase"] == p["id"] for r in new["learning_log"]):
                raise Problem(f"{p['id']} 의 학습 기록(learning_log)이 없습니다")


def save(s: dict, added: list) -> None:
    s["meta"] = {"updated_at": now(), "last_added": added}
    validate(s)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE)
    build(s)


def build(s: dict) -> None:
    data = json.dumps(s, ensure_ascii=False).replace("<", "\\u003c")
    HTML.write_text(PAGE.replace("__DATA__", data), encoding="utf-8")


def append(s: dict, table: str, row: dict) -> str:
    row = {**row, "id": f"{LOGS[table]}{len(s[table]) + 1:03d}", "timestamp": now()}
    s[table].append(row)
    return row["id"]


def set_design(design: dict, value: dict) -> None:
    """{"sentence": 글, "screening": {"S1": {"answer", "evidence"}}, "division": {"split": 글}}"""
    for key, new in value.items():
        if key == "sentence":
            design[key] = new
            continue
        if key not in ("screening", "division"):
            raise Problem(f"design 에 없는 항목: {key}")
        for rid, cell in new.items():
            row = find(design[key], "id", rid)
            if not row:
                raise Problem(f"design.{key} 에 없는 줄: {rid}. 가능한 이름: {', '.join(r['id'] for r in design[key])}")
            row.update(cell if key == "screening" else {"value": cell})


def rewritten(old: dict, new: dict) -> bool:
    """이미 채운 설계를 다른 내용으로 바꾸었는지. 빈칸을 처음 채우는 것은 변경이 아니다."""
    def cells(d):
        yield d["sentence"]
        for r in d["screening"]:
            yield from (r["answer"], r["evidence"])
        yield from (r["value"] for r in d["division"])
    return any(a and a != b for a, b in zip(cells(old), cells(new)))


def apply(patch: dict) -> list:
    old = load()
    s = copy.deepcopy(old)
    unknown = set(patch) - {"append", "upsert", "check", "set"}
    if unknown:
        raise Problem(f"모르는 항목: {', '.join(unknown)}. append, upsert, check, set 만 쓸 수 있습니다")
    added = []
    for table, rows in patch.get("append", {}).items():
        if table not in LOGS:
            raise Problem(f"append 는 {', '.join(LOGS)} 에만 쓸 수 있습니다")
        for row in rows:
            if table == "test_results" and row.get("mode") != "live":
                raise Problem("실제 API 가 아닌 테스트 결과는 직접 적지 않습니다. test 명령을 실행하세요")
            if table == "changelog":
                row = {"status": "applied", "interview_qa": None, "affected_files": [], "affected_nodes": [], **row}
                empty = [k for k in ("reason", "before", "after", "diff_summary") if not row.get(k)]
                if empty:
                    raise Problem(f"변경 이력에 비어 있는 항목: {', '.join(empty)}")
            added.append(append(s, table, row))
    for table, rows in patch.get("upsert", {}).items():
        target, key = (s["architecture"][table], "id") if table == "nodes" else (s.get(table), TABLES.get(table))
        if key is None:
            raise Problem(f"{table} 는 고칠 수 없습니다. 이력은 append 로 추가만 합니다")
        for row in rows:
            if table == "phases" and "checklist" in row:
                raise Problem("체크리스트 완료는 check 로 표시하세요")
            found = find(target, key, row.get(key))
            if found:
                found.update(row)
            else:
                target.append(row)
    items = {c["id"]: c for p in s["phases"] for c in p["checklist"]}
    for cid in patch.get("check", []):
        if cid not in items:
            raise Problem(f"없는 체크 항목: {cid}")
        if items[cid].get("auto"):
            raise Problem(f"{cid} 는 test 명령이 통과하면 자동으로 표시됩니다")
        items[cid]["done"] = True
    for key, value in patch.get("set", {}).items():
        if key in ("config", "project"):
            s[key].update(value)
        elif key == "design":
            set_design(s["design"], value)
        elif key == "edges":
            s["architecture"]["edges"] = value
        else:
            raise Problem(f"set 은 config, project, design, edges 에만 쓸 수 있습니다: {key}")
    for q in s["next_questions"]:
        if q["status"] == "answered" and not q.get("answer"):
            raise Problem(f"{q['id']} 를 답변 완료로 바꾸려면 answer 가 필요합니다")
    changed = s["config"] != old["config"] or s["architecture"] != old["architecture"]
    if (changed or rewritten(old["design"], s["design"])) and not patch.get("append", {}).get("changelog"):
        raise Problem("설정, 구조, 이미 정한 설계를 바꿀 때는 같은 요청에 changelog 를 함께 추가해야 합니다")
    validate(s)
    check_gate(old, s)
    save(s, added)
    return added


def blocks(guide: Path, kind: str, phase: int) -> list:
    text = guide.read_text(encoding="utf-8").replace("\r\n", "\n")
    return [(path, body) for k, path, n, body in BLOCK.findall(text) if k == kind and int(n) == phase]


def write_new(guide: Path, phase: int) -> list:
    """이미 있는 파일은 절대 덮어쓰지 않는다."""
    made = []
    for path, body in blocks(guide, "file", phase):
        target = ROOT / path
        if target.exists():
            print(f"건너뜀 (이미 있음): {path}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8", newline="\n")
        print(f"만듦: {path}")
        made.append(path)
    return made


def guide_path(s: dict) -> Path:
    path = ROOT / s["project"]["guide"]
    if not path.exists():
        raise Problem(f"가이드 파일이 없습니다: {path}")
    return path


def phase_of(s: dict, number: str) -> dict:
    p = find(s["phases"], "id", f"P{number}")
    if not p:
        raise Problem(f"없는 단계: {number}")
    return p


def cmd_start(guide: str) -> None:
    path = Path(guide).resolve()
    if STATE.exists():
        raise Problem("이미 시작한 프로젝트입니다. status 로 이어서 진행하세요.")
    if ROOT not in path.parents:   # 다른 폴더에 있는 가이드는 프로젝트 안으로 복사한다
        inside = ROOT / path.name
        if inside.exists():
            raise Problem(f"같은 이름의 파일이 이미 있습니다: {inside}")
        inside.write_bytes(path.read_bytes())
        path = inside
    write_new(path, 0)
    s = load()
    s["project"]["guide"] = path.relative_to(ROOT).as_posix()
    s["project"]["started_at"] = now()
    save(s, [])
    print(f"대시보드: {HTML}")


def cmd_extract(number: str) -> None:
    s = load()
    if phase_of(s, number)["status"] != "in_progress":
        raise Problem(f"P{number} 는 아직 시작 승인을 받지 않았습니다")
    write_new(guide_path(s), int(number))
    for f in s["files"]:
        if f["phase"] == f"P{number}" and f["status"] == "planned" and (ROOT / f["path"]).exists():
            f["status"] = "in_progress"
    save(s, [])


def cmd_test(number: str) -> int:
    s = load()
    p = phase_of(s, number)
    command = f"python -m unittest tests.test_phase{number}"
    if not (ROOT / "tests" / f"test_phase{number}.py").exists():
        raise Problem(f"tests/test_phase{number}.py 가 없습니다. 먼저 extract {number} 를 실행하세요")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, *command.split()[1:]], cwd=ROOT, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    ok = r.returncode == 0
    print(r.stderr)
    form = number in ("1", "2", "7")   # 코드가 아니라 문서와 제출물의 형식을 보는 단계
    tail = (r.stderr.strip().splitlines() or ["출력 없음"])[-1]
    added = append(s, "test_results", {
        "phase": p["id"], "command": command, "mode": "check" if form else "mock", "result": "success" if ok else "failure",
        "summary": tail, "limitations": "빠진 것이 없는지만 확인했다. 내용이 좋은지는 사람이 판단한다." if form else
        "가짜 모델과 가짜 검색으로 확인했다. 실제 결과의 품질은 알 수 없다."})
    for c in p["checklist"]:
        if c.get("auto") == "test":
            c["done"] = ok
    if ok:
        for f in s["files"]:
            if f["phase"] == p["id"] and (ROOT / f["path"]).exists():
                f["status"] = "done"
    save(s, [added])
    return r.returncode


def cmd_status() -> None:
    s = load()
    now_phase = next((p for p in s["phases"] if p["status"] == "in_progress"), None)
    waiting = next((p for p in s["phases"] if p["status"] == "pending"), None)
    if now_phase:
        print(f"지금 단계: {now_phase['id']} {now_phase['title']}")
        print("\n".join(f"  [{'x' if c['done'] else ' '}] {c['id']} {c['text']}" for c in now_phase["checklist"]))
    elif waiting:
        print(f"승인 대기: {waiting['id']} {waiting['title']}")
    else:
        print("모든 단계가 끝났습니다.")
    print(f"학습 방식: {s['project'].get('learning_mode') or '아직 정하지 않음'}")
    print(f"주제: {s['design']['sentence'] or '아직 정하지 않음'}")
    current = (now_phase or waiting or s["phases"][-1])["id"]
    for q in s["next_questions"]:
        if q["status"] == "open" and q["phase"] <= current:
            print(f"열린 질문 {q['id']}: {q['question']} (추천: {q['recommendation']})")
    for b in s["blockers"]:
        if b["status"] == "open":
            print(f"막힌 점 {b['id']}: {b['text']}")
    for c in s["changelog"][-3:]:
        print(f"최근 변경 {c['id']}: {c['diff_summary']}")


PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>코디네이터와 워커 에이전트 팀 - 진행판</title>
<style>
:root{--bg:#f4f5f7;--card:#fff;--ink:#191919;--sub:#5c6066;--line:#dcdfe4;--accent:#1f6fc9;--soft:#e8f0fb;
--good:#006c10;--goodbg:#e3f4e5;--warn:#7a5200;--warnbg:#fdf0d2;--bad:#b32526;--badbg:#fbe6e6;--old:#f7ecec;--new:#e8f4ea}
@media(prefers-color-scheme:dark){:root{--bg:#121314;--card:#191919;--ink:#efefef;--sub:#a5a8ad;--line:#35383d;--accent:#6aaef5;--soft:#1c2b3d;
--good:#53c556;--goodbg:#16301a;--warn:#fbc55a;--warnbg:#382b0e;--bad:#f08a8a;--badbg:#3a1b1b;--old:#2f2020;--new:#1a2c1e}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.65 Pretendard,"Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere}
main,header>div{max-width:1080px;margin:0 auto;padding:0 20px}
header{background:var(--card);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
header>div{padding-top:14px}
h1{font-size:20px;margin:0}h2{font-size:20px;margin:32px 0 12px}h3{font-size:16px;margin:0 0 6px}p{margin:0 0 8px}
.top{display:flex;flex-wrap:wrap;gap:4px 20px;align-items:baseline;justify-content:space-between}
.sub{color:var(--sub);font-size:14px}
nav{display:flex;gap:4px;overflow-x:auto;margin-top:8px}
nav button{border:0;background:none;color:var(--sub);font:inherit;padding:8px 12px;border-bottom:3px solid transparent;cursor:pointer;white-space:nowrap}
nav button[aria-selected=true]{color:var(--ink);font-weight:700;border-color:var(--accent)}
button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible,.node:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin-bottom:12px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:12px}.grid .card{margin:0}
.ask{border:2px solid var(--accent)}.ask b{font-size:18px}
.tag{display:inline-block;font-size:13px;padding:1px 9px;border-radius:99px;background:var(--bg);color:var(--sub);border:1px solid var(--line);white-space:nowrap}
.tag.good{background:var(--goodbg);color:var(--good);border-color:transparent}.tag.warn{background:var(--warnbg);color:var(--warn);border-color:transparent}
.tag.bad{background:var(--badbg);color:var(--bad);border-color:transparent}.tag.info{background:var(--soft);color:var(--accent);border-color:transparent}
.bar{height:8px;border-radius:4px;background:var(--line);overflow:hidden;margin:8px 0}.bar i{display:block;height:100%;background:var(--accent);border-radius:4px}
ul{margin:4px 0 8px;padding-left:20px}ul.check{list-style:none;padding:0}ul.check li{padding-left:26px;position:relative}
ul.check li::before{content:"○";position:absolute;left:4px;color:var(--sub)}ul.check li.on::before{content:"✓";color:var(--good);font-weight:700}
.scroll{overflow-x:auto}svg{display:block;min-width:900px;width:100%}
.node{cursor:pointer}.node rect{fill:var(--card);stroke:var(--sub);stroke-width:1.5}.node.on rect{stroke:var(--accent);stroke-width:3}
.node.done rect{stroke:var(--good)}.node.now rect{stroke:var(--accent);fill:var(--soft)}.node.on rect{stroke-width:3.5}
svg text{fill:var(--ink);font-size:15px;text-anchor:middle}svg .s{fill:var(--sub);font-size:12.5px}svg .c{fill:var(--warn);font-size:12.5px;font-weight:700}
.edge{fill:none;stroke:var(--sub);stroke-width:1.5}
table{border-collapse:collapse;width:100%;font-size:15px}th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--sub);font-weight:600;font-size:14px}
td code,td .tag{white-space:nowrap}td.nw{white-space:nowrap}
code{font-family:Consolas,Menlo,monospace;font-size:.92em}
.ba{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:8px;margin:8px 0}.ba div{padding:10px 12px;border-radius:8px;white-space:pre-wrap}
.ba .o{background:var(--old)}.ba .n{background:var(--new)}.ba small{display:block;color:var(--sub)}
.filters{display:flex;flex-wrap:wrap;gap:8px 16px;margin-bottom:12px;align-items:center}select{font:inherit;padding:5px 8px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
summary{cursor:pointer;font-weight:600}details+details{margin-top:8px}.head{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:6px}
dl{margin:0}dt{font-weight:700;margin-top:10px}dd{margin:0;color:var(--sub)}.empty{color:var(--sub)}
.road{display:grid;grid-template-columns:repeat(9,minmax(98px,1fr));overflow-x:auto;padding:4px 0}
.road button{border:0;background:none;color:inherit;font:inherit;font-size:14px;line-height:1.4;padding:4px 6px;cursor:pointer;position:relative;display:flex;flex-direction:column;align-items:center;gap:4px;border-radius:8px}
.road button+button::before{content:"";position:absolute;top:31px;right:calc(50% + 31px);width:calc(100% - 62px);height:3px;background:var(--line)}
.road button.reach::before{background:var(--good)}
.ring{--c:var(--accent);width:54px;height:54px;border-radius:50%;display:grid;place-items:center;font-weight:700;background:radial-gradient(var(--card) 60%,transparent 62%),conic-gradient(var(--c) var(--p),var(--line) 0)}
.done .ring{--c:var(--good);color:var(--good)}.now .ring{color:var(--accent);background:radial-gradient(var(--soft) 60%,transparent 62%),conic-gradient(var(--c) var(--p),var(--line) 0)}
.simctl{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin-bottom:12px}
.btn{font:inherit;padding:5px 14px;border-radius:7px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}.btn.main{background:var(--soft);border-color:var(--accent);font-weight:700}.btn:disabled{opacity:.5;cursor:default}
.scene{display:grid;grid-template-columns:1fr 1.5fr 1.5fr 1fr 1fr;gap:10px}@media(max-width:760px){.scene{grid-template-columns:1fr}}
.spot{border:1.5px dashed var(--line);border-radius:10px;padding:10px;min-height:104px;font-size:14px}.spot.live{border:2px solid var(--accent);background:var(--soft)}.spot.past{border:1.5px solid var(--good)}.spot.err{border:2px solid var(--bad);background:var(--badbg)}
.chip{display:block;margin-top:6px;padding:4px 8px;border-radius:6px;border:1px solid var(--line);background:var(--card);line-height:1.4}
.pop{animation:pop .45s ease-out both}@keyframes pop{from{opacity:0;transform:translateX(-14px)}}@media(prefers-reduced-motion:reduce){.pop{animation:none}}
.mv .box rect{fill:var(--card);stroke:var(--line);stroke-width:1.5;transition:stroke .3s,fill .3s}.mv .box.past rect{stroke:var(--good)}.mv .box.live>rect{stroke:var(--accent);stroke-width:3;fill:var(--soft)}
.mv .wire{fill:none;stroke:var(--line);stroke-width:2}.mv .wire.live{stroke:var(--accent);stroke-width:3;stroke-dasharray:7 7;animation:flow .8s linear infinite}@keyframes flow{to{stroke-dashoffset:-14}}
.mv .slip{fill:var(--accent);stroke:var(--card);stroke-width:2}.mv .paper{fill:var(--card);stroke:var(--accent)}.mv .chipok{fill:var(--goodbg);stroke:var(--good)}.mv .chipbad{fill:var(--badbg);stroke:var(--bad)}
.mv .in{animation:pop .5s ease-out both}.dots{display:flex;gap:6px;flex-wrap:wrap}.dots button{width:32px;height:32px;border-radius:50%;border:1px solid var(--line);background:var(--card);color:var(--ink);font:inherit;font-size:14px;cursor:pointer}
.dots button[aria-current=step]{background:var(--soft);border:2px solid var(--accent);font-weight:700}.lead{font-size:18px;font-weight:700;margin:12px 0 4px}
@media(prefers-reduced-motion:reduce){.mv .in,.mv .wire.live{animation:none}}
.simlog{margin:0;padding:10px 12px;border-radius:8px;background:var(--bg);font:14px/1.6 Consolas,"Malgun Gothic",monospace;white-space:pre-wrap;min-height:44px}
main{padding-bottom:60px}[hidden]{display:none!important}
</style>
</head>
<body>
<header><div>
<div class="top"><h1>코디네이터와 워커 에이전트 팀 만들기</h1><label class="sub"><input type="checkbox" id="auto"> 10초마다 새 내용 확인 · 마지막 갱신 <span id="time"></span></label></div>
<nav role="tablist" id="tabs"></nav>
</div></header>
<main id="main"></main>
<script id="data" type="application/json">__DATA__</script>
<script>
"use strict";
const S=JSON.parse(document.getElementById("data").textContent);
const store={get(k){try{return sessionStorage.getItem(k)}catch(e){return null}},set(k,v){try{sessionStorage.setItem(k,v)}catch(e){}}};
// 화면 요소를 만드는 함수. 글은 항상 텍스트로만 넣는다.
function h(tag,attrs,...kids){
  const svg=["svg","g","rect","text","path","defs","marker","title","circle","animateMotion"].includes(tag);
  const e=svg?document.createElementNS("http://www.w3.org/2000/svg",tag):document.createElement(tag);
  for(const[k,v]of Object.entries(attrs||{})){if(k.startsWith("on"))e.addEventListener(k.slice(2),v);else if(v!==null&&v!==undefined&&v!==false)e.setAttribute(k,v===true?"":v)}
  e.append(...kids.flat(9).filter(x=>x!==null&&x!==undefined&&x!==false));return e}
const PH={pending:["대기",""],in_progress:["진행 중","info"],done:["완료","good"],skipped:["건너뜀",""]};
const FS={planned:["예정",""],in_progress:["작성 중","info"],done:["완료","good"]};
const RS={success:["성공","good"],failure:["실패","bad"],not_run:["실행 안 함","warn"]};
const tag=([t,c])=>h("span",{class:"tag "+c},t);
const phase=id=>S.phases.find(p=>p.id===id)||{title:"",status:"pending",checklist:[]};
const pname=id=>({P0:"준비",P7:"제출",P8:"선택"})[id]||id.replace("P","")+"단계";
const pct=p=>p.status==="skipped"?0:p.checklist.length?Math.round(100*p.checklist.filter(c=>c.done).length/p.checklist.length):0;
const when=t=>t?t.replace("T"," ").slice(0,16):"";
const isNew=id=>(S.meta&&S.meta.last_added||[]).includes(id);
const list=(a,empty)=>a&&a.length?h("ul",{},a.map(x=>h("li",{},x))):h("p",{class:"empty"},empty||"없음");
const changesOf=id=>S.changelog.filter(c=>(c.affected_nodes||[]).includes(id));
// 설명에 나오는 설정 이름을 지금 값으로 바꾼다
const fill=a=>a.map(t=>t.replace(/[A-Z]+(_[A-Z]+)+/g,k=>S.config[k]??k));
const val=v=>typeof v==="string"&&S.config[v]!==undefined?S.config[v]:v;

function change(c){return h("div",{class:"card"},
  h("div",{class:"head"},h("b",{},c.diff_summary),isNew(c.id)&&tag(["방금 바뀜","warn"]),tag([pname(c.phase),"info"]),h("span",{class:"sub"},`${c.id} · ${when(c.timestamp)}`)),
  c.interview_qa&&h("p",{class:"sub"},`질문: ${c.interview_qa.question}`,h("br"),`내 답변: ${c.interview_qa.answer}`),
  h("div",{class:"ba"},h("div",{class:"o"},h("small",{},"이전"),c.before),h("div",{class:"n"},h("small",{},"이후"),c.after)),
  h("p",{},`바꾼 이유: ${c.reason}`),
  c.affected_files.length>0&&h("p",{class:"sub"},"영향받는 파일: ",c.affected_files.join(", ")))}

function question(q,big){return h("div",{class:"card"+(big?" ask":"")},
  big&&h("p",{class:"sub"},"지금 답할 질문"),h(big?"b":"h3",{},q.question),
  q.options&&list(q.options),
  h("p",{},h("strong",{},"추천: "),q.recommendation),h("p",{class:"sub"},q.reason),
  q.answer&&h("p",{},h("strong",{},"내 답변: "),q.answer))}

const nowPhase=S.phases.find(p=>p.status==="in_progress"),nextPhase=S.phases.find(p=>p.status==="pending");
const current=nowPhase||nextPhase||S.phases[S.phases.length-1];
const openQs=S.next_questions.filter(q=>q.status==="open");
const askNow=openQs.find(q=>q.phase<=current.id);

function viewNow(){
  const must=S.phases.filter(p=>!p.optional),done=must.filter(p=>p.status==="done").length,todo=nowPhase&&nowPhase.checklist.find(c=>!c.done);
  const blocks=S.blockers.filter(b=>b.status==="open"),last=S.changelog[S.changelog.length-1];
  return[h("h2",{},nowPhase?`${pname(nowPhase.id)}: ${nowPhase.title}`:nextPhase?`${pname(nextPhase.id)} 시작 승인을 기다리는 중`:"모든 단계를 마쳤습니다"),
  h("div",{class:"card"},h("p",{},`필수 ${must.length}단계 중 ${done}단계 완료`),h("div",{class:"bar",role:"progressbar","aria-valuenow":done,"aria-valuemax":must.length,"aria-label":"전체 진행"},h("i",{style:`width:${100*done/must.length}%`})),
    todo&&h("p",{},h("strong",{},"다음에 채울 완료 기준: "),todo.text),!nowPhase&&nextPhase&&h("p",{},"시작하려면 에이전트에게 “다음 단계 승인”이라고 말하세요.")),
  askNow&&question(askNow,true),
  h("h2",{},"막힌 점"),blocks.length?blocks.map(b=>h("div",{class:"card"},tag(["해결 필요","bad"])," ",b.text)):h("p",{class:"empty"},"지금은 막힌 점이 없습니다."),
  h("h2",{},"가장 최근에 바뀐 것"),last?change(last):h("p",{class:"empty"},"아직 바뀐 것이 없습니다. 인터뷰 답변으로 결정이 바뀌면 여기에 이전과 이후가 나옵니다.")]}

let picked=store.get("node")||"plan";
function diagram(){
  const W=150,H=84,GX=34,GY=70,N=S.architecture.nodes,pos={};let rows=0;
  const cols=Math.max(...N.map(n=>n.col))+1;N.forEach(n=>rows=Math.max(rows,(n.row||0)+1));
  N.forEach(n=>pos[n.id]={x:12+n.col*(W+GX),y:78+(n.row||0)*(H+GY)});
  const w=cols*(W+GX)-GX+24,ht=78+rows*(H+GY)+14;
  const edges=S.architecture.edges.map(e=>{const a=pos[e.from],b=pos[e.to],na=N.find(n=>n.id===e.from),nb=N.find(n=>n.id===e.to);
    const same=(na.row||0)===(nb.row||0),d=nb.col-na.col;let p,lx,ly;
    if(same&&d===1){p=`M${a.x+W} ${a.y+H/2}L${b.x-3} ${b.y+H/2}`;lx=(a.x+W+b.x)/2;ly=a.y+H/2-10}
    else if(same&&d>1){const y=a.y-44;p=`M${a.x+W/2} ${a.y}C${a.x+W/2} ${y} ${b.x+W/2} ${y} ${b.x+W/2} ${b.y-3}`;lx=(a.x+b.x+W)/2;ly=a.y-40}
    else if(same){const y=a.y+H+48;p=`M${a.x+W/2} ${a.y+H}C${a.x+W/2} ${y} ${b.x+W/2} ${y} ${b.x+W/2} ${b.y+H+3}`;lx=(a.x+b.x+W)/2;ly=a.y+H+54}
    else{const down=b.y>a.y;p=`M${a.x+W/2} ${down?a.y+H:a.y}L${b.x+W/2} ${down?b.y-3:b.y+H+3}`;lx=(a.x+b.x+W)/2+8;ly=(a.y+b.y+H)/2}
    return[h("path",{class:"edge",d:p,"marker-end":"url(#ar)","stroke-dasharray":e.conditional?"6 4":null}),e.label&&h("text",{class:"s",x:lx,y:ly},e.label)]});
  const nodes=N.map(n=>{const{x,y}=pos[n.id],st=n.phase?phase(n.phase).status:"",ch=changesOf(n.id).length,many=n.multi?val(n.multi):0;
    const select=()=>{picked=n.id;store.set("node",n.id);render()};
    return h("g",{class:`node ${st==="done"?"done":st==="in_progress"?"now":""} ${picked===n.id?"on":""}`,tabindex:0,role:"button","aria-label":`${n.label} 설명 보기`,onclick:select,onkeydown:e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();select()}}},
      many>1&&[h("rect",{x:x+10,y:y-10,width:W,height:H,rx:10}),h("rect",{x:x+5,y:y-5,width:W,height:H,rx:10})],
      h("rect",{x,y,width:W,height:H,rx:10}),h("text",{x:x+W/2,y:y+27,"font-weight":700},n.label),
      h("text",{class:"s",x:x+W/2,y:y+47},many>1?`${n.owner} · 최대 ${many}명`:n.owner),
      ch?h("text",{class:"c",x:x+W/2,y:y+68},`변경 ${ch}건`):h("text",{class:"s",x:x+W/2,y:y+68},n.phase?PH[st][0]:""))});
  return h("svg",{viewBox:`0 0 ${w} ${ht}`,role:"group","aria-label":"에이전트 구조도"},h("defs",{},h("marker",{id:"ar",viewBox:"0 0 8 8",refX:7,refY:4,markerWidth:8,markerHeight:8,orient:"auto"},h("path",{d:"M0 0L8 4L0 8z",style:"fill:var(--sub)"}))),edges,nodes)}

function viewMap(){
  const n=S.architecture.nodes.find(x=>x.id===picked)||S.architecture.nodes[0],ch=changesOf(n.id);
  return[h("h2",{},"입력 하나가 결과물이 되는 길"),h("p",{class:"sub"},"상자를 누르면 설명이 나옵니다. 점선은 조건에 따라 갈라지는 길입니다."),
  h("div",{class:"card scroll"},diagram()),
  h("div",{class:"card"},h("div",{class:"head"},h("h3",{},n.label),n.phase&&tag(["만드는 때: "+pname(n.phase),"info"])),h("p",{},n.explain),
    h("div",{class:"grid"},h("div",{},h("strong",{},"읽는 것"),list(fill(n.reads))),h("div",{},h("strong",{},"넘기는 것"),list(fill(n.writes))),h("div",{},h("strong",{},"모델에 맡기지 않고 코드로 정한 것"),list(fill(n.rules))))),
  ch.length>0&&[h("h2",{},`${n.label}에서 바뀐 것`),ch.map(change)],
  h("h2",{},"설정값: 처음과 지금"),h("div",{class:"card scroll"},h("table",{},h("tr",{},["설정","뜻","처음 값","지금 값"].map(t=>h("th",{},t))),
    Object.keys(S.config).map(k=>{const o=S.config_defaults[k],diff=!o||o.value!==S.config[k];return h("tr",{},h("td",{},h("code",{},k)),h("td",{},o?o.meaning:"인터뷰로 추가한 설정"),h("td",{},o?String(o.value):"없음"),h("td",{},h("strong",{},String(S.config[k]))," ",diff&&tag(["바뀜","warn"])))})))]}

function viewDesign(){const D=S.design,none=t=>t||h("span",{class:"empty"},"아직 비어 있음");
  return[h("h2",{},"주제"),h("div",{class:"card"},h("p",{},none(D.sentence))),
  h("h2",{},"이 구조가 맞는 일인가"),h("div",{class:"card scroll"},h("table",{},h("tr",{},["판별 질문","답","입력에서 찾은 근거","‘아니요’라면"].map(t=>h("th",{},t))),
    D.screening.map(q=>h("tr",{},h("td",{},q.question),h("td",{class:"nw"},q.answer?tag([q.answer,q.answer==="예"?"good":"warn"]):none("")),h("td",{},none(q.evidence)),h("td",{class:"sub"},q.if_no))))),
  h("h2",{},"분업 표"),h("div",{class:"card scroll"},h("table",{},h("tr",{},["정할 것","내 주제","여행 일정 짜기 예시"].map(t=>h("th",{},t))),
    D.division.map(r=>h("tr",{},h("td",{class:"nw"},h("strong",{},r.label)),h("td",{},none(r.value)),h("td",{class:"sub"},r.example))))),
  h("h2",{},"고른 방법과 이유"),h("p",{class:"sub"},"단계마다 한 줄씩 적은 메모입니다. REPORT.md에 그대로 씁니다."),
  S.notes.length?h("div",{class:"card scroll"},h("table",{},h("tr",{},["단계","고른 방법","이유"].map(t=>h("th",{},t))),S.notes.map(n=>h("tr",{},h("td",{class:"nw"},pname(n.phase)),h("td",{},n.choice," ",isNew(n.id)&&tag(["방금 추가","warn"])),h("td",{class:"sub"},n.reason))))):h("p",{class:"empty"},"아직 적은 메모가 없습니다.")]}

function viewGrade(){const items=Object.fromEntries(S.phases.flatMap(p=>p.checklist.map(c=>[c.id,c]))),ok=x=>x.checks.every(id=>items[id]&&items[id].done);
  return[h("h2",{},"채점 기준"),h("p",{class:"sub"},"기준마다 조건을 모두 갖춰야 1점이고, 하나라도 빠지면 0점입니다. 여기의 표시는 완료 기준을 채웠다는 뜻이며 점수를 보장하지 않습니다."),
  S.grading.map(g=>{const n=g.items.filter(ok).length;return h("div",{class:"card"},h("div",{class:"head"},h("h3",{style:"margin:0"},g.title),tag([`${g.items.length}개 중 ${n}개`,n===g.items.length?"good":""])),
    h("ul",{class:"check"},g.items.map(x=>h("li",{class:ok(x)?"on":""},x.text," ",h("span",{class:"sub"},[...new Set(x.checks.map(c=>pname(c.split("-")[0])))].join(", "))))))})]}

// 단계 지도: 동그라미 테두리가 완료 기준을 채운 만큼 찬다
function road(){return h("div",{class:"road"},S.phases.map((p,i)=>h("button",{class:(p.status==="done"?"done":p===nowPhase?"now":"")+(i&&["done","skipped"].includes(S.phases[i-1].status)?" reach":""),
  onclick:()=>{const d=document.querySelector(`details[data-k="${p.id}"]`);d.open=true;d.parentElement.scrollIntoView({block:"center"})}},
  h("span",{class:"ring",style:`--p:${pct(p)}%`},p.status==="done"?"✓":p.status==="skipped"?"–":pct(p)+"%"),h("b",{},pname(p.id)),h("span",{},p.title),tag(PH[p.status]))))}

// 움직이는 정리: 입력이 결과물이 되는 길을 장면으로 나누고, 장면마다 배운 것과 정한 것을 붙인다
const C=S.config,answerOf=(words,other)=>{const q=S.next_questions.find(q=>q.question.includes(words)&&q.status==="answered");return q?"정한 것: "+q.answer:other};
const liveRun=S.test_results.filter(t=>t.phase==="P3"&&t.mode==="live"&&t.result==="success").pop();
const STORY=[
  {t:"입력이 들어온다",now:"사람이 맡길 일과 지킬 조건을 넣습니다.",learn:"나눌 일의 개수와 내용이 입력마다 달라야 코디네이터가 할 일이 있습니다.",rule:S.design.sentence||"주제는 1단계에서 정합니다.",on:["q"]},
  {t:"코디네이터가 일을 나눈다",now:"입력을 읽고 과제로 나눈 뒤 과제마다 지시를 씁니다.",learn:"서로의 결과를 보지 않고도 할 수 있게 나눠야 동시에 일할 수 있습니다.",rule:`과제는 최대 ${C.MAX_TASKS}개에서 코드로 자릅니다.`,on:["plan"],past:["q"],go:["q-plan"]},
  {t:"워커가 동시에 일한다",now:"워커마다 자기 과제만 맡아 도구를 쓰고 결과를 만듭니다.",learn:"워커는 받은 메모에 적힌 것만 압니다. 다른 워커의 범위도 메모에 적어야 겹치지 않습니다."+(liveRun?" 실제 실행 기록: "+liveRun.summary:""),rule:`워커 한 명은 도구마다 최대 ${C.TOOL_BUDGET}번. 넘으면 코드가 막습니다.`,on:["r0","r1","r2"],past:["q","plan"],go:["plan-r0","plan-r1","plan-r2"],spin:[0,1,2]},
  {t:"결과가 한곳에 모인다",now:"결과와 함께 받은 지시, 도구 횟수, 토큰, 시간을 남깁니다.",learn:"정해진 칸으로 받아야 다음 단계에서 코드로 계산할 수 있습니다.",rule:"워커 한 명이 실패해도 나머지 결과는 남깁니다.",on:["board"],past:["q","plan","r0","r1","r2"],go:["r0-board","r1-board","r2-board"],papers:3},
  {t:"코드가 결과를 점검한다",now:"계산할 수 있는 기준은 코드가 검사하고, 나머지 판단만 코디네이터가 합니다.",learn:"LLM에게 문제를 찾으라고 하면 거의 항상 무언가를 찾아냅니다.",rule:answerOf("LLM에게도 점검","점검 기준은 분업 표에 적습니다."),on:["review"],past:["q","plan","r0","r1","r2","board"],go:["board-review"],papers:3},
  {t:"걸린 일만 다시 맡긴다",now:"왜 걸렸는지와 앞서 낸 결과를 함께 줍니다.",learn:"처음 기록도 남겨 두어야 무엇이 나아졌는지 볼 수 있습니다.",rule:`다시 맡기는 일은 최대 ${C.MAX_RETRIES}번입니다.`,on:["r0"],past:["q","plan","r1","r2","board","review"],go:["review-r"],papers:3,spin:[0]},
  {t:"결과물 하나로 묶는다",now:"과제마다 마지막으로 성공한 결과를 골라 묶습니다.",learn:"다시 쓰는 부분이 적을수록 수치와 주소가 바뀔 일도 적습니다.",rule:answerOf("어떻게 묶을까요","표는 코드가 만들고 코디네이터는 머리말만 씁니다."),on:["synth"],past:["q","plan","r0","r1","r2","board","review"],go:["review-synth"],papers:4},
  {t:"바뀐 값이 없는지 확인한다",now:"결과물의 수치와 주소를 워커의 결과와 하나씩 대조합니다.",learn:"값이 그대로인지는 코드로 알 수 있지만, 내용이 좋은지는 사람이 읽어 봐야 합니다.",rule:"워커의 결과에 없는 값은 ‘확인이 필요한 값’으로 표시합니다.",on:["report"],past:["q","plan","r0","r1","r2","board","review","synth"],go:["synth-report"],papers:4,cite:["수치 그대로 ✓","없던 수치 ✕"]}];
const story={i:Math.min(+(store.get("story")||0),STORY.length-1),timer:null};
function motion(){
  const box=h("div",{class:"card"}),still=matchMedia("(prefers-reduced-motion:reduce)").matches;
  const N={q:[16,165,130,70,"입력","사람"],plan:[200,165,120,70,"1. 기획","코디네이터"],r0:[392,40,140,70,"2. 워커","워커 1"],r1:[392,165,140,70,"2. 워커","워커 2"],r2:[392,290,140,70,"2. 워커","워커 3"],
    board:[606,88,118,184,"결과 칸",""],review:[800,40,140,70,"3. 점검","코드·코디네이터"],synth:[800,165,140,70,"4. 종합","코디네이터"],report:[800,290,140,70,"결과물","값 대조함"]};
  const W={"q-plan":"M146 200L200 200","plan-r0":"M320 200C360 200 350 75 392 75","plan-r1":"M320 200L392 200","plan-r2":"M320 200C360 200 350 325 392 325","r0-board":"M532 75C575 75 565 140 606 140","r1-board":"M532 200L606 200","r2-board":"M532 325C575 325 565 245 606 245",
    "board-review":"M724 150C765 150 760 75 800 75","review-r":"M870 40C870 4 462 4 462 40","review-synth":"M870 110L870 165","synth-report":"M870 235L870 290"};
  const stop=()=>{clearInterval(story.timer);story.timer=null};
  const go=(i,keep)=>{if(!keep)stop();story.i=i;store.set("story",i);draw()};
  const draw=()=>{
    const s=STORY[story.i],last=STORY.length-1,focus=document.activeElement&&document.activeElement.dataset.m,on=s.on,past=s.past||[],run=s.go||[];
    const wires=Object.entries(W).map(([k,d])=>[h("path",{class:"wire"+(run.includes(k)?" live":""),d}),
      run.includes(k)&&!still&&h("rect",{class:"slip",x:-11,y:-8,width:22,height:16,rx:3},h("animateMotion",{dur:"1.6s",repeatCount:"indefinite",path:d}))]);
    const boxes=Object.entries(N).map(([k,[x,y,w,ht,a,b]])=>h("g",{class:"box"+(on.includes(k)?" live":past.includes(k)?" past":"")},h("rect",{x,y,width:w,height:ht,rx:10}),
      h("text",{x:x+w/2,y:k==="board"?y+26:y+30,"font-weight":700},a),b&&h("text",{class:"s",x:x+w/2,y:y+52},b)));
    const papers=Array.from({length:s.papers||0},(_,i)=>h("g",{class:on.includes("board")||(s.papers===4&&i>2&&on.includes("synth"))?"in":"",style:`animation-delay:${i*.18}s`},h("rect",{class:"paper",x:622,y:126+i*28,width:86,height:22,rx:4}),h("text",{class:"s",x:665,y:141+i*28},i<3?`결과 ${i+1}`:`다시 ${i-2}`)));
    const spins=(s.spin||[]).map(i=>{const y=[75,200,325][i];return h("g",{},h("text",{class:"s",x:0,y:5},still?"":"🔍",!still&&h("animateMotion",{dur:"2.2s",begin:`-${i*.5}s`,repeatCount:"indefinite",path:`M410 ${y+42}L514 ${y+42}L410 ${y+42}`})))});
    const cites=s.cite&&[["chipok",s.cite[0],635],["chipbad",s.cite[1],795]].map(([c,x,cx],i)=>h("g",{class:"in",style:`animation-delay:${.3+i*.4}s`},h("rect",{class:c,x:cx,y:378,width:150,height:28,rx:14}),h("text",{class:"s",x:cx+75,y:397},x)));
    box.replaceChildren(
      h("div",{class:"simctl",style:"margin:0"},h("button",{class:"btn main","data-m":"play",onclick:()=>{if(story.timer){stop();return draw()}
          story.timer=setInterval(()=>{if(!box.isConnected||story.i>=last){stop();return draw()}go(story.i+1,true)},4500);go(story.i>=last?0:story.i,true)}},story.timer?"멈추기":story.i>=last?"다시 재생":"재생"),
        h("button",{class:"btn","data-m":"prev",disabled:story.i===0,onclick:()=>go(story.i-1)},"이전"),h("button",{class:"btn","data-m":"next",disabled:story.i===last,onclick:()=>go(story.i+1)},"다음"),
        h("div",{class:"dots"},STORY.map((x,i)=>h("button",{"data-m":"d"+i,"aria-label":`${i+1}번 장면: ${x.t}`,title:x.t,"aria-current":i===story.i?"step":null,onclick:()=>go(i)},String(i+1))))),
      h("p",{class:"lead",role:"status"},`${story.i+1}. ${s.t}`),
      h("div",{class:"scroll"},h("svg",{class:"mv",viewBox:"0 0 956 414",role:"img","aria-label":`${s.t}. ${s.now}`},wires,boxes,papers,spins,cites)),
      h("div",{class:"grid",style:"margin-top:12px"},[["지금 일어나는 일",s.now],["배운 것",s.learn],["정한 것과 안전장치",s.rule]].map(([a,b])=>h("div",{},h("strong",{},a),h("p",{style:"margin:2px 0 0"},b)))));
    if(focus){const e=box.querySelector(`[data-m="${focus}"]`);if(e)e.focus()}};
  draw();return box}

// 팀이 일하는 모습: 한 장면씩 넘겨 보는 설명용 그림. 실제 실행 결과가 아니다
const TOPICS=["과제 1","과제 2","과제 3","과제 4"];
const sim={n:+(store.get("simN")||3),add:store.get("simAdd")!=="0",step:+(store.get("simStep")||0),timer:null};
function simulator(){
  const box=h("div",{class:"card"});
  const stop=()=>{clearInterval(sim.timer);sim.timer=null};
  const draw=moved=>{
    const{n,add,step}=sim,clash=!add&&n>1,last=clash?3:5,bad=clash&&step===3,T=TOPICS.slice(0,n),focus=document.activeElement&&document.activeElement.dataset.f;
    ["N","Add","Step"].forEach((k,i)=>store.set("sim"+k,[n,add?1:0,step][i]));
    const go=s=>{sim.step=s;draw(true)},reset=()=>{stop();sim.step=0;draw()};
    const chips=(at,a)=>step>=at&&a.map(x=>h("span",{class:"chip"+(moved&&step===at?" pop":"")},x));
    const spot=(name,who,from,to,...kids)=>h("div",{class:"spot"+(step>=from&&step<=to?" live":step>to?" past":"")},h("b",{},name),h("div",{class:"sub"},who),kids);
    const log=[step>=1&&`1. 기획: 과제 ${n}개`,...(step>=3&&!bad?T.map(x=>`   2. 워커 <${x}>`):[]),step>=4&&`3. 점검: 결과 ${n}개`,step>=5&&"4. 종합: 결과물 1개"].filter(Boolean);
    const say=bad?`멈춤: ${n}명이 동시에 올렸는데, 결과 칸은 한 번에 값 하나만 받을 수 있습니다.`:["‘다음 장면’을 눌러 시작하세요.",`코디네이터가 입력을 과제 ${n}개로 나눕니다.`,n>1?`워커 ${n}명이 동시에 일합니다.`:"워커 1명이 일합니다.",`결과 ${n}개가 게시판에 올라왔습니다.`,`코디네이터가 결과 ${n}개을 점검합니다.`,"코디네이터가 결과물 하나로 묶습니다."][step];
    box.replaceChildren(
      h("div",{class:"simctl"},
        h("label",{},"과제 ",h("select",{"data-f":"n",onchange:e=>{sim.n=+e.target.value;reset()}},[1,2,3,4].map(i=>h("option",{value:i,selected:i===n},i+"개")))),
        h("label",{},"결과 칸의 규칙 ",h("select",{"data-f":"add",onchange:e=>{sim.add=e.target.value==="1";reset()}},[["1","이어 붙이기"],["0","규칙 없음"]].map(([v,x])=>h("option",{value:v,selected:(v==="1")===add},x)))),
        h("button",{class:"btn main","data-f":"next",disabled:step>=last,onclick:()=>{stop();go(step+1)}},"다음 장면"),
        h("button",{class:"btn","data-f":"play",onclick:()=>{if(sim.timer){stop();return draw()}
          sim.timer=setInterval(()=>{if(!box.isConnected||sim.step>=last){stop();return draw()}go(sim.step+1)},1500);go(step>=last?0:step+1)}},sim.timer?"멈추기":"자동 재생"),
        h("button",{class:"btn","data-f":"reset",onclick:reset},"처음으로")),
      h("p",{role:"status"},h("strong",{style:bad?"color:var(--bad)":""},say)),
      h("div",{class:"scene"},
        spot("1. 기획","코디네이터",1,1,chips(1,T)),
        spot("2. 워커",`워커 ${n}명`,2,2,chips(2,T.map((x,i)=>`워커 ${i+1}: ${x}`))),
        bad?h("div",{class:"spot err"},h("b",{},"결과 칸"),h("div",{class:"sub"},"공용 게시판"),h("span",{class:"chip"},"✕ 충돌: 결과를 받지 못함"))
          :spot("결과 칸","공용 게시판",3,3,chips(3,T.map(x=>`결과: ${x}`))),
        spot("3. 점검","코디네이터",4,4,chips(4,[`결과 ${n}개 확인`])),spot("4. 종합","코디네이터",5,5,chips(5,["결과물 1개"]))),
      h("p",{class:"sub",style:"margin-top:12px"},bad?"실행 기록: 오류로 멈춤":`실행 기록: ${log.length}줄`),h("pre",{class:"simlog"},log.join("\n")));
    if(focus){const e=box.querySelector(`[data-f="${focus}"]`);if(e)e.focus()}};
  draw();return box}

function viewSteps(){return[h("h2",{},"어디까지 왔을까"),h("p",{class:"sub"},"동그라미를 누르면 그 단계의 완료 기준으로 갑니다."),h("div",{class:"card"},road()),
  h("h2",{},"움직이는 정리: 입력이 결과물이 되기까지"),h("p",{class:"sub"},`${STORY.length}개 장면으로 보는 전체 구조입니다. 장면마다 배운 것과 우리가 정한 것을 함께 정리했습니다.`),motion(),decided(),
  h("h2",{},"팀이 일하는 모습"),h("p",{class:"sub"},"구조를 이해하기 위한 그림이며 실제 실행 결과가 아닙니다. 과제 이름은 예시이고, 다시 맡기는 일은 생략했습니다."),simulator(),
  h("h2",{},"단계별 진행"),S.phases.map(p=>h("div",{class:"card"},
  h("div",{class:"head"},h("h3",{style:"margin:0"},`${pname(p.id)}. ${p.title}`),tag(PH[p.status]),p.notebook&&h("span",{class:"sub"},`노트북 “${p.notebook}”`)),
  h("div",{class:"bar",role:"progressbar","aria-valuenow":pct(p),"aria-valuemax":100,"aria-label":p.title},h("i",{style:`width:${pct(p)}%`})),
  h("p",{class:"sub"},`완료 기준 ${p.checklist.length}개 중 ${p.checklist.filter(c=>c.done).length}개 충족`),
  h("details",{open:p===current,"data-k":p.id},h("summary",{},"배우는 것과 완료 기준"),list(p.goals),h("ul",{class:"check"},p.checklist.map(c=>h("li",{class:c.done?"on":""},c.text))))))]}

let fPhase=store.get("fPhase")||"",fKind=store.get("fKind")||"";
function viewLog(){
  const rows=S.changelog.filter(c=>(!fPhase||c.phase===fPhase)&&(!fKind||(fKind==="interview")===!!c.interview_qa)).reverse();
  const sel=(label,v,opts,set)=>h("label",{},label+" ",h("select",{onchange:e=>{set(e.target.value);render()}},opts.map(([a,b])=>h("option",{value:a,selected:a===v},b))));
  const answered=S.next_questions.filter(q=>q.status==="answered");
  return[h("h2",{},"변경 이력"),h("div",{class:"filters"},
    sel("단계",fPhase,[["","전체"],...S.phases.map(p=>[p.id,pname(p.id)])],v=>{fPhase=v;store.set("fPhase",v)}),
    sel("계기",fKind,[["","전체"],["interview","인터뷰 답변"],["other","그 밖"]],v=>{fKind=v;store.set("fKind",v)}),h("span",{class:"sub"},`${rows.length}건`)),
  rows.length?rows.map(change):h("p",{class:"empty"},S.changelog.length?"조건에 맞는 이력이 없습니다.":"아직 바뀐 것이 없습니다."),
  h("h2",{},"남은 질문"),openQs.length?openQs.map(q=>h("details",{class:"card","data-k":q.id},h("summary",{},`${pname(q.phase)} · ${q.question}`),question(q))):h("p",{class:"empty"},"남은 질문이 없습니다."),
  h("h2",{},"답한 질문"),answered.length?answered.map(q=>question(q)):h("p",{class:"empty"},"아직 답한 질문이 없습니다.")]}

// 정한 것: 바뀐 결정뿐 아니라 원래대로 두기로 한 결정도 모아 보여 준다
function decided(){
  const done=S.next_questions.filter(q=>q.status==="answered"),later=S.next_questions.filter(q=>q.status==="later"),mine=S.changelog.filter(c=>c.interview_qa&&c.interview_qa.question.startsWith("(사용자가"));
  const rows=(heads,body)=>h("div",{class:"card scroll"},h("table",{},h("tr",{},heads.map(t=>h("th",{},t))),body));
  return[h("h2",{},"우리가 정한 것"),h("p",{class:"sub"},"질문에 답해서 정한 내용입니다. 언제든 다시 바꿀 수 있습니다."),
  done.length?rows(["단계","질문","정한 것","고르지 않은 것"],done.map(q=>h("tr",{},h("td",{class:"nw"},pname(q.phase)),h("td",{},q.question),h("td",{},h("strong",{},q.answer)),h("td",{class:"sub"},(q.options||[]).filter(o=>!q.answer.includes(o)).map(o=>h("div",{},"· "+o)))))):h("p",{class:"empty"},"아직 정한 것이 없습니다."),
  mine.length>0&&[h("h2",{},"내가 요청해서 더한 것"),rows(["단계","더한 것","이유"],mine.map(c=>h("tr",{},h("td",{class:"nw"},pname(c.phase)),h("td",{},h("strong",{},c.diff_summary)),h("td",{class:"sub"},c.reason))))],
  h("h2",{},"앞으로 정할 것"),openQs.length+later.length?rows(["단계","질문","추천"],[...openQs,...later].sort((a,b)=>a.phase.localeCompare(b.phase)).map(q=>h("tr",{},h("td",{class:"nw"},pname(q.phase)),h("td",{},q.question," ",q.status==="later"&&tag(["미룸","warn"])),h("td",{class:"sub"},q.recommendation)))):h("p",{class:"empty"},"남은 질문이 없습니다.")]}

function viewLearn(){return[h("h2",{},"지금 단계에서 배울 개념"),
  S.concepts.filter(c=>c.phase===current.id).map(c=>concept(c,true)),
  h("h2",{},"전체 개념"),S.phases.map(p=>{const cs=S.concepts.filter(c=>c.phase===p.id&&p!==current);return cs.length>0&&cs.map(c=>concept(c,false))}),
  h("h2",{},"내 학습 기록"),S.learning_log.length?[...S.learning_log].reverse().map(l=>h("div",{class:"card"},h("div",{class:"head"},h("h3",{style:"margin:0"},l.concept),isNew(l.id)&&tag(["방금 추가","warn"]),tag([pname(l.phase),"info"]),h("span",{class:"sub"},when(l.timestamp))),
    h("p",{},h("strong",{},"질문: "),l.question),h("p",{},h("strong",{},"내 답: "),l.answer),l.confusion&&h("p",{},h("strong",{},"헷갈린 점: "),l.confusion),l.review_later&&h("p",{},tag(["다시 보기","warn"])," ",l.review_later))):h("p",{class:"empty"},"단계를 진행하며 답한 내용이 여기에 쌓입니다."),
  h("h2",{},"용어 풀이"),h("div",{class:"card"},h("dl",{},S.glossary.map(g=>[h("dt",{},g.term),h("dd",{},g.meaning)])))]}
const concept=(c,open)=>h("details",{class:"card",open,"data-k":c.id},h("summary",{},`${pname(c.phase)} · ${c.title}`),h("p",{style:"margin-top:8px"},c.explain),h("p",{},h("strong",{},"비유: "),c.analogy),h("p",{class:"sub"},"왜 필요할까? "+c.why));

function viewWork(){return[h("h2",{},"테스트 결과"),S.test_results.length?h("div",{class:"card scroll"},h("table",{},h("tr",{},["언제","단계","방식","결과","제한사항"].map(t=>h("th",{},t))),
    [...S.test_results].reverse().map(t=>h("tr",{},h("td",{class:"nw"},when(t.timestamp)),h("td",{class:"nw"},pname(t.phase)),h("td",{},({mock:"연습용 가짜 응답",check:"빠진 것 검사",live:"실제 API"})[t.mode],h("br"),h("code",{},t.command)),h("td",{},tag(RS[t.result])," ",t.summary||""),h("td",{class:"sub"},t.limitations))))):h("p",{class:"empty"},"아직 실행한 테스트가 없습니다."),
  h("h2",{},"파일"),h("div",{class:"card scroll"},h("table",{},h("tr",{},["파일","하는 일","단계","상태"].map(t=>h("th",{},t))),tree()))]}
function tree(){const out=[],seen=new Set();[...S.files].sort((a,b)=>a.path.localeCompare(b.path)).forEach(f=>{const parts=f.path.split("/");
  parts.slice(0,-1).forEach((d,i)=>{const k=parts.slice(0,i+1).join("/");if(!seen.has(k)){seen.add(k);out.push(h("tr",{},h("td",{colspan:4,style:`padding-left:${10+i*20}px`},h("strong",{},d+"/"))))}});
  out.push(h("tr",{},h("td",{style:`padding-left:${10+(parts.length-1)*20}px`},h("code",{},parts[parts.length-1])),h("td",{},f.role),h("td",{class:"nw"},pname(f.phase)),h("td",{},tag(FS[f.status]))))});return out}

const VIEWS=[["now","지금",viewNow],["design","설계",viewDesign],["map","구조",viewMap],["steps","진행",viewSteps],["log","변경 이력",viewLog],["learn","학습",viewLearn],["work","테스트·파일",viewWork],["grade","채점 기준",viewGrade]];
let tab=VIEWS.some(v=>v[0]===location.hash.slice(1))?location.hash.slice(1):"now";
function render(){
  const y=scrollY;
  document.getElementById("tabs").replaceChildren(...VIEWS.map(([id,name])=>h("button",{role:"tab","aria-selected":String(id===tab),onclick:()=>{tab=id;history.replaceState(null,"","#"+id);render();scrollTo(0,0)}},name)));
  document.getElementById("main").replaceChildren(...VIEWS.find(v=>v[0]===tab)[2]().flat(9).filter(Boolean));
  document.querySelectorAll("details[data-k]").forEach(d=>{const k="d:"+d.dataset.k,v=store.get(k);if(v!==null)d.open=v==="1";d.addEventListener("toggle",()=>store.set(k,d.open?"1":"0"))});
  scrollTo(0,y)}
document.getElementById("time").textContent=when(S.meta&&S.meta.updated_at);
const auto=document.getElementById("auto");auto.checked=store.get("auto")!=="0";auto.onchange=()=>store.set("auto",auto.checked?"1":"0");
setInterval(()=>{if(auto.checked&&!sim.timer&&!story.timer&&!document.hidden&&!String(getSelection())&&document.activeElement.tagName!=="SELECT"){store.set("y",scrollY);location.reload()}},10000);
render();if(store.get("y")){scrollTo(0,+store.get("y"));store.set("y","")}
</script>
</body>
</html>"""


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    name, rest = (args[0], args[1:]) if args else ("help", [])
    one = {"start", "extract", "test", "answer", "apply"}
    if name in one and len(rest) != 1 or name not in one | {"status", "check", "build"}:
        print(__doc__)
        return 2
    try:
        if name == "start":
            cmd_start(rest[0])
        elif name == "extract":
            cmd_extract(rest[0])
        elif name == "test":
            return cmd_test(rest[0])
        elif name == "answer":
            for path, body in blocks(guide_path(load()), "answer", int(rest[0])):
                print(f"--- {path}\n{body}")
        elif name == "apply":
            path = Path(rest[0])
            added = apply(json.loads(path.read_text(encoding="utf-8-sig")))
            print(f"반영했습니다. 새 기록: {', '.join(added) or '없음'}")
            if path.name == "_update.json":   # 한 번 쓰고 버리는 파일
                path.unlink()
        elif name == "status":
            cmd_status()
        else:
            s = load()
            validate(s)
            if name == "build":
                build(s)
            print("이상 없음" if name == "check" else f"대시보드: {HTML}")
    except (Problem, json.JSONDecodeError, FileNotFoundError) as e:
        print(f"실행하지 않았습니다: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
