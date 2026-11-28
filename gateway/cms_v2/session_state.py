# -*- coding: utf-8 -*-
"""
======================================================================
  Dreemar CMS — 训练会话状态机与难度/过期策略（CMS-007~015）
======================================================================

  严格状态机（CMS-008 状态迁移白名单 / CMS-013 复位）：
      waiting ──start──▶ active ──pause──▶ paused
        ▲                  │  ▲              │
        │                  │  └──resume──────┘
        │                  ▼
        └────reset────  ended （终态；reset 显式回到 waiting）

  规则：
    * 只有 active 才允许攻防/提示/公告等玩法动作（等候室守卫 CMS-009）；
    * ended 为终态，除显式 reset 外不接受任何玩法/状态转移；
    * 非法转移抛出 IllegalTransition，由路由层转 409 并写审计。

  全部为纯函数/纯数据，不直接访问网络，便于离线单测。
"""


class IllegalTransition(Exception):
    """非法状态转移（HTTP 409 语义）。"""

    def __init__(self, frm, to, reason=""):
        self.frm = frm
        self.to = to
        self.reason = reason
        super().__init__(f"illegal transition {frm} -> {to}: {reason}")


# 允许的状态转移表（不含 reset，reset 单独授权）
TRANSITIONS = {
    "waiting": {"active"},                 # 开始
    "active":  {"paused", "ended"},        # 暂停 / 结束
    "paused":  {"active", "ended"},        # 恢复 / 结束
    "ended":   set(),                      # 终态
}

WAITING, ACTIVE, PAUSED, ENDED = "waiting", "active", "paused", "ended"

# 等候室（waiting）下必须被拦截的玩法动作类别（CMS-009）
LOBBY_BLOCKED_ACTIONS = {
    "attack", "defence", "hint", "announce", "complication",
    "rogue_severity", "rogue_security", "rogue_nudge",
}


def can_transition(frm, to):
    return to in TRANSITIONS.get(frm, set())


def assert_transition(frm, to):
    """校验转移合法性，非法则抛 IllegalTransition。"""
    if frm == to:
        return  # 幂等：重复设置同状态视为无操作，不报错
    if not can_transition(frm, to):
        raise IllegalTransition(frm, to, "not in allowed transition table")


def can_reset(sess):
    """CMS-010 显式复位：仅教师/管理员触发；ended/waiting/active/paused 均可，
    但必须显式调用 reset，绝不自动重启。"""
    return sess is not None


def assert_lobby_guard(session_status, action):
    """CMS-009 等候室守卫：非 active 会话禁止玩法动作。"""
    if action in LOBBY_BLOCKED_ACTIONS and session_status != ACTIVE:
        raise IllegalTransition(
            session_status, action,
            f"action '{action}' blocked while session is '{session_status}' (only active sessions play)",
        )


# ─── 难度 profile（CMS-011）─────────────────────────────────────────
# 集中管理三档难度的默认参数；既有 TICK_INTERVALS / DIFFICULTY_SEVERITY
# 与 app.py 保持 1:1，不改变现有游戏精确数值。
DIFFICULTY_PROFILES = {
    "easy": {
        "label": "Easy",
        "default_severity": "MEDIUM",
        "tick_interval_seconds": 10,   # 被动红分间隔
        "max_simultaneous_targets": 1,
        "tools_per_team": 11,
        "security_strength": 3,
        "recovery_speed": 3,
        "hint_budget": 8,
    },
    "medium": {
        "label": "Medium",
        "default_severity": "HIGH",
        "tick_interval_seconds": 5,
        "max_simultaneous_targets": 2,
        "tools_per_team": 7,
        "security_strength": 2,
        "recovery_speed": 2,
        "hint_budget": 5,
    },
    "hard": {
        "label": "Hard",
        "default_severity": "CRITICAL",
        "tick_interval_seconds": 3,
        "max_simultaneous_targets": 3,
        "tools_per_team": 3,
        "security_strength": 1,
        "recovery_speed": 1,
        "hint_budget": 3,
    },
}


# DIFFICULTY_PROFILES 保留为全新库的默认播种值；运行时不得绕过数据库使用。

def get_difficulty_profile(difficulty):
    """读取 CMS-011 独立持久化难度档；无数据库的纯状态机测试使用默认值。"""
    if difficulty not in DIFFICULTY_PROFILES:
        raise ValueError(f"unknown difficulty: {difficulty}")
    import database as db
    return db.get_difficulty_profile(difficulty)


