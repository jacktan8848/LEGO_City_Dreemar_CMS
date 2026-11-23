# CMS Demo Script — "just log in and demo"

_Everything is pre-set. The **"Demo Battle"** session already exists with Red and Blue teams assigned — you don't create anything. Just start the app, log in, and follow the steps. Target: ~8 minutes._

---

## 🔑 Logins (memorise these two)

| Who | Where | Username | Password |
|---|---|---|---|
| **Teacher** (your main window) | **Chrome** | `admin` | **your admin password** |
| **Student (Red)** | **Edge** | `red1` | `demo1234` |
| Student (Blue) — optional | Brave/another browser | `blue1` | `demo1234` |

Everyone connects to **`http://localhost:5000`**.

---

## PART 0 — Setup (do this 5 min before, in private)

- [ ] Double-click **`gateway\start_all.bat`** → wait for the two black windows (**Gateway 8080**, **CMS 5000**) to open. Leave them open.
- [ ] Open **Chrome** → `http://localhost:5000` → log in as **admin**. You should land on the dashboard.
- [ ] Open **Edge** → `http://localhost:5000` → log in as **red1 / demo1234**. You'll see a "waiting for your trainer" screen — that's correct, it starts when you press Start.
- [ ] Put the two windows **side by side** (Windows key + ◄ / ►). Chrome left, Edge right.
- [ ] Have this script on your phone.

> If anything looks wrong in setup, close the two black windows and re-run `start_all.bat`. Don't debug live.

---

## PART 1 — Open (say this) ~30 sec

**SAY:** _"This is the control system for the Cyber War Games. Students split into a Red Team that attacks the city's power and water, and a Blue Team that defends. The teacher runs everything from this web dashboard, and the attacks trigger the AR effects on the Lego city. I've got a battle set up — let me show you."_

---

## PART 2 — Start the battle (Chrome, as Teacher)

1. **CLICK:** top menu **Live Dashboard** (or **Sessions**). You'll see the session **"Demo Battle"** with Red and Blue already assigned.
2. **CLICK:** **▶ Start / Resume**.
3. **SAY:** _"The battle is now live. Red and Blue teams are in, and every screen updates in real time."_

---

## PART 3 — Student attacks → dashboard reacts live (Edge → Chrome) ⭐ the wow moment

4. **In Edge (red1),** the screen has now turned into the **Attack Panel**.
5. **SAY:** _"This is what a Red Team student sees — their attack options and how close they are to breaching the city."_
6. **CLICK (Edge):** **⚡ Attack Power Station**.
7. **SWITCH to Chrome** and **SAY:** _"Watch the teacher's dashboard — the Red score jumps instantly, the power grid shows 'under attack', and it's in the live feed. On the real Lego city, this is where the fire and smoke appear through the iPad."_
8. **CLICK (Edge):** **☠ Multi-Target Attack** → switch to Chrome → both power **and** water light up. **SAY:** _"A multi-target attack hits two systems at once."_

---

## PART 4 — Teacher tools (Chrome)

9. **CLICK:** **📺 Broadcast to city** → type _"Water system under attack"_ → send. **SAY:** _"The teacher can broadcast announcements to the whole city."_
10. **CLICK:** **💡 Send hint** → team **Red** → _"Try escalating severity"_ → send. **SAY:** _"…and send private hints to a team."_
11. **POINT to** the **🤖 ARI advisor** panel. **SAY:** _"There's also a built-in assistant, ARI, that watches the battle and advises the teacher — and it runs completely offline, on the closed, secure network."_

_(Optional, to make ARI show a suggestion: click **Set scores**, put Red **90** / Blue **10**, Set. Within ~15 seconds ARI posts a suggestion in its panel.)_

---

## PART 5 — End and show the report (Chrome)

12. **CLICK:** **⏹ End session** → confirm.
13. **SAY:** _"When a battle ends, the system generates a full report automatically."_
14. **POINT to** the report: winner, final scores, timeline, per-student breakdown, ARI analysis. **SAY:** _"It shows who won, how each student performed, and auto-generated learning outcomes — useful for TAFE's assessment."_

---

## PART 6 — Wrap-up (say this) ~30 sec

**SAY:** _"So the whole control system — logins, live scoring, chat, announcements, the AI advisor, and reporting — is complete and tested. It runs on one laptop over the closed war-games network. The last piece is putting the AR app on the iPads, which just needs a Mac to build — that's waiting on the developer account and Mac access."_

---

## 🔁 To reset and demo again

If you want to run it a second time, tell Claude "re-stage the demo" — that creates a fresh **Demo Battle** at 0/0. (Or, before the demo, just don't press End until you're finished.)

---

## If something goes wrong (stay calm)

- **A page looks frozen** → refresh it (F5). Your data is safe.
- **Scores look odd** → **Set scores** or **Reset 0/0** on the teacher dashboard.
- **A window logged out** → just log back in; the session persists.
- **Won't start / weird behaviour** → close the two black windows, re-run `start_all.bat`, log in again. The "Demo Battle" session is saved and will still be there.

---

## Quick talking points (if asked)

- **Five roles**, each with its own screen and securely-enforced permissions.
- **20 attack & defence actions**; adjustable difficulty (tools, targets, security strength, hint budget).
- **Real-time** — every screen updates live.
- **Offline & secure by design** — built for the air-gapped cyber-range network.
- **Rule-based ARI** advisor works with no internet.
- **Automatic post-battle reporting** for assessment.
- The connection to the Unity AR app is **already proven end-to-end**; only the on-device iPad build remains (needs a Mac).
