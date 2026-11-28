# -*- coding: utf-8 -*-
"""CMS-046 确定性计分复算服务。

设计目标（合同 1D.6 可追溯、CT14）：
  * 把每场会话的可复算事件序列（attack/blocked/defence/hint）按"当前
    score_rules 表 + 动作目录分值"重新推导红蓝分数；
  * 给定相同事件序列，结果确定（不依赖时间/随机）；
  * 不改动原始 scenario_state —— 复算结果仅用于审计比对与报告展示。

说明：实时玩法中"被动红分 tick"与"教师手动改分"不带确定性的逐事件
来源（受计时与人工干预影响），因此复算针对"事件驱动的离散动作"部分，
并显式把 tick/手动调整作为独立项列出，避免与原始总分混淆。
"""
import json

import database as db

# 防守动作的多倍率（与 app.py STRENGTH_MULT 一致），复算时还原
STRENGTH_MULT = {1: 0.5, 2: 1.0, 3: 1.5}
RECOVERY_ACTIONS = {"restore_backup", "recover_infra", "emergency_response"}


def _scale(value, mult):
    if not value:
        return 0
    scaled = max(1, round(abs(value) * mult))
    return scaled if value > 0 else -scaled


def recompute_session_scores(session_id, attacks, defences, rule_overrides=None):
    """按事件序列确定性复算红蓝分数。

    attacks/defences：动作目录 {action: {"score"/"red"/"blue"}}，由调用方
    （app.py）传入，保持单一数据源。rule_overrides 可选，用于"假设某规则
    改了 delta 会怎样"的沙盘复算，不改库。

    返回 {red, blue, breakdown:[...]}，breakdown 逐事件给出增量便于审计。
    """
    red = blue = 0
    breakdown = []
    for e in db.list_events(session_id):
        et, action = e["event_type"], e["action"]
        if et == "attack" and action in attacks:
            spec = attacks[action]
            dr, dbv = spec.get("score", 0), spec.get("blue", 0)
        elif et == "defence" and action in defences:
            spec = defences[action]
            # detail 里记录了当时应用的 mult，复算时还原同一倍率
            mult = 1.0
            try:
                meta = json.loads(e["detail"]) if e["detail"] else {}
                mult = float(meta.get("mult", 1.0)) if meta.get("mult") else 1.0
            except (ValueError, TypeError):
                mult = 1.0
            dr = _scale(spec.get("red", 0), mult)
            dbv = _scale(spec.get("blue", 0), mult)
        elif et == "blocked":
            # 被补丁拦截：蓝方按 attack_blocked 规则加分
            rule = (rule_overrides or {}).get("attack_blocked") or \
                db.get_score_rule("attack_blocked", "blue")
            dr, dbv = 0, (rule["delta"] if rule else 0)
        else:
            continue
        red = max(0, min(100, red + dr))
        blue = max(0, min(100, blue + dbv))
        breakdown.append({"event_id": e["id"], "event_type": et, "action": action,
                          "red_delta": dr, "blue_delta": dbv,
                          "red_score": red, "blue_score": blue})
    return {"red": red, "blue": blue, "breakdown": breakdown}


def audit_score_consistency(session_id, attacks, defences):
    """对比实时 scenario_state 与复算值，返回差异（供审计/诊断）。

    实时分数含被动 tick 与手动调整，因此差异非零属正常；本函数仅提供
    可追溯的"离散动作部分"基准。
    """
    live = db.get_state(session_id)
    recomputed = recompute_session_scores(session_id, attacks, defences)
    return {
        "live_red": live["red_score"], "live_blue": live["blue_score"],
        "discrete_red": recomputed["red"], "discrete_blue": recomputed["blue"],
        "note": "live scores also include passive tick and manual adjustments",
    }
