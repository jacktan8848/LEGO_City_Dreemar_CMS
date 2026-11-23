# Dreemar AR Lego City — Project Overview

_The single reference for how the whole system fits together. Written for the developer/owner. Last updated 2026-07-14._

Companion documents:
- **[TAFE_OPERATOR_GUIDE.md](TAFE_OPERATOR_GUIDE.md)** — plain-language "how to run a session" for TAFE facilitators.
- **[SECURITY_OVERVIEW.md](SECURITY_OVERVIEW.md)** — what the CMS protects and the "keep it offline" operating rule.
- **[RED_TEAM_ATTACK_GUIDE.md](RED_TEAM_ATTACK_GUIDE.md)** — step-by-step attack guide / Red Team player handout.
- **[BLUE_TEAM_DEFENCE_GUIDE.md](BLUE_TEAM_DEFENCE_GUIDE.md)** — step-by-step defence guide / Blue Team player handout.
- **[DEVICE_TESTING_RUNBOOK.md](DEVICE_TESTING_RUNBOOK.md)** — how to get the Unity app onto the iPads (needs a Mac).
- **[MAC_SETUP_FOR_JUNIOR.md](MAC_SETUP_FOR_JUNIOR.md)** — installing Unity + the project on the Mac build machine.
- **[FACILITATOR_RUNBOOK.md](FACILITATOR_RUNBOOK.md)** — the AR/iPad side: calibration, TrainerConsole, VFX (predates the CMS).
- **[gateway/cms/README.md](gateway/cms/README.md)** — CMS technical readme.

---

## 1. What this system is

A live **cyber war-game training platform** for the Gippsland TAFE Cyber War Games. Students split into a **Red Team** (attackers) and **Blue Team** (defenders) and battle over a model city's power and water infrastructure. Their actions are driven from a web **control room (CMS)**, and the consequences appear as **augmented-reality effects** — fire, smoke, water plumes, TV news alerts — overlaid on a **physical Lego city** viewed through iPads and VITURE glasses.

It runs entirely on a **local, air-gapped network** (no internet), which is the correct and required design for a cyber range.

---

## 2. The big picture

There are **three software pieces** and **two things that can trigger AR effects**:

```
   CONTROL ROOM (web browsers, over WiFi)              THE PHYSICAL WORLD
 ┌─────────────────────────────────────┐           ┌──────────────────────┐
 │  Teacher    Red Team    Blue Team    │           │  Lego City on a table │
 │  Rogue Admin    Dreemar Admin        │           │  + 2 iPads + 2 VITURE │
 └───────────────────┬─────────────────┘           │    glasses            │
                     │ HTTP/WebSocket (port 5000)   └──────────▲───────────┘
                     ▼                                         │ AR effects
        ┌────────────────────────┐                            │
        │   CMS  (Flask app)      │  the "game brain":        │
        │   gateway/cms/app.py    │  logins, scoring, chat,   │
        │   port 5000             │  roles, reports, ARI      │
        └───────────┬────────────┘                            │
                    │ HTTP (calls /fire/*, /announce)          │
                    ▼                                          │
        ┌────────────────────────┐         each iPad polls    │
        │  GATEWAY (tlr_gateway)  │◄────────/status every 1s───┘
        │  gateway/tlr_gateway.py │   and plays the matching
        │  port 8080              │   Unity VFX
        └───────────▲────────────┘
                    │ MQTT (port 1883)
        ┌───────────┴────────────┐
        │  TLR cyber range (Pi)   │  the OTHER trigger: when students do the
        │  172.16.10.93           │  real hacking exercise, it fires events too
        └────────────────────────┘
```

**The key idea:** the gateway is a *mailbox*. Unity (on each iPad) never receives commands directly — it **asks** the gateway "anything new?" once per second. Two things can put an event in that mailbox: (1) the **CMS** when a student clicks an attack, and (2) the **TLR cyber range** when students complete a real hacking task. Unity can't tell them apart — it just plays the effect.

---

## 3. How the pieces talk

