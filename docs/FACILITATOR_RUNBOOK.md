# CWAG AR Lego City — Facilitator Runbook

**Version:** 0.1 — 2026-07-08  
**App:** Dreemar AR Lego City (Unity 6, AR Foundation)  
**Devices:** 2× Apple iPad Pro 12.9" 6th gen + 2× Viture Pro XR glasses  
**Scenario:** Gippsland TAFE Cyber War Games (CWAG)

---

## 1. Hardware Setup (pre-session, ~15 min)

### Network
1. Power on the **Nighthawk router** and confirm the `CWAG_CITY-WIFI` SSID is broadcasting on VLAN 100.
2. Connect your **facilitator laptop** to the same VLAN (wired or Wi-Fi).
3. Confirm MQTT broker is reachable: open a terminal and run  
   `ping 172.16.10.93` — you should see replies.

### Gateway (Python)
4. On your laptop, open a terminal in the project folder and start the gateway:
   ```
   cd gateway
   python tlr_gateway.py
   ```
   You should see `[Gateway] Listening on :8080` and `[Gateway] MQTT connected`.
5. Verify with: `curl http://localhost:8080/status` — expect `{"type": null, ...}`.

### iPads
6. Confirm both iPads show `CWAG_CITY-WIFI` as their connected network.
7. Sideload the app via USB-C if not already installed (see *Deploy* section).
8. Plug **Viture Pro XR glasses** into the USB-C port on each iPad.

### Lego City table
9. Place the **Lego City** on a stable surface with the electrical substation on the left and the water treatment plant on the right.
10. Ensure the **LegoCity image tracker target** is visible (taped flat on the table surface near the centre).

---

## 2. App Launch & AR Calibration

1. Open **AR Lego City** on the iPad.
2. Hold the iPad above the table and slowly pan across the **image tracker target** until you see AR content snap into place.
3. If the anchors look misaligned, tap **Calibrate** in the Trainer Console (top-right panel) and walk through the anchor adjustment flow.
4. Verify all four zone anchors are correct by triggering a LOW-severity test (see Section 4).

---

## 3. Trainer Console Overview

The **Trainer Console** appears as a dark panel at the top-right of the screen.

| Control | Action |
|---|---|
| **Fire Power** | Fires a POWER_STATION_ATTACK event at the current severity |
| **Fire Water** | Fires a WATER_ATTACK event at the current severity |
| **Clear All** | Stops all active VFX, audio, and UI panels |
| **Replay Last** | Re-fires the most recent event (new event ID bypasses throttle) |
| **Export Log** | Copies the session log file path to clipboard; shows it on-screen |
| **Severity slider** | Sets LOW / MEDIUM / HIGH for the next fire action |

---

## 4. Scenario Flow

### Typical scenario sequence
1. Set severity to **LOW** → Fire Power → observe smoke + arc flash + TV announcer.
2. Set severity to **MEDIUM** → Fire Power → bloom increases, TrainerConsole log updates.
3. Set severity to **HIGH** → Fire Power → fire VFX + Mayor's announcement overlay + siren audio + lens distortion.
4. Press **Clear All** → all effects fade out over ~1.5 seconds.
5. Set severity to **HIGH** → Fire Water → water plume + blue tint post-processing + boil-water hazard signs.
6. Press **Clear All**.

### Live MQTT mode (TLR Global cyberrange)
When the TLR simulator sends MQTT events:
- The gateway (`tlr_gateway.py`) receives them and translates to the app's HTTP endpoint.
- The app polls `/status` every second and fires events automatically.
- The Trainer Console can still override via manual buttons at any time.

---

## 5. Session Log Export

At the end of each session:
1. Tap **Export Log** in the Trainer Console.
2. The log file path appears in the on-screen log and is copied to the clipboard.
3. On iPad: open the **Files** app, navigate to the path shown (under **On My iPad → AR Lego City**), and AirDrop or email `session_log.txt` to yourself.

The log contains timestamped entries for every event fired, every replay, and every clear.

---

## 6. Accessibility Options

These are toggled in code (Inspector or runtime); ask the developer to expose them in the console if needed.

- **Reduced Motion** — disables all VFX (particles, fire); audio and UI still run.
- **High Contrast** — swaps TVAnnouncerUI colours to high-contrast accessible palette.

---

## 7. Troubleshooting

| Symptom | Fix |
|---|---|
| AR content not appearing | Re-scan the image tracker target. Ensure good lighting — avoid direct sunlight on the table. |
| MQTT events not triggering | Check gateway is running (`curl http://localhost:8080/status`). Confirm iPad is on VLAN 100. |
| Audio not playing | Ensure iPad is not on silent. Check app volume. Re-launch the app. |
| VFX anchors in wrong position | Use the Calibrate button. Fine-tune AnchorManager offsets in the Unity Inspector if needed. |
| Mayor announcement not showing | Mayor's overlay is HIGH severity only. Set slider to HIGH before firing. |
| Export Log shows no file path | Session log is written to `Application.persistentDataPath`. On iPad: **On My iPad → AR Lego City**. |
| App crashes on launch | Ensure Viture glasses are connected before opening the app. If crash persists, re-sideload. |

---

## 8. Deployment (USB-C Sideload)

Requires Apple Developer account credentials from Dreemar (confirm before Week 6).

1. Open **Unity → Build Settings** → select **iOS**.
2. Click **Build** → choose output folder.
3. Open the `.xcodeproj` in Xcode.
4. Connect iPad via USB-C → select the device in Xcode.
5. Set **Signing & Capabilities** to the Dreemar developer certificate.
6. Click **Run** (⌘R). Xcode installs and launches.
7. On iPad: **Settings → General → VPN & Device Management** → trust the certificate.

---

## 9. Gateway Quick Reference

```
# Start gateway
cd gateway && python tlr_gateway.py

# Manual test endpoints (no TLR hardware needed)
curl http://localhost:8080/fire/power?severity=HIGH
curl http://localhost:8080/fire/water?severity=MEDIUM
curl http://localhost:8080/fire/clear
curl http://localhost:8080/status
```

MQTT broker: `172.16.10.93:1883`, topic `cwag/#`, QoS 0, no auth.

---

*End of runbook. Contact Vedant Jadhav (vedant.jdv@gmail.com) for technical support.*
