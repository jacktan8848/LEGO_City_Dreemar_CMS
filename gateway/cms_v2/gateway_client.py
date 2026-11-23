"""
======================================================================
  Dreemar CMS — HTTP client for the TLR gateway (tlr_gateway.py)
======================================================================

  The gateway runs on the same Windows PC as the CMS (port 8080) and
  is the ONLY integration point with the Unity AR app: the gateway
  queues an event and Unity's EventListener.cs picks it up on its
  next /status poll.

  Every call is fire-and-forget with a short timeout; if the gateway
  is down the CMS keeps working (the game logic still runs, only the
  AR effects are skipped) and the failure is reported back so it can
  be logged and shown to the trainer.
======================================================================
"""

import requests

GATEWAY_URL = "http://localhost:8080"
TIMEOUT = 2


def _get(path):
    try:
        r = requests.get(f"{GATEWAY_URL}{path}", timeout=TIMEOUT)
        return r.ok
    except requests.RequestException as e:
        print(f"[GATEWAY] GET {path} failed: {e}")
        return False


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
    try:
        r = requests.post(
            f"{GATEWAY_URL}/announce",
            json={"text": text, "severity": severity},
            timeout=TIMEOUT,
        )
        return r.ok
    except requests.RequestException as e:
        print(f"[GATEWAY] POST /announce failed: {e}")
        return False
