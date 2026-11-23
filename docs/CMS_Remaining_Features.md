# CMS — What's Built vs What's Remaining
**Based on: "Lego City Interface Features.docx"**

---

## ✅ Fully Built (Fable 5 delivered)

### Section 1 — Purpose / Core system
- Student login and team allocation ✅
- Red Team and Blue Team participation ✅
- Teacher control panel ✅
- Rogue Admin control panel ✅
- Live scenario management ✅
- Support, hints and intervention ✅
- TV announcer announcements ✅
- Security/attack parameter changes ✅
- Live monitoring of student progress ✅
- Dashboards with progress toward success ✅

### Section 2 — User Roles
- Teacher/Instructor — full dashboard, session control, hints, announcements ✅
- Red Team — attack panel, mission view, team chat, progress tracking ✅
- Blue Team — defence panel, status monitoring, team chat, progress tracking ✅
- Rogue Admin — severity control, direct attacks, complications, hints, support/sabotage ✅

### Section 3 — Chat
- Red Team channel ✅
- Blue Team channel ✅
- Teacher/Rogue Admin private channel ✅
- Global announcement channel ✅

### Section 4 — Teacher Dashboard
- Students logged in / team assignments ✅
- Scenario stage and infrastructure status ✅
- Attack progress and defence progress ✅
- Active threats and active protections ✅
- Hints given and announcements triggered ✅
- Red/Blue progress bars (score system) ✅

### Section 5 — Attack/Defence Buttons
Red Team built: Power attack, Water attack, Multi-target, Escalate severity, Network breach (logged), Disrupt comms (logged) ✅  
Blue Team built: Strengthen Firewall, Isolate System, Restore Backup, Emergency Response, Patch Vulnerability, Lock Down, Increase Security ✅

### Section 6 — TV Announcer
- Teacher and Rogue Admin can trigger custom announcements ✅
- Pushes to Unity TVAnnouncerUI via gateway ✅
- Preset complication events (Storm, Power Fluctuation, Network Failure, Traffic, Emergency) ✅

### Section 9 — Post-Battle Report (partial)
- Winner declared ✅
- Final scores ✅
- Event timeline ✅
- Attack count, defence count, hints, chat volume, duration ✅

---

## 🔲 Remaining — Fable 5 Can Build These Now

### Section 5 — More Attack/Defence Buttons
These are in the spec but not yet in the panels:

**Red Team missing:**
- Trigger System Overload
- Attack Traffic Systems
- Attempt Data Extraction
- Escalate Privileges
- Disable Security Layers

**Blue Team missing:**
- Monitor Suspicious Traffic
- Recover Damaged Infrastructure
- Protect Critical Assets

All of these are straightforward button additions — they follow the same pattern as existing buttons (logged action, score delta, SocketIO broadcast). Tell Fable 5: *"Add the remaining attack and defence buttons from the spec to the Red Team and Blue Team dashboards. Follow the exact same pattern as existing buttons. Red Team additions: Trigger System Overload, Attack Traffic Systems, Attempt Data Extraction, Escalate Privileges, Disable Security Layers. Blue Team additions: Monitor Suspicious Traffic, Recover Damaged Infrastructure, Protect Critical Assets."*

---

### Section 7 — Difficulty / Scenario Parameters
Currently only difficulty (easy/medium/hard → severity) is implemented.

**Not yet built:**
- Attack frequency control (how often passive scoring ticks — currently fixed at +1 every 5s)
- Number of simultaneous targets slider (currently unlimited)
- Session time limit with countdown timer visible to all players
- System recovery speed (how fast defences decay)
- Number of available tools per team (restrict buttons based on difficulty)
- Environmental complication frequency

Tell Fable 5: *"Add a session time limit field to session creation. Show a live countdown on all dashboards. When time expires, auto-end the session and generate the report. Also add an attack frequency setting to difficulty: easy = tick every 10s, medium = every 5s, hard = every 3s."*

---

### Section 9 — Post-Battle Report (improvements)
**Not yet built:**
- Failed attempts tracking (Red actions that were blocked by Patch Vulnerability)
- Student participation summary (which student did how many actions)
- Suggested improvement areas (requires manual input by teacher for now)

Tell Fable 5: *"Improve the post-battle report: add a per-student action breakdown table (student name, team, actions taken, successful attacks or defences). Also track and display failed Red attacks (blocked by Patch Vulnerability)."*

---

## 🔮 Future / Out of Scope for Now

### Section 8 — ARI Integration
The spec describes ARI as an AI that analyses student progress, recommends difficulty changes, personalises the experience, and generates learning outcomes. This is explicitly a long-term goal in the document.

**This is not something Fable 5 should build right now** — it requires a separate AI backend, learning analytics, and significant additional scope. Flag this to your supervisor as Phase 2.

---

## Summary

| Section | Status |
|---|---|
| Core login/roles/sessions | ✅ Done |
| Chat (4 channels) | ✅ Done |
| Teacher dashboard (live) | ✅ Done |
| Red Team attack panel (core) | ✅ Done |
| Blue Team defence panel (core) | ✅ Done |
| Rogue Admin panel | ✅ Done |
| TV Announcer integration | ✅ Done |
| Post-battle report (basic) | ✅ Done |
| Extra attack/defence buttons | 🔲 Fable 5 — 1–2 hours |
| Time limit + countdown | 🔲 Fable 5 — 1–2 hours |
| Attack frequency controls | 🔲 Fable 5 — 1 hour |
| Per-student report detail | 🔲 Fable 5 — 1 hour |
| ARI integration | 🔮 Phase 2 — out of scope |
