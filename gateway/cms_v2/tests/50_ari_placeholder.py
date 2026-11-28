# -*- coding: utf-8 -*-
"""50 — CMS-068 ARI 未来接口占位：显式 hook、placeholder 模式、无 live ARI、文档化契约。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import system_service

app, db = bootstrap()
clients = make_clients(app)
admin, teacher, red = clients["admin"], clients["teacher"], clients["red"]
fails = []

# ── 占位适配器：显式 placeholder 模式，调用不执行 live ARI ──────────
adapter = system_service.AriAdapterPlaceholder()
check(fails, "068 占位模式标记 placeholder", adapter.MODE == "placeholder")
check(fails, "068 占位默认未启用", adapter.enabled is False)
result = adapter.suggest(1, {"foo": "bar"})
check(fails, "068 suggest 显式未实现(无 live ARI)",
      result["implemented"] is False and result["mode"] == "placeholder")

# ── 契约文档化：未来接口边界清晰（advisory、不自动执行、无外部API）──
contract = adapter.describe_contract()
check(fails, "068 契约含 suggest 接口", any("suggest" in k for k in contract))
check(fails, "068 契约声明 advisory 不自动执行",
      "advisory" in contract.get("mode", ""))
check(fails, "068 契约声明无外部 API",
      "no external api" in contract.get("data", "").lower())
check(fails, "068 契约标记 placeholder 交付状态",
      "placeholder" in contract.get("status", ""))

# ── 端点：契约可读（教师/管理员）、suggest 仅管理员、占位返回 ─────────
r = teacher.get("/api/admin/ari/contract")
check(fails, "068 教师可读 ARI 契约", r.status_code == 200 and r.get_json()["ok"])
check(fails, "068 契约端点 mode=placeholder", r.get_json()["mode"] == "placeholder")
r = admin.post("/api/admin/ari/suggest", json={"session_id": 1, "context": {}})
check(fails, "068 suggest 端点返回占位结果",
      r.status_code == 200 and r.get_json()["result"]["implemented"] is False)
# 学生无权访问 ARI 管理接口
check(fails, "068 学生访问 ARI 契约被 403",
      red.get("/api/admin/ari/contract").status_code == 403)

# ── ARI 占位说明文档存在（CMS-068 交付证据）────────────────────────
docs = Path(__file__).resolve().parent.parent.parent.parent / "docs"
ari_docs = list(docs.glob("*ARI*")) + list(docs.glob("*ari*placeholder*"))
check(fails, "068 存在 ARI 占位说明文档", len(ari_docs) >= 1)

print(f"\n[50] CMS-068 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
