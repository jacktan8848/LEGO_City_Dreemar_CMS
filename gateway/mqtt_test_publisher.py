"""
======================================================================
  Dreemar AR — MQTT Test Publisher
======================================================================

  Simulates TLR's Raspberry Pi by publishing ON/OFF messages to the
  real MQTT broker at 172.16.10.93:1883.

  Use this to test the full pipeline without the live TLR range:
    1. Connect Tailscale
    2. Run tlr_gateway.py  (in a separate terminal)
    3. Run this script     (choose a topic to fire)
    4. Watch Unity respond

  Confirmed MQTT schema from TLR Raspberry Pi source (observed on-site):
  ┌──────────────┬──────────────────────┬──────────┬────────────────┐
  │ Topic        │ Maps to              │ GPIO pin │ In scope?      │
  ├──────────────┼──────────────────────┼──────────┼────────────────┤
  │ cwag/wind    │ POWER_STATION_ATTACK │ 17       │ ✅ YES         │
  │ cwag/coal    │ POWER_STATION_ATTACK │ 2        │ ✅ YES         │
  │ cwag/station │ POWER_STATION_ATTACK │ 2        │ ✅ YES         │
  │ cwag/grid2   │ POWER_STATION_ATTACK │ 3        │ ✅ YES         │
  │ cwag/hydro   │ WATER_ATTACK         │ 27       │ ✅ YES         │
  │ cwag/transport│ (future scope)      │ 4        │ ❌ ignored     │
  │ cwag/emergency│ (future scope)      │ 14       │ ❌ ignored     │
  │ cwag/school  │ (future scope)       │ 20       │ ❌ ignored     │
  └──────────────┴──────────────────────┴──────────┴────────────────┘

  Payload: "ON" fires the attack, "OFF" clears it.
  Broker:  172.16.10.93:1883  (VLAN 100, no auth, QoS 0)
======================================================================
"""

import paho.mqtt.client as mqtt
import time
import sys

BROKER = "172.16.10.93"
PORT   = 1883
QOS    = 0

# Confirmed topics from TLR Raspberry Pi script
TOPICS = {
    "1": ("cwag/wind",     "POWER_STATION_ATTACK — windmill (GPIO 17)"),
    "2": ("cwag/coal",     "POWER_STATION_ATTACK — coal plant (GPIO 2)"),
    "3": ("cwag/station",  "POWER_STATION_ATTACK — station (GPIO 2)"),
    "4": ("cwag/grid2",    "POWER_STATION_ATTACK — grid2 (GPIO 3)"),
    "5": ("cwag/hydro",    "WATER_ATTACK — hydro/water plant (GPIO 27)"),
    "6": ("cwag/transport","(out of scope) transport (GPIO 4)"),
    "7": ("cwag/emergency","(out of scope) emergency (GPIO 14)"),
    "8": ("cwag/school",   "(out of scope) school (GPIO 20)"),
}

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print(f"  ✓ Connected to {BROKER}:{PORT}")
    else:
        print(f"  ✗ Connection failed (code {rc}) — is Tailscale on?")
        sys.exit(1)

def publish(client, topic, payload):
    result = client.publish(topic, payload, qos=QOS)
    if result.rc == mqtt.MQTT_ERR_SUCCESS:
        print(f"  ✓ Published: {topic} = {payload}")
    else:
        print(f"  ✗ Publish failed (rc={result.rc})")

def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id="dreemar-test-publisher")
    client.on_connect = on_connect

    print()
    print("=" * 58)
    print("  Dreemar MQTT Test Publisher")
    print(f"  Broker: {BROKER}:{PORT}")
    print("=" * 58)
    print()
    print("  Connecting (make sure Tailscale is on)...")

    try:
        client.connect(BROKER, PORT, keepalive=10)
        client.loop_start()
        time.sleep(1.5)  # wait for on_connect
    except Exception as e:
        print(f"  ✗ Could not reach broker: {e}")
        print("    → Is Tailscale running? Can you ping 172.16.10.93?")
        sys.exit(1)

    while True:
        print()
        print("  Pick a topic to fire:")
        for k, (topic, desc) in TOPICS.items():
            print(f"    {k}) {topic:<22} {desc}")
        print()
        print("    q) Quit")
        print()

        choice = input("  Choice: ").strip().lower()

        if choice == "q":
            break

        if choice not in TOPICS:
            print("  Invalid choice.")
            continue

        topic, desc = TOPICS[choice]

        action = input(f"  Send ON or OFF for {topic}? [ON/OFF]: ").strip().upper()
        if action not in ("ON", "OFF"):
            print("  Must be ON or OFF.")
            continue

        publish(client, topic, action)
        print(f"  → tlr_gateway.py should translate this to the Unity AR event")

    client.loop_stop()
    client.disconnect()
    print()
    print("  Disconnected. Bye.")


if __name__ == "__main__":
    main()
