# Dreemar CMS — Technical Build Brief
### For: Claude Fable 5 | Project: Dreemar AR Lego City (Gippsland TAFE Cyber War Games)

---

## What you are building

A **local web application** (CMS) that acts as the control room for a live cyber war game exercise. It runs on a Python Flask server on a **fully air-gapped LAN** (no internet). Students and trainers connect to it via browser (iPad, laptop, any device). It wires into an existing MQTT gateway and Unity AR app that are already fully built.

This is NOT a cloud app. No external APIs. No CDNs. Everything must be self-contained.

---

## What already exists (do not rebuild these)

### 1. MQTT Gateway — `gateway/tlr_gateway.py`
Python script, currently running at `http://[host]:8080`. Key endpoints:
- `GET /status` — Unity polls this every 1s. Returns the latest event JSON and clears it.
- `GET /fire/power` — manually fires a POWER_STATION_ATTACK event
- `GET /fire/water` — manually fires a WATER_ATTACK event  
- `GET /fire/clear` — manually fires CLEAR_ALL

**The CMS must call these endpoints to trigger attacks.** Do not re-implement MQTT logic. Just call the gateway HTTP endpoints.

Event schema the gateway produces (Unity reads this):
```json
{
  "eventId": "uuid",
  "type": "POWER_STATION_ATTACK",
  "severity": "HIGH",
  "source": "TLR_RANGE/station",
  "ts": "2026-07-10T...",
  "geo": [
    {"anchorId": "SUBSTATION_A", "weight": 0.7},
    {"anchorId": "CBD_FEEDER_1", "weight": 0.3}
  ],
  "meta": {"team": "RED", "note": "power_compromise_station", "advisory": "Stay clear of downed lines"}
}
```

### 2. Unity AR App (already built — do not touch)
Runs on iPad. Receives events from the gateway via HTTP polling. All VFX, UI panels, audio, and post-processing are already built and working:
- Fire, Smoke, Arc Flash effects at power substation
- Water Plume, Water Discolouration at water plant
- TVAnnouncerUI — shows headline, advisory, severity badge, scrolling ticker
- MayorAnnouncementUI — full-screen HIGH/CRITICAL overlay
- HazardSignController — AR warning signs
- PostProcessingController — bloom, vignette, chromatic aberration
- AmbientSoundController — contextual audio
- TrainerConsole — existing manual trigger (being superseded by the CMS)

**The CMS triggers effects in Unity by calling the gateway HTTP endpoints. That is the only integration point.**

---

## Network / Environment

- **Wi-Fi:** SSID `CWAG_CITY-WIFI`, password `1620$ CONTROL.`
- **MQTT Broker:** `172.16.10.93:1883` (no auth, QoS 0)
- **VLAN:** 100 — no internet, fully air-gapped
- **Gateway runs on:** same Windows PC as the CMS (localhost)
- **Devices accessing CMS:** iPad Pro 12.9" (browser), trainer laptops (browser)
- **No CDNs allowed** — all CSS/JS must be served locally from the Flask app

---

## Tech Stack (decided — do not change)

| Layer | Choice | Reason |
|---|---|---|
| Backend | Python 3 + Flask + Flask-SocketIO | Extends existing Python codebase, air-gapped friendly |
| Database | SQLite (via Python `sqlite3`) | Zero setup, file-based, built into Python |
| Real-time | Flask-SocketIO (WebSockets) | Live chat + live dashboard updates |
| Frontend | Vanilla HTML + CSS + JavaScript | No build step, no CDN, works in any browser |
| Auth | Flask sessions + bcrypt | Simple, no external auth service |

Install requirements:
```
flask
flask-socketio
flask-bcrypt
simple-websocket
```

---

## File Structure

Build everything in a new folder: `gateway/cms/`

```
gateway/
  tlr_gateway.py          ← existing, do not modify
  cms/
    app.py                ← Flask app entry point
    database.py           ← SQLite schema + helpers
    gateway_client.py     ← HTTP calls to tlr_gateway.py
    requirements.txt
    static/
      style.css           ← all CSS here (no external CSS)
      app.js              ← shared JS utilities
      socketio.min.js     ← local copy of socket.io client
    templates/
      base.html           ← shared layout with nav
      login.html
      teacher/
        dashboard.html    ← live battle overview
        session.html      ← create/manage session
        users.html        ← manage student accounts
      red_team/
        dashboard.html    ← attack panel
      blue_team/
        dashboard.html    ← defence panel + status
      rogue_admin/
        dashboard.html    ← scenario control panel
      admin/
        dashboard.html    ← Dreemar admin (user management)
```

---

## Database Schema