| From | To | How | Purpose |
|---|---|---|---|
| Browsers | CMS | HTTP + WebSocket, port **5000** | Log in, click actions, live dashboards, chat |
| CMS | Gateway | HTTP, port **8080** | `/fire/power`, `/fire/water`, `/fire/clear`, `/announce` |
| TLR range | Gateway | MQTT, port **1883** | Real hacking events → AR |
| iPads (Unity) | Gateway | HTTP `GET /status`, port **8080** | Poll for events every 1 second |

The gateway (v1.1.0) delivers **each event to every connected iPad exactly once** — so both iPads show every attack, and a multi-target attack delivers both the power and water events. (Earlier it was a single consume-once mailbox; that was fixed.)

---

## 4. Where everything lives

```
Dreemar-AR-LegoCity/
├── gateway/
│   ├── tlr_gateway.py        ← the mailbox (MQTT + HTTP :8080)
│   ├── start_all.bat         ← ONE-CLICK launcher (preflight → gateway → CMS)
│   └── cms/
│       ├── app.py            ← the CMS (Flask + SocketIO :5000) — the game brain
│       ├── database.py       ← SQLite schema + helpers
│       ├── gateway_client.py ← how the CMS calls the gateway
│       ├── preflight.py      ← pre-event health check; prints the student URL
│       ├── cms.db            ← the database (accounts, sessions, scores, chat) — created on first run
│       ├── logs/             ← daily run logs
│       ├── .venv/            ← Python environment (all dependencies)
│       ├── templates/        ← the web pages (one per role)
│       └── static/           ← styling + the local socket.io library (no CDN)
├── ARLegoCity/               ← the Unity AR project (build to iPad from a Mac)
├── PROJECT_OVERVIEW.md       ← this file
├── TAFE_OPERATOR_GUIDE.md    ← plain-language run guide for TAFE
├── DEVICE_TESTING_RUNBOOK.md ← getting the app onto the iPads
└── FACILITATOR_RUNBOOK.md    ← AR/iPad calibration + TrainerConsole
```

---

## 5. What runs on event day, and on what

| Thing | Runs on | Notes |
|---|---|---|
| Gateway + CMS | **one Windows PC** | Started together by `gateway/start_all.bat` |
| Unity AR app | **2× iPad Pro 12.9"** | Points camera at the Lego city; VITURE glasses plug into each iPad's USB-C |
| Student/teacher screens | **any laptop/tablet with a browser** | No install — just open the URL |
| TLR cyber range | Raspberry Pi at 172.16.10.93 | Optional second trigger source |
| Network | **CWAG_CITY-WIFI** (VLAN 100, no internet) | Everything is on this one WiFi |

---

## 6. How people "access" the CMS (the common question)

This is **not** a website on the internet. There is no public link. Access works like this:

- The CMS runs on the PC and listens on **all network interfaces**, port 5000.
- Anyone on the **same WiFi** opens a browser to **`http://<the-PC's-IP>:5000`** and logs in.
- `preflight.py` (run automatically by `start_all.bat`) **prints that exact URL** so you can read it out or write it on a whiteboard.
- Students' devices need **nothing installed** — any modern browser works.

So "giving access" = being on `CWAG_CITY-WIFI` and typing the URL. That's the whole mechanism.

---

## 7. Event-day run sequence

1. **Network:** power on the router, confirm `CWAG_CITY-WIFI` (VLAN 100) is up, connect the PC to it. (If using the live TLR range, confirm `ping 172.16.10.93` replies.)
2. **Start the system:** double-click **`gateway/start_all.bat`**. It runs the pre-flight check, then opens two windows — **Gateway (8080)** and **CMS (5000)**. Note the student URL it prints.
3. **iPads:** launch the **AR Lego City** app on each iPad, plug in the VITURE glasses, and calibrate the AR onto the Lego city (see [FACILITATOR_RUNBOOK.md](FACILITATOR_RUNBOOK.md) §2). _On a real device the app's gateway address must be the PC's LAN IP, not `localhost` — this is baked in at build time (see the runbook)._
4. **Set up the game (in your browser):** log in to the CMS as admin/teacher → create student accounts (or use pre-made ones) → create a session, set difficulty/parameters/ARI → assign students to Red/Blue → press **Start**.
5. **Students join:** they open the URL, log in, and land on their team dashboard automatically.
6. **Run the battle:** Red attacks (→ AR fire on the Lego city), Blue defends, you/Rogue Admin send announcements and hints, ARI advises. Watch the live scores.
7. **End:** press **End session** → the post-battle **report** page appears (winner, scores, timeline, per-student breakdown, ARI analysis).

