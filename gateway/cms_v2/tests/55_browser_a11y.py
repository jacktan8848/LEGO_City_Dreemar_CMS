# -*- coding: utf-8 -*-
"""55 — 真实 Chrome 中五角色 WCAG 2.1 A/AA 自动核查（不替代人工读屏/现场验收）。

依赖：本地 Chrome；验收时用临时 PYTHONPATH 安装 playwright 和 axe-playwright-python。
运行：py -3.11 tests/55_browser_a11y.py
每个角色使用独立 browser context 与隔离测试账号；不写开发数据库。
"""
import argparse
import functools
import json
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright
# axe 的 JavaScript 为 UTF-8；Windows 中文区域默认 GBK 需显式覆盖读取编码。
_path_read_text = Path.read_text
Path.read_text = functools.partialmethod(_path_read_text, encoding="utf-8")
from axe_playwright_python.sync_playwright import Axe
Path.read_text = _path_read_text

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap
import app as appmod

app, db = bootstrap()
app.config["TESTING"] = True


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5055 + 1)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    roles = [("admin", "dreemar_admin", "/admin/operations"),
             ("teacher", "teacher", "/teacher/operations"),
             ("teacher_dashboard", "teacher", "/teacher"),
             ("red", "red_team", "/red"), ("blue", "blue_team", "/blue"),
             ("rogue", "rogue_admin", "/rogue")]
    for name, role, _ in roles:
        db.create_user(f"a11y_{name}", "local-a11y-only", role, name)
    sid = None
    teacher = app.test_client()
    teacher.post("/login", data={"username": "a11y_teacher", "password": "local-a11y-only"})
    sid = teacher.post("/api/sessions", json={"name": "A11y browser", "tools_per_team": 11}).get_json()["session_id"]
    for name in ("red", "blue"):
        db.assign_participant(sid, db.get_user_by_username(f"a11y_{name}")["id"], name)
    teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
    server = threading.Thread(target=appmod.socketio.run,
                              kwargs={"app": app, "host": "127.0.0.1", "port": args.port,
                                      "debug": False, "use_reloader": False, "allow_unsafe_werkzeug": True,
                                      "log_output": False}, daemon=True)
    server.start()
    base = f"http://127.0.0.1:{args.port}"
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            if requests.get(base + "/login", timeout=1).status_code == 200:
                break
        except requests.RequestException:
            time.sleep(0.1)
    else:
        raise RuntimeError("a11y test server did not start")
    output = {"mode": "real local Chrome, automated WCAG 2.1 A/AA",
              "limitations": "Automated checks do not replace physical iPad, manual screen reader or classroom acceptance.",
              "started_at": datetime.now(timezone.utc).isoformat(), "pages": []}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        for name, role, path in roles:
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            page.goto(base + "/login")
            page.get_by_label("Username", exact=True).fill(f"a11y_{name}")
            page.get_by_label("Password", exact=True).fill("local-a11y-only")
            page.get_by_role("button", name="Sign in", exact=True).click()
            page.wait_for_url(lambda url: "/login" not in url)
            page.goto(base + path)
            page.wait_for_load_state("networkidle")
            axe = Axe()
            results = axe.run(page, options={"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]}})
            page.keyboard.press("Home")
            page.keyboard.press("Tab")
            skip_focus = page.evaluate("document.activeElement.classList.contains('skip-link')")
            page.keyboard.press("Enter")
            main_focus = page.evaluate("document.activeElement.id === 'main-content'")
            main_headings = page.locator("main h1").count()
            violations = [{"id": v["id"], "impact": v["impact"], "description": v["description"],
                           "nodes": [{"html": n["html"], "summary": n["failureSummary"]} for n in v["nodes"]]}
                          for v in results.response["violations"]]
            output["pages"].append({"role": role, "path": path, "status": "PASS" if not violations and skip_focus and main_focus and main_headings == 1 else "FAIL",
                                    "violation_count": len(violations), "violations": violations,
                                    "skip_link_first_tab": skip_focus, "main_focus_after_skip": main_focus,
                                    "main_h1_count": main_headings, "passes": len(results.response["passes"])})
            context.close()
        browser.close()
    output["pass"] = all(p["status"] == "PASS" for p in output["pages"])
    output["ended_at"] = datetime.now(timezone.utc).isoformat()
    text = json.dumps(output, ensure_ascii=False, indent=2)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if output["pass"] else 1


if __name__ == "__main__":
    sys.exit(run())
