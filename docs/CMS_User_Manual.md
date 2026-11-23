# Dreemar CMS — User Manual
**Cyber War Games Control Room | Gippsland TAFE**

---

## Quick Start

| | |
|---|---|
| **URL** | `http://localhost:5000` (or `http://192.168.20.14:5000` from other devices on Wi-Fi) |
| **Default login** | `admin` / `dreemar2026` |
| **Run gateway** | `python "C:\Users\vedan\Documents\Dreemar-AR-LegoCity\gateway\tlr_gateway.py"` |
| **Run CMS** | `"C:\Users\vedan\Documents\Dreemar-AR-LegoCity\gateway\cms\.venv\Scripts\python" "C:\Users\vedan\Documents\Dreemar-AR-LegoCity\gateway\cms\app.py"` |

Both must be running at the same time. Gateway on port 8080, CMS on port 5000.

---

## Before the Event (Setup)

### Step 1 — Change admin password
1. Log in as `admin` / `dreemar2026`
2. Go to **Admin → All Users**
3. Delete the default admin and recreate it with a new password, or use the edit button

### Step 2 — Create student accounts
1. Go to **Admin → Create Account**
2. Create one account per student
3. Roles: `red_team` for attackers, `blue_team` for defenders
4. Create one `teacher` account for the instructor
5. Create one `rogue_admin` account if you want a scenario controller

### Step 3 — Create a session
1. Log in as Teacher (or Admin)
2. Go to **Sessions → Create Session**
3. Give it a name (e.g. "Week 3 Cyber Exercise")
4. Set difficulty:
   - **Easy** → attacks fire at MEDIUM severity
   - **Medium** → attacks fire at HIGH severity
   - **Hard** → attacks fire at CRITICAL severity
5. Don't start it yet — assign students first

### Step 4 — Assign students to teams
1. Open the session you created
2. Click **Manage** next to each student
3. Assign them to **Red Team** or **Blue Team**
4. Once everyone is assigned, press **Start Session**

---

## During the Battle

### Teacher Dashboard
After starting a session you see the live dashboard:
- **Score bars** — Red bar fills as Red Team makes progress. Blue bar fills as Blue Team defends. Red reaching 100 = Red wins.
- **Active threats** — shows which infrastructure is currently under attack (Power / Water / Multi)
- **Severity badge** — current attack severity (LOW / MEDIUM / HIGH / CRITICAL)
- **Participant list** — all students logged in, their team, last action
- **Event feed** — real-time log of everything that happens

**Teacher controls:**
- **Send Hint to Red** — types into Red Team's private chat
- **Send Hint to Blue** — types into Blue Team's private chat
- **TV Announcement** — pushes a headline to the Unity AR TVAnnouncerUI on the iPad. Type your message and pick severity.
- **Adjust Difficulty** — change severity mid-session
- **Override Scores** — manually set Red/Blue score
- **Pause** — freezes scoring ticker (not player actions)
- **End Session** — closes the battle and generates the post-battle report

---

## Role Guides

### Red Team (Attackers)
Students log in and are taken straight to their attack panel.

| Button | What it does |
|---|---|
| **Attack Power Station** | Fires power attack → gateway → Unity Fire + Smoke + Arc Flash (10s cooldown) |
| **Attack Water Infrastructure** | Fires water attack → gateway → Unity Water Plume + Discolouration (10s cooldown) |
| **Launch Multi-Target Attack** | Fires both at once (10s cooldown) |
| **Escalate Severity** | Increases the severity level by one step |
| **Attempt Network Breach** | Logged action, narrative — adds red score, no extra VFX |
| **Disrupt Communications** | Logged action, narrative — adds red score |

Red Team also has their own **Red Team Chat** tab. Teacher and Rogue Admin can read and send to this channel.

---

### Blue Team (Defenders)
Students log in and see the defence panel showing which systems are currently under attack.

