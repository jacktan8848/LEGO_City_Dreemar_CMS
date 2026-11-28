# -*- coding: utf-8 -*-
"""38 — CMS-048 破百红胜 / 蓝守胜双方结果公告、CMS-049 分数来源标签区分 TLR。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, red, blue = clients["teacher"], clients["red"], clients["blue"]
fails = []

red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]

# ── CMS-048 蓝守胜：红未破百，结束触发蓝方胜态公告 ──────────────────
sid = teacher.post("/api/sessions", json={"name": "BlueWin"}).get_json()["session_id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
red.post("/api/attack", json={"action": "network_breach", "session_id": sid})  # 少量分
sio_red = appmod.socketio.test_client(app, flask_test_client=red)
sio_red.emit("join", {"session_id": sid})
sio_red.get_received()

winner = appmod.end_session(sid, None)
check(fails, "048 红未破百时蓝方胜", winner == "blue_win")
# 全局收到蓝方胜态公告
anns = [m["args"][0]["text"] for m in sio_red.get_received()
        if m["name"] == "announcement"]
check(fails, "048 蓝方胜态发全局公告", any("BLUE TEAM has won" in t for t in anns))
# 报告 outcome 判定蓝胜
rep = appmod.reporting.build_report(sid)
check(fails, "048 报告 outcome=BLUE_TEAM", rep["outcome"]["outcome"] == "BLUE_TEAM")

# ── CMS-048 红破百胜：红分达 100 触发 red breach ──────────────────
sid2 = teacher.post("/api/sessions", json={"name": "RedWin"}).get_json()["session_id"]
db.assign_participant(sid2, red_id, "red")
teacher.post(f"/api/sessions/{sid2}/status", json={"status": "active"})
db.adjust_scores(sid2, red_delta=100)  # 直接推到破百
appmod._check_red_win(sid2)
# red breach 事件落库
check(fails, "048 红破百记 red_breach_complete 事件",
      any(e["action"] == "red_breach_complete" for e in db.list_events(sid2)))
rep2 = appmod.reporting.build_report(sid2)
check(fails, "048 报告 outcome=RED_TEAM", rep2["outcome"]["outcome"] == "RED_TEAM")
check(fails, "048 红胜原因=full breach", "full breach" in rep2["outcome"]["reason"])

# ── CMS-049 分数来源标签：报告统一 "CMS learning score"，区别于 TLR ──
check(fails, "049 报告含 CMS learning score 标签",
      rep["score_label"] == "CMS learning score" and
      rep["scores"]["label"] == "CMS learning score")
# CSV 与 HTML 导出也带该标签
csv_text = appmod.reporting.report_to_csv(sid)
check(fails, "049 CSV 导出含 CMS learning score 标签", "CMS learning score" in csv_text)
html = appmod.reporting.report_to_html(sid)
check(fails, "049 HTML 导出含 CMS learning score 标签", "CMS learning score" in html)
check(fails, "049 HTML 明确区别于 TLR 平台成绩", "TLR" in html)

sio_red.disconnect()
print(f"\n[38] CMS-048/049 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
