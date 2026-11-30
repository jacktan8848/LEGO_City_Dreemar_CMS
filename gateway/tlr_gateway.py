"""
======================================================================
  Dreemar AR Lego City — TLR MQTT Gateway
======================================================================

  Subscribes to TLR's MQTT broker, listens for attack events on the
  cwag/# topic, translates them into the rich JSON schema expected by
  Unity, and serves them via HTTP for EventListener.cs to consume.

  Architecture:
      TLR MQTT broker  ->  this gateway  ->  Unity EventListener.cs
      (172.16.10.93)       (translates)     (polls /status)

  Topic mapping — CONFIRMED from TLR Raspberry Pi source (on-site 2026-07-10):
      cwag/wind      -> POWER_STATION_ATTACK  (GPIO 17 on TLR Pi)
      cwag/coal      -> POWER_STATION_ATTACK  (GPIO 2)
      cwag/station   -> POWER_STATION_ATTACK  (GPIO 2, same as coal)
      cwag/grid2     -> POWER_STATION_ATTACK  (GPIO 3)
      cwag/hydro     -> WATER_ATTACK          (GPIO 27)
      cwag/transport -> (logged, out of scope) (GPIO 4)
      cwag/emergency -> (logged, out of scope) (GPIO 14)
      cwag/school    -> (logged, out of scope) (GPIO 20)

  Payload:
      "ON"  -> fire the matching attack event
      "OFF" -> fire CLEAR_ALL for that attack type

  Run with:
      pip install paho-mqtt
      python tlr_gateway.py
======================================================================
"""

import json
import time
import uuid
import threading
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import paho.mqtt.client as mqtt


# ─── Config ──────────────────────────────────────────────────────────
MQTT_BROKER     = "172.16.10.93"
MQTT_PORT       = 1883
MQTT_TOPIC      = "cwag/#"   # Also subscribes to Cwag/# — broker is Linux (case-sensitive)
MQTT_QOS        = 0
MQTT_KEEPALIVE  = 60

HTTP_HOST       = "0.0.0.0"
HTTP_PORT       = int(os.environ.get("GATEWAY_PORT", "8080"))

# Topics that map to electricity attacks
POWER_TOPICS = {"station", "grid2", "coal", "wind"}
# Topics that map to water attacks
WATER_TOPICS = {"hydro"}


# ─── Event queue (shared between MQTT thread and HTTP thread) ────────
# Events are kept for EVENT_TTL seconds and delivered once per client
# device (tracked by IP), so multiple Unity devices (iPad + VR headset)
# polling /status each receive every event, and rapid-fire events
# (e.g. a multi-target attack) are not overwritten before delivery.
EVENT_TTL = 15  # seconds an event stays available to devices that haven't seen it

recent_events = deque(maxlen=20)   # (event, queued_at)
consumed_by_ip = {}                # client ip -> set of delivered eventIds
event_lock = threading.Lock()


def queue_event(event):
    """Make an event available to every polling Unity device."""
    with event_lock:
        recent_events.append((event, time.time()))


def next_event_for(ip):
    """Oldest event this device hasn't seen yet, or None. Purges expired."""
    now = time.time()
    with event_lock:
        while recent_events and now - recent_events[0][1] > EVENT_TTL:
            recent_events.popleft()
        current_ids = {e["eventId"] for e, _ in recent_events}
        seen = consumed_by_ip.setdefault(ip, set())
        seen.intersection_update(current_ids)  # drop ids for expired events
        for event, _ in recent_events:
            if event["eventId"] not in seen:
                seen.add(event["eventId"])
                return event
    return None


# ─── Event templates matching the proposal schema (v1.0) ─────────────
def build_power_event(severity="HIGH", topic_keyword="station"):
    return {
        "eventId":  str(uuid.uuid4()),
        "type":     "POWER_STATION_ATTACK",
        "severity": severity,
        "source":   f"TLR_RANGE/{topic_keyword}",
        "ts":       datetime.now(timezone.utc).isoformat(),
        "geo": [
            {"anchorId": "SUBSTATION_A", "weight": 0.7},
            {"anchorId": "CBD_FEEDER_1", "weight": 0.3}
        ],
        "meta": {
            "team":     "RED",
            "note":     f"power_compromise_{topic_keyword}",
            "advisory": "Stay clear of downed lines"
        }
    }


