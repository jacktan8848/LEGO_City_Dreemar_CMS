# TAFE Operator Guide — Running a Cyber War Games Session

_A step-by-step guide for the facilitator running the session. No technical background needed. If you can start a program and use a web browser, you can run this._

For a deeper technical explanation see [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md). For the iPad/AR side see [FACILITATOR_RUNBOOK.md](FACILITATOR_RUNBOOK.md).

---

## What you are running

Students play a cyber battle — **Red Team attacks** the city's power and water, **Blue Team defends**. You control the game from a web page on the **control PC**. When students attack, **fire and water effects appear on the Lego city** through the iPads. Everything runs on the room's WiFi — **no internet needed**.

You will do three things: **start the system**, **set up a game**, and **run it**. That's it.

---

## Part 1 — Before you start (5-minute checklist)

- [ ] The **WiFi router** is on and the `CWAG_CITY-WIFI` network is available.
- [ ] The **control PC** is on and connected to that WiFi.
- [ ] The **iPads** are charged, on the same WiFi, with the **VITURE glasses** plugged in.
- [ ] The **Lego city** is on the table with its tracking marker visible.
- [ ] You know the **teacher login** for the control room (username and password — set by the developer).

---

## Part 2 — Start the system

1. On the control PC, open the project folder and go into the **`gateway`** folder.
2. **Double-click `start_all.bat`.**
3. A window runs a quick health check. When it passes, **two black windows open** — one titled **Gateway (8080)**, one titled **CMS (5000)**. **Leave both windows open** for the whole session (closing them stops the game).
4. The health-check window prints a line like:
   > **Students connect to: `http://192.168.x.x:5000`**
   **Write this address on the whiteboard** — students will type it into their browsers. (Your address will be different each venue.)

> **If it says a port is already in use:** an old copy is still running. Close any other Gateway/CMS windows (or restart the PC) and double-click `start_all.bat` again.

---

## Part 3 — Open the control room and set up a game

1. On the **control PC**, open a web browser and go to **`http://localhost:5000`**.
2. **Log in** as the teacher (or admin).
3. **Create student accounts** (Users page) if they don't already exist — one per student, choosing their role (Red Team or Blue Team). _Tip: create these before the event to save time._
4. Go to **Sessions → Create session**. Give it a name (e.g. "Wednesday Class"), choose the **difficulty** and any other settings, and click **Create**.
5. On the session's manage page, **assign each student** to Red or Blue.
6. Press **Start / Resume**.

---

## Part 4 — Get everyone connected

1. **iPads:** open the **AR Lego City** app on each iPad and point it at the Lego city until the effects line up. (See [FACILITATOR_RUNBOOK.md](FACILITATOR_RUNBOOK.md) for calibration.)
2. **Students:** on their own laptop/tablet, open a browser to the **address on the whiteboard** (`http://192.168.x.x:5000`) and log in. They land straight on their team's screen.
3. Students who log in early see a "waiting…" screen and join automatically the moment you assign them.

---

## Part 5 — Run the battle

Once the session is started, it mostly runs itself. From your **Live Dashboard** you can watch both scores, see who's online, and read the live event feed. During the battle you can:

- **📺 Broadcast to city** — type a message (e.g. "Water system under attack") and send it. It appears on the Lego city and on every student's screen.
- **💡 Send hint** — send a private tip to the Red or Blue team.
- **Adjust difficulty live** — on the Sessions page you can change difficulty, tools, security, etc. mid-battle.
- **Set / reset scores** — if you ever need to correct the game.
- **Pause** — freezes the session; **Start / Resume** continues it.

The **Rogue Admin** role (optional, run by you or a helper) can stir things up: trigger storms, fire attacks directly, strengthen or weaken security, and support or sabotage a team.

**How winning works:** Red wins by pushing their score to **100**. Blue wins by keeping Red **below 100** until you end the session.

---

## Part 6 — End the session and get the report

1. When you're done, press **End session** (confirm when asked).
2. The **Battle Report** appears automatically: the winner, final scores, a timeline, how each student did, and an auto-generated analysis.
3. You can type in **Learning outcomes** and **improvement areas** and save them.
4. To find an old report later: **Sessions** page → the ended session → **Report**.

---

## Part 7 — Shut down

1. Close the two black windows (**Gateway** and **CMS**). That stops the game.
2. Close the app on the iPads.

Your data (accounts, past sessions, reports) is saved automatically and will be there next time you start the system.

---

## If something goes wrong

| What you see | What to do |
|---|---|
| Students can't reach the page | Check they typed the **exact whiteboard address** and are on `CWAG_CITY-WIFI`. Confirm the **CMS (5000)** window is still open. |
| No fire/effects on the Lego city when Red attacks | Check the iPad app is open and pointed at the city, and the **Gateway (8080)** window is open. Re-calibrate the iPad if the effects are in the wrong place. |
| The control room shows "gateway unreachable" | The **Gateway (8080)** window closed or didn't start. The game still works; re-run `start_all.bat` to bring the gateway back. |
| A student is on the wrong team | Sessions page → the session → reassign them to the correct team. |
| Scores look wrong | Live Dashboard → **Set scores** to correct them, or **Reset 0/0**. |
| "Port already in use" when starting | An old copy is running. Close other Gateway/CMS windows or restart the PC, then try again. |
| The iPad app won't open | Make sure the VITURE glasses are plugged in **before** opening the app. |

---

## Important note about the iPads (please read)

The iPad app is signed with an Apple certificate that **can expire**. If the app suddenly refuses to open after some weeks, the certificate has lapsed and the app must be **re-installed from a Mac** by the developer or with the Apple Developer account. This is an Apple restriction, not a fault in the app. Keep the developer's contact handy for this.

---

*Questions or problems: contact Vedant Jadhav — vedant.jdv@gmail.com*
