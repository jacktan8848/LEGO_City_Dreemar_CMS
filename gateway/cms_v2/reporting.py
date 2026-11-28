# -*- coding: utf-8 -*-
"""CMS-056/057/058/059 报告聚合与本地导出（气隙，无 reportlab 依赖）。

提供：
  * build_report()      —— 聚合合同 1C/3A 约定的报告要素（含响应时间、
                          完整成败判定、10 点位健康、时间线维度、改进建议）。
  * report_to_csv()     —— 本地 CSV 导出（UTF-8 BOM，Excel 兼容）。
  * report_to_html()    —— 打印优化 HTML（CMS-058 的 PDF 兜底，浏览器
                          "打印为 PDF" 即可，合同允许 "PDF and/or CSV"）。

分数来源标注（CMS-049）：报告内所有分数统一标记为 "CMS learning score"，
与 TLR 平台成绩区分，避免混淆。
"""
import csv
import io
import json
from datetime import datetime

import database as db

SCORE_LABEL = "CMS learning score"  # CMS-049 与 TLR 成绩区分


def _parse_ts(ts):
    return datetime.strptime(str(ts).split(".")[0], "%Y-%m-%d %H:%M:%S")


def _response_times(events):
    """CMS-056 蓝方对每次攻击的响应耗时（秒），及平均值。"""
    gaps, pending, rows = [], None, []
    for e in events:
        if e["event_type"] == "attack" and pending is None:
            pending = e
        elif e["event_type"] == "defence" and pending is not None:
            secs = (_parse_ts(e["ts"]) - _parse_ts(pending["ts"])).total_seconds()
            gaps.append(secs)
            rows.append({"attack_event_id": pending["id"],
                         "attack_action": pending["action"],
                         "defence_event_id": e["id"],
                         "defence_action": e["action"],
                         "response_seconds": round(secs, 1)})
            pending = None
    avg = round(sum(gaps) / len(gaps), 1) if gaps else None
    return rows, avg


def _winner(sess, state):
    """CMS-048/056 完整成败判定：红方破百胜，否则结束时蓝方胜。"""
    if state["red_score"] >= 100:
        return {"outcome": "RED_TEAM", "reason": "full breach (red reached 100)"}
    if sess["status"] == "ended":
        return {"outcome": "BLUE_TEAM", "reason": "red breach contained before 100"}
    return {"outcome": "IN_PROGRESS", "reason": "session still running"}


def build_report(session_id):
    """聚合报告全部要素（供 HTML 页面、CSV、打印版共用同一份数据）。"""
    sess = db.get_session(session_id)
    state = db.get_state(session_id)
    events = db.list_events(session_id)
    incidents = db.list_incident_events(session_id)
    responses, avg_resp = _response_times(events)
    outcome = _winner(sess, state)

    duration = None
    if sess["started_at"]:
        row = db.query(
            """SELECT CAST((julianday(COALESCE(ended_at, CURRENT_TIMESTAMP))
                          - julianday(started_at)) * 24 * 60 AS INTEGER) AS mins
               FROM sessions WHERE id = ?""",
            (session_id,), one=True,
        )
        duration = row["mins"] if row else None

    stats = {
        "attacks": db.count_events(session_id, "attack"),
        "defences": db.count_events(session_id, "defence"),
        "hints": db.count_events(session_id, "hint"),
        "announcements": db.count_events(session_id, "announcement"),
        "chat": db.chat_counts_by_channel(session_id),
    }
    breakdown = db.student_breakdown(session_id)
    hint_counts = db.hint_counts_by_team(session_id)
    blocked = db.blocked_stats(session_id)
    annotations = db.list_annotated_events(session_id)
    sites = db.site_health_overview(session_id)

    # CMS-057 时间线补全维度：level/override/error/origin（来自 canonical 事件）
    timeline = []
    for ev in incidents:
        meta = None
        try:
            meta = json.loads(ev["metadata"]) if ev["metadata"] else None
        except (TypeError, ValueError):
            meta = None
        timeline.append({
            "event_id": ev["event_id"], "scenario": ev["scenario"],
            "action": ev["action"], "level": ev["level"],
            "event_time": ev["event_time"], "source": ev["source"],
            "origin": ev["origin"],
            "override": (meta or {}).get("override"),
            "error": (meta or {}).get("error"),
        })

    # CMS-059 参与度 + 规则式改进建议（非实时 AI）
    engagement = _engagement(breakdown)
    suggestions = _rule_suggestions(sess, state, stats, avg_resp, breakdown, blocked)

    return {
        "session": {"id": session_id, "name": sess["name"], "status": sess["status"],
                    "difficulty": sess["difficulty"],
                    "class_identifier": sess["class_identifier"],
                    "scenario_type": sess["scenario_type"],
                    "started_at": sess["started_at"], "ended_at": sess["ended_at"],
                    "duration_minutes": duration},
        "score_label": SCORE_LABEL,
        "outcome": outcome,
        "scores": {"red": state["red_score"], "blue": state["blue_score"],
                   "label": SCORE_LABEL},
        "severity": state["severity"],
        "power_status": state["power_status"], "water_status": state["water_status"],
        "stats": stats, "breakdown": breakdown, "hint_counts": hint_counts,
        "blocked": blocked, "responses": responses, "avg_response_seconds": avg_resp,
        "annotations": annotations, "sites": sites, "timeline": timeline,
        "engagement": engagement, "suggestions": suggestions,
    }


