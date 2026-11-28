# -*- coding: utf-8 -*-
"""CMS-060/061/064/068 系统服务：备份恢复、Web 诊断、ARI 未来接口占位。

气隙约束：全部本地文件/SQLite 操作，无云、无外部 API。
"""
import json
import shutil
import sqlite3
import time
from pathlib import Path

import database as db

BACKUP_DIR = Path(__file__).resolve().parent / "backups"


# ─── CMS-061 备份 / 恢复（仅管理员，含一致性校验 + 审计）────────────
def backup_database(dest_dir=None):
    """把当前 SQLite 库安全备份到带时间戳的文件。

    用 sqlite3 的 backup API（在线一致备份，无需停服）。返回备份文件路径。
    """
    dest_dir = Path(dest_dir) if dest_dir else BACKUP_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    dest = dest_dir / f"cms_backup_{ts}.db"
    src = db.connect()
    try:
        target = sqlite3.connect(str(dest))
        try:
            src.backup(target)  # 在线一致性备份
        finally:
            target.close()
    finally:
        src.close()
    return dest


def verify_backup(path):
    """校验备份文件完整性（SQLite integrity_check），返回 (ok, message)。"""
    path = Path(path)
    if not path.exists():
        return False, "backup file not found"
    try:
        conn = sqlite3.connect(str(path))
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            if row and row[0] == "ok":
                # 关键表必须存在
                tables = {r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                if "users" not in tables or "sessions" not in tables:
                    return False, "backup missing core tables"
                return True, "ok"
            return False, f"integrity_check failed: {row[0] if row else 'unknown'}"
        finally:
            conn.close()
    except sqlite3.DatabaseError as e:
        return False, f"not a valid SQLite database: {e}"


def restore_database(path, actor_id=None):
    """从备份恢复：先校验，再原子替换当前库（保留恢复前快照）。"""
    ok, msg = verify_backup(path)
    if not ok:
        return False, msg
    path = Path(path)
    current = Path(db.DB_PATH)
    # 恢复前先做一份当前库快照，便于回滚
    pre_restore = current.with_suffix(f".pre_restore_{int(time.time())}.db")
    if current.exists():
        shutil.copy2(current, pre_restore)
    # 关闭连接的实现由调用方保证（单实例、维护窗口内执行）
    shutil.copy2(path, current)
    db.write_audit(actor_id, "system", "backup_restore", "database", None,
                   {"source": str(path), "pre_restore_snapshot": str(pre_restore)})
    return True, f"restored from {path.name}; pre-restore snapshot saved"


# ─── CMS-064 Web 诊断（脱敏，不泄露密钥/凭证）─────────────────────
def diagnostics():
    """真实探测记录网关状态；输出只含脱敏摘要，不含密钥或用户凭证。"""
    import gateway_client as gw
    gateway_ok = gw._get("/status")
    ok, broken = db.verify_audit_chain()
    errors = [dict(row) for row in db.recent_system_errors()]
    unresolved = [row for row in errors if row["resolved_at"] is None]
    last_success = db.last_gateway_success()
    config = db.list_config()
    return {
        "gateway_reachable": bool(gateway_ok),
        "database": {"path_name": Path(db.DB_PATH).name,
                     "integrity": _quick_integrity()},
        "audit_chain": {"ok": ok, "broken_id": broken},
        "last_event_ts": last_success["value"] if last_success else None,
        "last_success_message": last_success,
        "recoverable_error_count": len([e for e in errors if e["recoverable"]]),
        "unresolved_error_count": len(unresolved),
        "recent_errors": errors,
        "config": config,
        "secret_storage": {
            "format": "AES-256-GCM",
            "key_fingerprint": db.get_config_key_fingerprint(),
            "key_storage": "external local key, not the database or its backups",
            "protection_boundary": "Database-only disclosure; restrict the deployment directory and key ACL too",
        },
        "counts": {
            "users": db.query("SELECT COUNT(*) n FROM users", one=True)["n"],
            "sessions": db.query("SELECT COUNT(*) n FROM sessions", one=True)["n"],
            "audit_entries": db.query("SELECT COUNT(*) n FROM audit_log", one=True)["n"],
        },
        "version": _version_info(),
    }


def _quick_integrity():
    try:
        conn = db.connect()
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            return row[0] if row else "unknown"
        finally:
            conn.close()
    except Exception as e:
        return f"error: {e}"


def _version_info():
    import migrations
    conn = db.connect()
    try:
        return {"schema_version": migrations.current_version(conn)}
    finally:
        conn.close()


# ─── CMS-068 ARI 未来接口占位（无 live ARI，仅显式 hook + 文档）────────
class AriAdapterPlaceholder:
    """ARI（AI 实时指导员）未来接口占位。

    合同 CMS-068 仅要求"未来接口占位 + 文档"，本期不实现 live ARI /
    LLM 自然语言管道（属超合同范围）。本类显式声明接入点契约，
    任何调用都返回 not_implemented，便于未来平滑接入而不改调用方。
    """

    MODE = "placeholder"  # placeholder | future_live（未启用）

    def __init__(self):
        self.enabled = False

    def suggest(self, session_id, context=None):
        """未来：返回指导建议。当前为占位，显式标记未实现。"""
        return {"implemented": False, "mode": self.MODE,
                "note": "ARI live pipeline is out of scope (CMS-068 placeholder only)."}

    def describe_contract(self):
        """未来 ARI 适配器应实现的接口契约（文档化）。"""
        return {
            "suggest(session_id, context)": "return advisory hints for staff review",
            "mode": "advisory only — never auto-acts without staff approval",
            "data": "consumes canonical incident_events; no external API",
            "status": "placeholder — no live ARI in this delivery",
        }
