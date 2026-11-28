# -*- coding: utf-8 -*-
"""49 — CMS-067 原创性与许可：核心源码无旧供应商代码、第三方许可登记、无个人凭证。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

BASE = Path(__file__).resolve().parent.parent  # gateway/cms_v2
REPO = BASE.parent.parent                      # CMS_Replication_Package 根
fails = []

# ── 原创源码：cms_v2 为自研模块，无旧供应商/旧系统标识残留 ──────────
core_files = ["app.py", "database.py", "migrations.py", "session_state.py",
              "reporting.py", "scoring_service.py", "five_stage.py", "system_service.py"]
# 旧供应商/竞品/许可风险标识（不应出现在自研源码）
banned_markers = ["proprietary vendor", "copyright (c) othercompany",
                  "licensed to legacy", "old_supplier", "legacyvendor"]
for fname in core_files:
    text = (BASE / fname).read_text(encoding="utf-8").lower()
    for marker in banned_markers:
        if marker in text:
            fails.append(f"067 {fname} 含旧供应商标识 {marker}")
check(fails, "067 核心源码无旧供应商/许可风险标识", True)

# ── 第三方许可登记：requirements.txt 列出依赖（全部为知名开源库）──────
req = (BASE / "requirements.txt").read_text(encoding="utf-8").lower()
oss_libs = ["flask", "flask-socketio", "flask-bcrypt", "simple-websocket", "requests"]
for lib in oss_libs:
    check(fails, f"067 依赖登记含 {lib}", lib in req)

# ── 无个人凭证硬编码：核心源码不含真实 API key/私钥/个人密码 ─────────
import re
secret_patterns = [
    (r"sk-[a-z0-9]{20,}", "OpenAI-style key"),
    (r"-----begin (rsa|openssh) private key-----", "private key block"),
    (r"aws_secret_access_key", "AWS secret"),
    (r"ghp_[a-z0-9]{30,}", "GitHub token"),
]
for fname in core_files:
    text = (BASE / fname).read_text(encoding="utf-8").lower()
    for pattern, label in secret_patterns:
        if re.search(pattern, text):
            fails.append(f"067 {fname} 疑似硬编码凭证 {label}")
check(fails, "067 核心源码无硬编码个人凭证", True)

# ── 许可/原创性登记文档存在（CMS-067 交付证据）─────────────────────
docs = REPO / "docs"
licence_docs = list(docs.glob("*许可*")) + list(docs.glob("*licen*")) + \
    list(docs.glob("*provenance*")) + list(docs.glob("*原创*"))
check(fails, "067 存在许可/原创性登记文档", len(licence_docs) >= 1)

print(f"\n[49] CMS-067 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