```sql
-- Users
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('dreemar_admin','teacher','red_team','blue_team','rogue_admin')),
    display_name TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Sessions (live exercise sessions / classrooms)
CREATE TABLE sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    status TEXT DEFAULT 'waiting' CHECK(status IN ('waiting','active','paused','ended')),
    created_by INTEGER REFERENCES users(id),
    started_at DATETIME,
    ended_at DATETIME,
    difficulty TEXT DEFAULT 'medium' CHECK(difficulty IN ('easy','medium','hard')),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Session participants (who joined which session and which team)
CREATE TABLE session_participants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id),
    user_id INTEGER REFERENCES users(id),
    team TEXT CHECK(team IN ('red','blue','observer')),
    joined_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(session_id, user_id)
);

-- Events / actions log (attacks fired, defences deployed, announcements)
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id),
    user_id INTEGER REFERENCES users(id),
    event_type TEXT NOT NULL,  -- 'attack', 'defence', 'announcement', 'hint', 'severity_change', 'clear'
    action TEXT NOT NULL,       -- 'power_attack', 'water_attack', 'strengthen_firewall', etc.
    detail TEXT,                -- JSON or plain text extra info
    ts DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Chat messages
CREATE TABLE chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id),
    user_id INTEGER REFERENCES users(id),
    channel TEXT NOT NULL CHECK(channel IN ('red','blue','global','teacher_private')),
    message TEXT NOT NULL,
    ts DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Scenario state (current live state of the battle)
CREATE TABLE scenario_state (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id) UNIQUE,
    power_status TEXT DEFAULT 'secure',   -- 'secure','under_attack','breached','restored'
    water_status TEXT DEFAULT 'secure',
    red_score INTEGER DEFAULT 0,          -- 0-100 (how close to full breach)
    blue_score INTEGER DEFAULT 0,         -- 0-100 (how close to full defence)
    severity TEXT DEFAULT 'LOW',          -- current attack severity level
    active_attack TEXT,                   -- 'power', 'water', 'multi', null
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

Seed one default Dreemar Admin account on first run:
- username: `admin`, password: `dreemar2026`, role: `dreemar_admin`

---

## User Roles & What Each Can Do

### `dreemar_admin` — Dreemar Admin
- Create/edit/delete user accounts
- Create sessions
- Access everything Teacher can do
- View all sessions and history

### `teacher` — Teacher / Instructor  
- Create and start a live session
- Assign students to Red / Blue team
- View live teacher dashboard (all students, scores, active threats)
- Send hints to either team (via chat)
- Trigger TV announcements (calls gateway → Unity TVAnnouncerUI)
- Pause / end the session
- Adjust difficulty (affects severity of attacks)
- View post-battle report

### `rogue_admin` — Rogue Admin
- The "insider threat" / scenario controller
- Can increase or decrease attack severity (modifies events sent to gateway)
- Can trigger attacks independently (bypasses Red Team)
- Can trigger TV announcements
- Can send private hints to either team
- Can introduce complications: storm warning, power fluctuation, network failure (custom TV announcements + optional VFX triggers)
- Can support or sabotage either team
- Can trigger multi-target attacks (power + water simultaneously)

### `red_team` — Red Team Students (Attackers)
- See mission objectives for current session
- Attack panel with buttons:
  - Attack Power Station (→ gateway /fire/power → Unity Fire+Smoke+ArcFlash)
  - Attack Water Infrastructure (→ gateway /fire/water → Unity WaterPlume+Discolouration)
  - Launch Multi-Target Attack (both at once)
  - Escalate Severity (increases severity level)
  - Attempt Network Breach (logged, narrative only — no extra VFX in v1)
  - Disrupt Communications (logged, narrative only)
- See their progress score (how close to full breach)
- Red Team chat channel
- Receive hints from Teacher/Rogue Admin

### `blue_team` — Blue Team Students (Defenders)
- See which systems are currently under attack
- Defence panel with buttons:
  - Strengthen Firewall (reduces red score, logged)
  - Isolate Compromised System (stops active attack scoring)
  - Restore Backup (partially restores blue score)
  - Deploy Emergency Response (clears active attack → calls /fire/clear)
  - Patch Vulnerability (prevents next attack for 30s)
  - Lock Down Access (logged, narrative)
  - Increase Security Level (raises blue score threshold)
- See their protection score
- Blue Team chat channel
- Receive hints from Teacher/Rogue Admin

---

## Scoring Logic

Simple integer scores, 0–100:

**Red Score** increases when:
- Attack is active and no defence deployed (+1 every 5 seconds while attack running)
- Red Team triggers an attack manually
- Rogue Admin escalates severity

**Red Score** decreases when:
- Blue Team deploys defences (Isolate: -10, Firewall: -5, Restore: -15)
- Blue Team triggers Emergency Response (clears attack, -20 red score)

**Blue Score** increases when:
- Defence actions are deployed
- Active attack is cleared

Win condition: Red reaches 100 = Red Team wins. Blue holds Red below 100 until time expires = Blue Team wins.  
Teacher can override/reset scores at any time.

---

## Gateway Integration (`gateway_client.py`)

```python
import requests

GATEWAY_URL = "http://localhost:8080"

def fire_power_attack(severity="HIGH"):
    # For now call the existing endpoint; later can extend gateway for severity
    return requests.get(f"{GATEWAY_URL}/fire/power", timeout=2)

def fire_water_attack(severity="HIGH"):
    return requests.get(f"{GATEWAY_URL}/fire/water", timeout=2)