def _engagement(breakdown):
    total = sum(b["total_actions"] or 0 for b in breakdown)
    per = [{"user": b["display_name"] or b["username"], "team": b["team"],
            "actions": b["total_actions"] or 0} for b in breakdown]
    return {"total_actions": total, "participants": len(breakdown), "per_user": per}


def to_jsonable(obj):
    """递归把 sqlite3.Row 等转为可 JSON 序列化的 dict/list（供 report_data）。"""
    import sqlite3
    if isinstance(obj, sqlite3.Row):
        return {k: to_jsonable(obj[k]) for k in obj.keys()}
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    return obj


def _rule_suggestions(sess, state, stats, avg_resp, breakdown, blocked):
    out = []
    if avg_resp is not None and avg_resp > 45:
        out.append("Blue Team: practise faster incident response — average reaction "
                   f"was {avg_resp:.0f}s.")
    if stats["attacks"] and not blocked["total"]:
        out.append("Blue Team: pre-emptive Patch Vulnerability can blunt incoming attacks.")
    idle = [b for b in breakdown if not (b["total_actions"] or 0)]
    if idle:
        out.append(f"Get everyone hands-on — {len(idle)} participant(s) took no actions.")
    if sum(stats["chat"].values()) < 5:
        out.append("Encourage more use of the chat channels for coordination.")
    if state["red_score"] >= 100:
        out.append("Review how Red reached a full breach; tighten early-round defence.")
    if not out:
        out.append("Solid, balanced session — repeat with a harder difficulty next time.")
    return out


