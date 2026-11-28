"""CMS-046/047：可编辑规则的实际计分与完整确定性重放。

* 每个攻防动作从 score_rules 读取 delta/enabled/cooldown；不再绕过规则表。
* 被动 tick、提示、教师调整和 Rogue 微调同样进入事件与 score_ledger。
* 账本保存应用当时的实际增减值，后续规则编辑不会改写历史。
* 复算仅提交只读结果，不改实时场景；0–100 在每一步后按事件顺序钳制。
* 旧版本事件保留“legacy_unverified”标签，不伪装成可完整复算。
"""
import json

import database as db

STRENGTH_MULT = {1: 0.5, 2: 1.0, 3: 1.5}
RECOVERY_ACTIONS = {"restore_backup", "recover_infra", "emergency_response"}
HINT_ACTIONS = {"hint_red": "red", "hint_blue": "blue"}
SEVERITY_UP_ACTION = "severity_up"


def _scale(value, mult):
    if not value:
        return 0
    scaled = max(1, round(abs(value) * mult))
    return scaled if value > 0 else -scaled


def _rule(kind, team):
    return db.get_score_rule(kind, team)


def _enabled(rule):
    return rule is not None and rule["enabled"] == 1


def action_rule(kind, action, team):
    """动作级规则可单独覆盖通用事件；显式禁用即为 0。"""
    specific = db.find_score_rule(f"{kind}:{action}", team)
    if specific:
        return specific
    return db.find_score_rule(kind, team)


def action_cooldown(rule, fallback=0):
    return int(rule["cooldown_sec"] or 0) if rule else fallback


def attack_deltas(action, default_spec):
    rule = action_rule("attack", action, "red")
    blue_rule = action_rule("attack", action, "blue")
    return (
        rule["delta"] if _enabled(rule) else default_spec.get("score", 0) if rule is None else 0,
        blue_rule["delta"] if _enabled(blue_rule) else default_spec.get("blue", 0) if blue_rule is None else 0,
        rule,
    )


def defence_deltas(action, default_spec, multiplier):
    red_rule = action_rule("defence", action, "red")
    blue_rule = action_rule("defence", action, "blue")
    red = red_rule["delta"] if _enabled(red_rule) else default_spec.get("red", 0) if red_rule is None else 0
    blue = blue_rule["delta"] if _enabled(blue_rule) else default_spec.get("blue", 0) if blue_rule is None else 0
    return _scale(red, multiplier), _scale(blue, multiplier)


def passive_tick_deltas():
    rule = _rule("passive_tick", "red")
    return (rule["delta"] if rule else 0), 0


def hint_deltas(team):
    rule = _rule("hint_issued", team) or _rule("hint_issued", "any")
    if not rule:
        return 0, 0
    return (rule["delta"], 0) if team == "red" else (0, rule["delta"])


def rogue_nudge_deltas(team, direction):
    magnitude = 5 if direction == "support" else -5
    rule = _rule("rogue_nudge", team) or _rule("rogue_nudge", "any")
    delta = ((rule["delta"] if rule else magnitude) if direction == "support"
             else -abs(rule["delta"] if rule else magnitude))
    return (delta, 0) if team == "red" else (0, delta)


def recompute_session_scores(session_id, attacks=None, defences=None, rule_overrides=None):
    """从已提交账本重放当前纪元的所有计分事件（含人工与被动）。

    rule_overrides 是显式 what-if 沙盘：key 为 event_kind，value 为
    {"red": int, "blue": int}；不影响默认结果或任何数据库状态。
    """
    events = {e["id"]: e for e in db.list_events(session_id)}
    epoch = db.get_session(session_id)["score_epoch"] or 0
    rows = [row for row in db.list_score_ledger(session_id) if row["epoch"] == epoch]
    red = blue = 0
    breakdown = []
    for row in rows:
        overrides = (rule_overrides or {}).get(row["event_kind"], {})
        dr = int(overrides.get("red", row["red_delta"]))
        dbv = int(overrides.get("blue", row["blue_delta"]))
        red = max(0, min(100, red + dr))
        blue = max(0, min(100, blue + dbv))
        breakdown.append({
            "event_id": row["event_id"], "event_type": row["event_type"],
            "action": row["action"], "event_kind": row["event_kind"],
            "red_delta": dr, "blue_delta": dbv, "red_score": red, "blue_score": blue,
            "epoch": epoch, "ts": row["ts"], "reason": row["reason"],
        })
    legacy_events = [
        {"event_id": e["id"], "event_type": e["event_type"], "action": e["action"], "ts": e["ts"]}
        for e in events.values()
        if e["epoch"] == epoch and e["event_type"] in ("attack", "defence", "blocked", "hint")
        and e["id"] not in {row["event_id"] for row in rows}
    ]
    return {
        "red": red, "blue": blue, "breakdown": breakdown,
        "epoch": epoch, "scored_event_count": len(rows),
        "legacy_unverified_events": legacy_events,
        "algorithm": "ordered score_ledger deltas with 0..100 clamping after every event",
    }


def audit_score_consistency(session_id, attacks=None, defences=None):
    """完整复算与实时分比较；完整账本时正常应完全一致。"""
    live = db.get_state(session_id)
    recomputed = recompute_session_scores(session_id, attacks, defences)
    return {
        "live_red": live["red_score"], "live_blue": live["blue_score"],
        "discrete_red": recomputed["red"], "discrete_blue": recomputed["blue"],
        "recomputed_red": recomputed["red"], "recomputed_blue": recomputed["blue"],
        "consistent": (live["red_score"] == recomputed["red"]
                       and live["blue_score"] == recomputed["blue"]),
        "epoch": recomputed["epoch"],
        "scored_event_count": recomputed["scored_event_count"],
        "legacy_unverified_events": recomputed["legacy_unverified_events"],
        "breakdown": recomputed["breakdown"],
        "algorithm": recomputed["algorithm"],
        "note": "Replay includes attack, defence, hints, passive ticks, teacher adjustments and Rogue nudges.",
    }