def build_water_event(severity="HIGH", topic_keyword="hydro"):
    return {
        "eventId":  str(uuid.uuid4()),
        "type":     "WATER_ATTACK",
        "severity": severity,
        "source":   f"TLR_RANGE/{topic_keyword}",
        "ts":       datetime.now(timezone.utc).isoformat(),
        "geo": [
            {"anchorId": "WTR_PLANT",  "weight": 0.7},
            {"anchorId": "RES_ZONE_A", "weight": 0.3}
        ],
        "meta": {
            "team":     "RED",
            "note":     f"water_compromise_{topic_keyword}",
            "advisory": "Boil water immediately"
        }
    }


def build_clear_event():
    return {
        "eventId":  str(uuid.uuid4()),
        "type":     "CLEAR_ALL",
        "severity": "NONE",
        "source":   "TLR_RANGE",
        "ts":       datetime.now(timezone.utc).isoformat(),
        "geo":      [],
        "meta":     {"note": "all_clear"}
    }


# ─── MQTT callbacks ──────────────────────────────────────────────────
def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print(f"[MQTT] Connected to {MQTT_BROKER}:{MQTT_PORT}")
        print(f"[MQTT] Subscribing to topic: {MQTT_TOPIC}")
        client.subscribe(MQTT_TOPIC, qos=MQTT_QOS)
        # Also subscribe with capital C — Linux MQTT broker is case-sensitive
        # Supervisor confirmed topic may be "Cwag/wind" not "cwag/wind"
        client.subscribe("Cwag/#", qos=MQTT_QOS)
        print(f"[MQTT] Also subscribing to: Cwag/#")
    else:
        print(f"[MQTT] Connection failed with code {rc}")


def on_disconnect(client, userdata, rc):
    print(f"[MQTT] Disconnected (code {rc}) — attempting reconnect...")


def on_message(client, userdata, msg):
    # Parse topic: "cwag/station" -> keyword = "station"
    topic_parts = msg.topic.split("/")
    if len(topic_parts) < 2:
        return
    keyword = topic_parts[1].lower()

    # Parse payload: "ON" or "OFF"
    try:
        payload = msg.payload.decode().strip().upper()
    except Exception as e:
        print(f"[MQTT] Could not decode payload on {msg.topic}: {e}")
        return

    # Filter out topics outside the contract scope
    if keyword not in POWER_TOPICS and keyword not in WATER_TOPICS:
        print(f"[SCOPE] Ignored out-of-scope topic: {msg.topic} = {payload}")
        return

    print(f"[MQTT] Received: {msg.topic} = {payload}")

    # Translate to Unity event
    event = None
    if payload == "ON":
        if keyword in POWER_TOPICS:
            event = build_power_event(severity="HIGH", topic_keyword=keyword)
            print(f"[TRANSLATE] -> POWER_STATION_ATTACK ({keyword})")
        elif keyword in WATER_TOPICS:
            event = build_water_event(severity="HIGH", topic_keyword=keyword)
            print(f"[TRANSLATE] -> WATER_ATTACK ({keyword})")
    elif payload == "OFF":
        event = build_clear_event()
        print(f"[TRANSLATE] -> CLEAR_ALL")
    else:
        print(f"[MQTT] Unknown payload value: {payload}")
        return

    # Store for Unity to pick up
    queue_event(event)