# ─── 本地导出 ──────────────────────────────────────────────────────
def report_to_csv(session_id):
    """CSV 导出：概要 + 逐事件时间线 + 响应时间。UTF-8 BOM 便于 Excel。"""
    rep = build_report(session_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    s = rep["session"]
    w.writerow(["CMS Battle Report", s["name"]])
    w.writerow(["Class", s["class_identifier"] or "", "Scenario", s["scenario_type"] or ""])
    w.writerow(["Difficulty", s["difficulty"], "Status", s["status"]])
    w.writerow(["Outcome", rep["outcome"]["outcome"], rep["outcome"]["reason"]])
    w.writerow(["Red " + rep["score_label"], rep["scores"]["red"],
                "Blue " + rep["score_label"], rep["scores"]["blue"]])
    w.writerow(["Attacks", rep["stats"]["attacks"], "Defences", rep["stats"]["defences"],
                "Hints", rep["stats"]["hints"]])
    w.writerow(["Avg blue response (s)", rep["avg_response_seconds"]])
    w.writerow([])
    w.writerow(["Timeline"])
    w.writerow(["event_id", "scenario", "action", "level", "event_time",
                "source", "origin", "override", "error"])
    for t in rep["timeline"]:
        w.writerow([t["event_id"], t["scenario"], t["action"], t["level"],
                    t["event_time"], t["source"], t["origin"],
                    t["override"], t["error"]])
    w.writerow([])
    w.writerow(["Blue response times"])
    w.writerow(["attack_action", "defence_action", "response_seconds"])
    for r in rep["responses"]:
        w.writerow([r["attack_action"], r["defence_action"], r["response_seconds"]])
    w.writerow([])
    w.writerow(["Rule-based suggestions"])
    for sg in rep["suggestions"]:
        w.writerow([sg])
    # UTF-8 BOM，Excel 直接打开不乱码
    return "﻿" + buf.getvalue()


def _esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def report_to_html(session_id):
    """打印优化 HTML（CMS-058 PDF 兜底，浏览器打印为 PDF）。"""
    rep = build_report(session_id)
    s = rep["session"]
    sc = rep["scores"]

    def rows(items, cols):
        out = []
        for it in items:
            out.append("<tr>" + "".join(f"<td>{_esc(it[c])}</td>" for c in cols) + "</tr>")
        return "\n".join(out)

    timeline_rows = rows(rep["timeline"],
                         ["event_id", "action", "level", "source", "origin"]) or \
        "<tr><td colspan=5>no canonical events</td></tr>"
    resp_rows = "\n".join(
        f"<tr><td>{_esc(r['attack_action'])}</td><td>{_esc(r['defence_action'])}</td>"
        f"<td>{r['response_seconds']}</td></tr>" for r in rep["responses"]) or \
        "<tr><td colspan=3>no attack/defence pairs</td></tr>"
    sugg = "".join(f"<li>{_esc(x)}</li>" for x in rep["suggestions"])

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>CMS Report — {_esc(s['name'])}</title>
<style>
  body {{ font-family: Arial, sans-serif; color:#111; margin:24px; }}
  h1 {{ font-size:20px; }} h2 {{ font-size:15px; margin-top:20px;
       border-bottom:1px solid #999; }}
  table {{ border-collapse:collapse; width:100%; font-size:12px; margin-top:6px; }}
  th,td {{ border:1px solid #bbb; padding:4px 6px; text-align:left; }}
  th {{ background:#eee; }}
  .meta td {{ border:none; padding:2px 10px 2px 0; }}
  .note {{ font-size:11px; color:#555; }}
  @media print {{ h2 {{ page-break-after:avoid; }} table {{ page-break-inside:auto; }} }}
</style></head><body>
<h1>CMS Battle Report — {_esc(s['name'])}</h1>
<table class="meta">
<tr><td>Class</td><td>{_esc(s['class_identifier'] or '')}</td>
    <td>Scenario</td><td>{_esc(s['scenario_type'] or '')}</td></tr>
<tr><td>Difficulty</td><td>{_esc(s['difficulty'])}</td>
    <td>Status</td><td>{_esc(s['status'])}</td></tr>
<tr><td>Outcome</td><td colspan=3>{_esc(rep['outcome']['outcome'])} —
    {_esc(rep['outcome']['reason'])}</td></tr>
<tr><td>Red ({_esc(rep['score_label'])})</td><td>{sc['red']}</td>
    <td>Blue ({_esc(rep['score_label'])})</td><td>{sc['blue']}</td></tr>
<tr><td>Attacks</td><td>{rep['stats']['attacks']}</td>
    <td>Defences</td><td>{rep['stats']['defences']}</td></tr>
<tr><td>Avg blue response</td><td colspan=3>{rep['avg_response_seconds']} s</td></tr>
</table>
<p class="note">Scores are {_esc(rep['score_label'])} (CMS-side), distinct from any
TLR platform grade. Canonical events marked mock/live per origin.</p>

<h2>Canonical Event Timeline</h2>
<table><tr><th>event_id</th><th>action</th><th>level</th><th>source</th><th>origin</th></tr>
{timeline_rows}</table>

<h2>Blue Response Times</h2>
<table><tr><th>attack</th><th>defence</th><th>response (s)</th></tr>
{resp_rows}</table>

<h2>Rule-based Suggestions</h2>
<ul>{sugg}</ul>
</body></html>"""
