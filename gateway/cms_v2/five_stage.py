# -*- coding: utf-8 -*-
"""CMS-055 可选五段计时自动升级（默认关闭）。

合同要点（CT13）：
  * 教师可开关（app_config.five_stage_timer_enabled，默认 0）。
  * 随会话进行按"经过时间占比"在五个等级间自动提升威胁 stage(0..5)，
    用于在无双实时操作员时也能推进演练强度。
  * 关键约束（1D.3 优先级）：蓝方的"有效防守清除"（emergency_response /
    isolate_system 等）优先于计时推进 —— 若当前无活跃攻击（已被清除）或
    处于隔离态，五段计时不得重新激活攻击，仅推进一个"威胁水位"标记。

本模块只做状态判定与 stage 计算，不直接动 scenario_state.active_attack；
真正的攻击注入仍由红队/Rogue 触发，五段计时提供"应达到的强度上限"供
前端提示与（A 类）自动编排参考，B 类不越权复活已清除的攻击。
"""

# 五段阈值：会话进度占比 -> 目标 stage
STAGE_THRESHOLDS = [(0.0, 1), (0.2, 2), (0.4, 3), (0.6, 4), (0.8, 5)]


def target_stage(elapsed_seconds, planned_seconds):
    """按已进行时间占比返回应达到的五段 stage(1..5)。"""
    if not planned_seconds or planned_seconds <= 0:
        return 1
    ratio = max(0.0, min(1.0, elapsed_seconds / planned_seconds))
    stage = 1
    for threshold, lvl in STAGE_THRESHOLDS:
        if ratio >= threshold:
            stage = lvl
    return stage


def effective_stage(sess, state, elapsed_seconds, planned_seconds):
    """综合防守优先级，返回应展示的 stage。

    若蓝方已清除活跃攻击（active_attack 为空），威胁水位仍随时间推进，
    但不越权把 stage 转化为新的攻击 —— 由调用方决定如何呈现。
    """
    base = target_stage(elapsed_seconds, planned_seconds)
    # 蓝方近期有效清除后，给一个"喘息"上限，避免计时立即顶回最高档
    if not state["active_attack"]:
        return min(base, 3)
    return base