# ─── HTTP server (Unity polls this) ──────────────────────────────────
class GatewayHTTPHandler(BaseHTTPRequestHandler):

    def _send_json(self, code, obj):
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin",  "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode())

    def _queue_event(self, event):
        """Store an event for Unity devices to pick up on their next /status poll."""
        queue_event(event)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin",  "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        # /status -> each Unity device polls this every second; every device
        # receives every event exactly once (tracked per client IP)
        if self.path == "/status":
            event_to_send = next_event_for(self.client_address[0])

            if event_to_send is not None:
                self._send_json(200, event_to_send)
            else:
                self._send_json(200, {
                    "status":  "online",
                    "version": "1.1.0",
                    "mqtt":    True,
                    "broker":  f"{MQTT_BROKER}:{MQTT_PORT}"
                })

        # Manual test endpoints (same as old mock emitter)
        elif self.path == "/fire/power":
            event = build_power_event(severity="HIGH", topic_keyword="manual")
            self._queue_event(event)
            self._send_json(200, event)
            print("[HTTP] Manual /fire/power triggered")

        elif self.path == "/fire/water":
            event = build_water_event(severity="HIGH", topic_keyword="manual")
            self._queue_event(event)
            self._send_json(200, event)
            print("[HTTP] Manual /fire/water triggered")

        elif self.path == "/fire/clear":
            event = build_clear_event()
            self._queue_event(event)
            self._send_json(200, event)
            print("[HTTP] Manual /fire/clear triggered")

        else:
            self._send_json(200, {
                "message": "Dreemar TLR Gateway running",
                "routes": {
                    "/status":      "Unity polling endpoint (returns events when available)",
                    "/fire/power":  "Manual fire POWER_STATION_ATTACK",
                    "/fire/water":  "Manual fire WATER_ATTACK",
                    "/fire/clear":  "Manual fire CLEAR_ALL",
                    "/announce":    "POST {text, severity} -> custom TV announcement"
                }
            })

    def do_POST(self):
        # /announce -> custom TV announcement pushed to Unity's TVAnnouncerUI
        if self.path == "/announce":
            try:
                content_length = int(self.headers.get("Content-Length", 0))
                raw  = self.rfile.read(content_length) if content_length else b"{}"
                body = json.loads(raw)
            except (ValueError, json.JSONDecodeError):
                self._send_json(400, {"ok": False, "error": "invalid JSON body"})
                return

            event = {
                "eventId":  str(uuid.uuid4()),
                "type":     "ANNOUNCEMENT",
                "severity": body.get("severity", "LOW"),
                "source":   "CMS",
                "ts":       datetime.now(timezone.utc).isoformat(),
                "geo":      [],
                "meta": {
                    "advisory": body.get("text", ""),
                    "note":     "cms_announcement"
                }
            }
            self._queue_event(event)
            self._send_json(200, {"ok": True})
            print(f"[HTTP] /announce ({event['severity']}): {event['meta']['advisory'][:60]}")
        else:
            self._send_json(404, {"ok": False, "error": "unknown route"})

    # Silence default HTTP logging (we use our own)
    def log_message(self, format, *args):
        return


def run_http_server():
    server = HTTPServer((HTTP_HOST, HTTP_PORT), GatewayHTTPHandler)
    print(f"[HTTP] Listening on http://{HTTP_HOST}:{HTTP_PORT}")
    print(f"[HTTP] Unity should poll http://localhost:{HTTP_PORT}/status")
    server.serve_forever()


# ─── Main ────────────────────────────────────────────────────────────
def main():
    print("=" * 60)
    print("  Dreemar TLR MQTT Gateway")
    print("  Version 1.0.0")
    print("=" * 60)
    print(f"  Broker:   {MQTT_BROKER}:{MQTT_PORT}")
    print(f"  Topic:    {MQTT_TOPIC}")
    print(f"  QoS:      {MQTT_QOS}")
    print(f"  HTTP:     http://{HTTP_HOST}:{HTTP_PORT}")
    print()
    print(f"  In-scope POWER topics: {', '.join(sorted(POWER_TOPICS))}")
    print(f"  In-scope WATER topics: {', '.join(sorted(WATER_TOPICS))}")
    print("=" * 60)

    # Start HTTP server in background. Non-daemon so the /status endpoint Unity
    # polls stays alive even if MQTT never connects (broker offline / no Tailscale).
    http_thread = threading.Thread(target=run_http_server, daemon=False)
    http_thread.start()

    # Start MQTT client (blocks)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id=f"dreemar-gateway-{uuid.uuid4().hex[:8]}")
    client.on_connect    = on_connect
    client.on_disconnect = on_disconnect
    client.on_message    = on_message

    # The CMS drives attacks over HTTP, so the gateway must keep serving on
    # :8080 even when the broker is unreachable (off the war-games LAN, no
    # Tailscale, or CWAG offline). connect_async + retry_first_connection keeps
    # retrying the broker in the background instead of crashing; the HTTP server
    # keeps running regardless. Only physical TLR hardware events need the broker.
    try:
        client.connect_async(MQTT_BROKER, MQTT_PORT, MQTT_KEEPALIVE)
        client.loop_forever(retry_first_connection=True)
    except KeyboardInterrupt:
        print("\n[MAIN] Shutting down...")
        client.disconnect()
    except Exception as e:
        print(f"[MAIN] MQTT loop error: {e}")
        print("[MAIN] Broker unreachable — continuing to serve HTTP on :8080 without it.")
        try:
            http_thread.join()   # keep the HTTP server (and the process) alive
        except KeyboardInterrupt:
            print("\n[MAIN] Shutting down...")


if __name__ == "__main__":
    main()
