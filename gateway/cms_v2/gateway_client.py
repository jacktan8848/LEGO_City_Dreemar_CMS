"""
  Dreemar CMS — HTTP client for the TLR gateway (tlr_gateway.py)

  原 gateway/tlr_gateway.py 保持零改动。本客户端只做向后兼容 HTTP 调用，
  成功响应与可恢复错误分别记录到 CMS 诊断存储。外部 schema/凭证未到位时
  继续使用 mock 模拟，不把网络失败误称为 live 消息成功。
"""
import requests

GATEWAY_URL = "http://localhost:8080"
TIMEOUT = 2


def _success():
    import database as db
    db.record_gateway_success()


def _failure(path, error):
    import database as db
    db.record_system_error(
        "gateway", type(error).__name__ if error else "HTTPError",
        f"{path}: gateway request failed; local classroom play remains available",
    )
    print(f"[GATEWAY] {path} failed: {error or 'non-success response'}")


def _request(method, path, **kwargs):
    try:
        response = requests.request(method, f"{GATEWAY_URL}{path}", timeout=TIMEOUT, **kwargs)
        if response.ok:
            _success()
            return True
        _failure(path, f"HTTP {response.status_code}")
        return False
    except requests.RequestException as error:
        _failure(path, error)
        return False


def _get(path):
    return _request("GET", path)


def fire_power_attack(severity="HIGH"):
    # Gateway fires at HIGH; CMS tracks the effective severity itself.
    return _get("/fire/power")


def fire_water_attack(severity="HIGH"):
    return _get("/fire/water")


def fire_clear():
    return _get("/fire/clear")


def fire_multi_attack(severity="HIGH"):
    ok_power = fire_power_attack(severity)
    ok_water = fire_water_attack(severity)
    return ok_power and ok_water


def trigger_announcement(text, severity="LOW"):
    return _request("POST", "/announce", json={"text": text, "severity": severity})