def fire_clear():
    return requests.get(f"{GATEWAY_URL}/fire/clear", timeout=2)

def fire_multi_attack(severity="HIGH"):
    fire_power_attack(severity)
    fire_water_attack(severity)

def trigger_announcement(text, severity="LOW"):
    # POST to a new /announce endpoint you will ADD to tlr_gateway.py
    # This endpoint sets the latest_event to a custom TV announcement event
    return requests.post(f"{GATEWAY_URL}/announce", json={"text": text, "severity": severity}, timeout=2)
```

**You will need to add one new endpoint to `tlr_gateway.py`:** `POST /announce` that accepts `{"text": "...", "severity": "..."}` and pushes a custom TVAnnouncer event to Unity. Model it on the existing `/fire/power` endpoint but with `"type": "ANNOUNCEMENT"` and include the text in `meta.advisory`.

---

## Real-time (Flask-SocketIO events)

All clients join a SocketIO room named `session_{session_id}`.

Events the server emits to clients:
```
'attack_fired'      → {type, severity, ts}         → all clients in session
'defence_deployed'  → {action, user, ts}            → all clients in session
'score_update'      → {red_score, blue_score}        → all clients in session
'chat_message'      → {channel, user, message, ts}  → clients in that channel
'announcement'      → {text, severity}               → all clients
'session_status'    → {status, stage}                → all clients
'hint_sent'         → {team, message}                → team-specific clients
```

---

## UI/UX Notes

- Dark theme throughout (matches the AR cybersecurity aesthetic)
- Each role dashboard loads automatically after login (no manual navigation)
- Teacher dashboard auto-refreshes live (SocketIO) — no page reload
- Red Team attack buttons should have a cooldown (10s after firing before can fire again) to prevent spamming
- Blue Team defence buttons should show "deploying..." state for 2s after click
- Chat is real-time via SocketIO
- Mobile-friendly layout (iPads will be used)
- Colour code teams: Red Team = red accent, Blue Team = blue accent, Teacher = white/neutral, Rogue = purple

---

## TV Announcer Integration

The Unity TVAnnouncerUI already exists and reads from the gateway's `/status` endpoint. To trigger a custom TV announcement from the CMS:

1. Add `POST /announce` to `tlr_gateway.py`:
```python
# In GatewayHTTPHandler.do_POST:
elif self.path == "/announce":
    content_length = int(self.headers['Content-Length'])
    body = json.loads(self.rfile.read(content_length))
    event = {
        "eventId": str(uuid.uuid4()),
        "type": "ANNOUNCEMENT",
        "severity": body.get("severity", "LOW"),
        "source": "CMS",
        "ts": datetime.now(timezone.utc).isoformat(),
        "geo": [],
        "meta": {
            "advisory": body.get("text", ""),
            "note": "cms_announcement"
        }
    }
    with event_lock:
        latest_event = event
    self._send_json(200, {"ok": True})
```

2. Unity's EventListener.cs will pick this up on next poll. TVAnnouncerUI.cs already handles ANNOUNCEMENT type events.

---

## Post-Battle Report

After teacher ends the session, generate a summary page showing:
- Winner (Red or Blue)
- Final scores
- Timeline of events (from `events` table)
- Number of attacks fired vs defences deployed
- Chat message count per team
- Hints given
- Duration

Keep it simple — just query the SQLite DB and render an HTML page. No PDF needed for v1.

---

## Build Order (suggested)

1. `database.py` — schema + seed admin account
2. `app.py` skeleton — Flask init, SocketIO, session management, login/logout routes
3. `login.html` — single login page, redirects to role dashboard on success
4. Teacher: session creation + user management
5. `gateway_client.py` + add `/announce` to `tlr_gateway.py`
6. Red Team dashboard — attack buttons wired to gateway
7. Rogue Admin dashboard — severity + announcement controls
8. Blue Team dashboard — defence buttons + status
9. Teacher live dashboard — SocketIO updates, scores, participant list
10. Chat system (SocketIO)
11. Post-battle report page
12. Polish: cooldowns, mobile layout, dark theme

---

## Key Constraints (do not violate these)

1. **Air-gapped** — no calls to external URLs, no CDNs. All static files served locally.
2. **Gateway is sacred** — do not rewrite `tlr_gateway.py`. Only add the `/announce` endpoint. Everything else stays.
3. **Unity is sacred** — no changes to Unity project. The AR effects are triggered exclusively via the gateway HTTP endpoints.
4. **SQLite only** — no PostgreSQL, no MySQL, no Redis.
5. **Single server** — the CMS and gateway both run on the same Windows PC. CMS port: `5000`. Gateway port: `8080`.
6. **Flask-SocketIO** — use `simple-websocket` as the async mode (works without eventlet/gevent on Windows).

---

## Starting Point

Begin with steps 1 and 2: write `database.py` (full schema + seed) and `app.py` (Flask skeleton with login, session management, and role-based routing). Make sure login redirects each role to its correct dashboard. Then proceed through the build order above.

Ask for clarification only if there is a genuine ambiguity in the spec above. Otherwise, build.