| Button | What it does |
|---|---|
| **Strengthen Firewall** | −5 Red score |
| **Isolate Compromised System** | Stops active attack from scoring, −10 Red score |
| **Restore Backup** | −15 Red score, +10 Blue score |
| **Deploy Emergency Response** | Clears ALL active attacks → calls gateway `/fire/clear` → clears Unity AR effects. −20 Red score. |
| **Patch Vulnerability** | Blocks all Red attacks for 30 seconds |
| **Lock Down Access** | Logged action, +5 Blue score |
| **Increase Security Level** | +10 Blue score |

Blue Team also has their own **Blue Team Chat** tab.

---

### Rogue Admin (Scenario Controller)
The insider threat / experience director. Has the most powerful controls.

**Attack controls:**
- Fire power attack, water attack, or multi-target directly (bypasses Red Team cooldown)
- Escalate or reduce severity

**Complication triggers** (sends TV announcement to Unity + narrative):
- Storm Warning
- Power Fluctuation
- Network Failure
- Traffic Event
- Emergency Event

**Support / Sabotage:**
- Send hint privately to Red Team
- Send hint privately to Blue Team
- Add +10 to Red score (support Red)
- Add +10 to Blue score (support Blue)

**Announcements:**
- Custom text at any severity → pushes to Unity TVAnnouncerUI

---

### Dreemar Admin
Full control panel:
- Create / delete any user account (any role)
- View and manage all sessions
- Access everything the Teacher can do
- View all post-battle reports

---

## Chat System

There are 4 channels:
- **Red Team** — Red Team students + Teacher + Rogue Admin
- **Blue Team** — Blue Team students + Teacher + Rogue Admin
- **Global** — everyone
- **Teacher Private** — Teacher and Rogue Admin only

Chat updates in real-time via WebSocket. No page reload needed.

---

## Post-Battle Report

After Teacher presses **End Session**:
1. A report is generated automatically
2. Access it from **Sessions → Report** or the link shown after ending
3. Report includes: winner, final scores, full event timeline, attack count, defence count, hints given, chat volume, session duration

---

## Scoring Reference

| Action | Effect |
|---|---|
| Active attack running, undefended | +1 Red every 5 seconds |
| Red fires attack button | +5 Red |
| Red escalates severity | +3 Red |
| Blue: Strengthen Firewall | −5 Red |
| Blue: Isolate System | −10 Red |
| Blue: Restore Backup | −15 Red, +10 Blue |
| Blue: Emergency Response | −20 Red, clears attack, clears Unity AR |
| Blue: Patch Vulnerability | Blocks attacks 30s |
| Blue: Lock Down | +5 Blue |
| Blue: Increase Security | +10 Blue |
| Red reaches 100 | Red Team wins |
| Session ends before Red reaches 100 | Blue Team wins |

---

## Troubleshooting

**"Gateway unreachable" warning in CMS** → The gateway (tlr_gateway.py) is not running. Start it in a separate terminal. CMS still works — game logic runs but AR effects won't fire.

**Students can't reach the CMS from their iPad** → Make sure all devices are on the same Wi-Fi (`CWAG_CITY-WIFI`). Use the LAN IP `http://192.168.20.14:5000` not localhost.

**AR effects not showing in Unity** → Check gateway is running and the iPad is connected to the same network. The Unity EventListener polls `/status` every 1 second.

**Patch Vulnerability isn't blocking** → 30-second window is per-session-state. If Rogue Admin fires directly, Patch doesn't apply (Rogue bypasses it by design).

**Student stuck on waiting screen** → Teacher hasn't started the session yet, or the student hasn't been assigned to a team. Assign them in the Session management page and press Start.

---

## On-Site Network Reference

| | |
|---|---|
| Wi-Fi SSID | `CWAG_CITY-WIFI` |
| Wi-Fi password | `1620$ CONTROL.` |
| MQTT broker | `172.16.10.93:1883` |
| Gateway URL | `http://localhost:8080` (from CMS PC) |
| CMS URL (local) | `http://localhost:5000` |
| CMS URL (iPads) | `http://192.168.20.14:5000` |