The old Unity **TrainerConsole** (manual fire buttons on the iPad) still works as a fallback and hits the same gateway — but the CMS is now the primary driver.

---

## 8. Roles and what each can do

| Role | Lands on | Can do |
|---|---|---|
| **Dreemar Admin** | /admin | Everything; manage all accounts and sessions |
| **Teacher** | /teacher | Create/run sessions, assign teams, set difficulty & parameters (live), hints, TV announcements, scores, end + report |
| **Red Team** | /red | Attack panel (11 attacks, 10s cooldown), see target status, team chat, receive hints |
| **Blue Team** | /blue | Defence panel (10 defences), system status, team chat, receive hints |
| **Rogue Admin** | /rogue | Severity & security control, direct attacks/defences, complications, support/sabotage, announcements, hints |

There is also a hidden **`ari`** system account used by the ARI advisor to post hints — never logged into by a human.

---

## 9. Game mechanics in brief

- **Win:** Red reaches 100 = Red wins. Blue holds Red below 100 until the session ends/time expires = Blue wins.
- **Scoring:** attacks add Red points; an undefended active attack adds **+1 Red every 10 s (easy) / 5 s (medium) / 3 s (hard)**; defences subtract Red / add Blue; **Emergency Response** clears the attack; **Patch Vulnerability** blocks attacks for 30 s.
- **Difficulty parameters (per session, changeable mid-battle):** difficulty, attack severity & frequency, max simultaneous targets (1–3), tools per team (3–11), security strength, recovery speed, hint budget, time limit, ARI level.
- **ARI advisor (offline, rule-based):** Off / Advise (staff-only suggestions) / Assist (also auto-hints teams and can inject a complication). Also writes an analysis section on the report.
- **TV announcer:** teacher/rogue broadcasts and storm/traffic/emergency complications show on the Lego city AR **and** in every browser (announcement handling was recently added to the Unity side).

---

## 10. Where the data lives

- All accounts, sessions, scores, chat, and event logs are in **`gateway/cms/cms.db`** (SQLite) on the PC. Back this file up to keep session history.
- The CMS console output is mirrored to **`gateway/cms/logs/cms_YYYYMMDD.log`**.
- The iPad's own session log (AR events fired) is on the iPad — see [FACILITATOR_RUNBOOK.md](FACILITATOR_RUNBOOK.md) §5.

---

## 11. Operational gotchas (learn these once)

- **Only ever run ONE copy** of the gateway and CMS. A leftover instance from earlier can hold the port and serve stale code. `preflight.py` detects this and refuses to start.
- **`localhost` on the iPad** points to the iPad itself — the Unity app must use the PC's LAN IP (set at build time).
- **iOS "Local Network" permission** — the iPad app must be allowed local-network access or it silently can't reach the gateway.
- **Windows Firewall** must allow inbound on ports 5000 and 8080.
- **Gateway down?** The CMS still runs the game; it just shows a "gateway unreachable — AR effects not triggered" warning.
- **Guest/public WiFi** with "AP isolation" blocks devices from seeing each other — use the CWAG router.

---

## 12. Current status and what's left

**Done and tested (software):** the entire CMS + gateway (all roles, 20 actions, chat, difficulty parameters, ARI, reports), the multi-device gateway fix, and the Unity announcement handler (compile-verified). All in git.

**Remaining — mostly logistics, not hard problems:**
1. **Build the app onto the iPads** — needs a **Mac** (iOS can only be built on macOS) + Apple signing. See DEVICE_TESTING_RUNBOOK.md.
2. **Physical integration test** — iPads + PC + Lego city on one WiFi; fire from the CMS and watch the AR.
3. **VITURE glasses** — plug into the iPads (they're a wearable display; no build).
4. **Dress rehearsal** — one full run end-to-end.

**⚠ Important for "TAFE runs it after handover":** a **free Apple ID build expires after 7 days.** For the iPads to keep working long-term without a Mac on hand, the app must be signed with the **paid Apple Developer Program account** (currently pending from the supervisor). This is a hard requirement for the long-term deliverable, not optional.