def validate_difficulty_profile(data):
    """校验所有独立可编辑字段，避免字符串/None 在 ticker 中触发异常。"""
    fields = (
        ("label", None, None),
        ("default_severity", None, None),
        ("tick_interval_seconds", 1, 600),
        ("max_simultaneous_targets", 1, 3),
        ("tools_per_team", 3, 11),
        ("security_strength", 1, 3),
        ("recovery_speed", 1, 3),
        ("hint_budget", 1, 50),
    )
    missing = [key for key, _lo, _hi in fields if key not in data]
    if missing:
        raise ValueError("missing difficulty fields: " + ", ".join(missing))
    label = str(data["label"]).strip()
    if not label or len(label) > 40:
        raise ValueError("label must contain 1-40 characters")
    if data["default_severity"] not in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
        raise ValueError("default_severity must be LOW, MEDIUM, HIGH or CRITICAL")
    result = {"label": label, "default_severity": data["default_severity"]}
    for key, lo, hi in fields[2:]:
        try:
            value = int(data[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} must be a number") from exc
        if not lo <= value <= hi:
            raise ValueError(f"{key} must be {lo}-{hi}")
        result[key] = value
    return result


# ─── 会话扩展参数枚举（CMS-007/014）────────────────────────────────
SCENARIO_TYPES = ("POWER_STATION_ATTACK", "WATER_ATTACK", "MIXED")
FREQUENCY_LEVELS = ("low", "medium", "high")
STRENGTH_LEVELS = ("low", "medium", "high")
# 至少 4 种突发/并发症触发条件（CMS-034 并发症目录与此呼应）
COMPLICATION_TRIGGERS = ("manual", "storm", "network_outage", "traffic", "emergency")

# 五个 AR 攻击点位为固定约束常量，不随"同时靶标上限"变化（CMS-014）
AR_SITE_IDS = ("W1", "W2", "W3", "W4", "W5", "P1", "P2", "P3", "P4", "P5")


def validate_session_extensions(class_identifier=None, scenario_type=None,
                                planned_red=None, planned_blue=None,
                                expiry_rule=None, attack_frequency=None,
                                attack_strength=None, complication_trigger=None):
    """校验会话扩展字段，返回清洗后的 dict；非法值抛 ValueError。"""
    out = {}
    if class_identifier is not None:
        out["class_identifier"] = class_identifier.strip() or None
    if scenario_type is not None:
        if scenario_type and scenario_type not in SCENARIO_TYPES:
            raise ValueError("invalid scenario_type")
        out["scenario_type"] = scenario_type or None
    for key, val in (("planned_red", planned_red), ("planned_blue", planned_blue)):
        if val is not None and val != "":
            iv = int(val)
            if not 0 <= iv <= 50:
                raise ValueError(f"{key} must be 0-50")
            out[key] = iv
        elif val == "":
            out[key] = None
    if expiry_rule is not None:
        if expiry_rule not in EXPIRY_RULES:
            raise ValueError("invalid expiry_rule")
        out["expiry_rule"] = expiry_rule
    if attack_frequency is not None:
        if attack_frequency and attack_frequency not in FREQUENCY_LEVELS:
            raise ValueError("invalid attack_frequency")
        out["attack_frequency"] = attack_frequency or None
    if attack_strength is not None:
        if attack_strength and attack_strength not in STRENGTH_LEVELS:
            raise ValueError("invalid attack_strength")
        out["attack_strength"] = attack_strength or None
    if complication_trigger is not None:
        if complication_trigger and complication_trigger not in COMPLICATION_TRIGGERS:
            raise ValueError("invalid complication_trigger")
        out["complication_trigger"] = complication_trigger or None
    return out


# ─── 会话过期规则（CMS-012）─────────────────────────────────────────
# end      : 到期即结束（默认，既有行为）
# freeze   : 到期自动暂停（冻结在 0），等待教师恢复/延长，不自动结束
# continue : 到期保持 active 并标记超时预警，仅教师手动结束
EXPIRY_RULES = ("end", "freeze", "continue")
GRACE_EXTENSION_SECONDS = 5 * 60  # 教师对 freeze 会话一次性延长 5 分钟


def expiry_due(sess, now=None):
    """判断会话计时是否到期（仅对设定了倒计时的会话有意义）。"""
    import time as _t
    now = now if now is not None else _t.time()
    remaining = sess["time_remaining_seconds"]
    if not sess["time_limit_minutes"] or remaining is None:
        return False
    return remaining <= 0


def apply_expiry_rule(sess, grant_extension=False):
    """返回到期后应切换到的状态与剩余秒数（不直接写库，由服务层执行）。

    返回 dict: {action: 'end'|'pause'|'hold'|'extend', target_status,
                remaining_seconds, reason}
    """
    rule = sess["expiry_rule"] or "end"
    if rule not in EXPIRY_RULES:
        rule = "end"
    if rule == "continue":
        return {"action": "hold", "target_status": "active",
                "remaining_seconds": 0,
                "reason": "continue: timer at zero, session stays active until trainer ends it"}
    if rule == "freeze":
        if grant_extension:
            return {"action": "extend", "target_status": "active",
                    "remaining_seconds": GRACE_EXTENSION_SECONDS,
                    "reason": "freeze: one grace extension granted by trainer"}
        return {"action": "pause", "target_status": "paused",
                "remaining_seconds": 0,
                "reason": "freeze: time expired, session auto-paused awaiting trainer"}
    return {"action": "end", "target_status": "ended", "remaining_seconds": 0,
            "reason": "end: time expired, session ends"}
