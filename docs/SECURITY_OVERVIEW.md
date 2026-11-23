# Security Overview & Operating Assumptions

_A plain-language summary of how the CMS is secured, what it protects, and the one rule that keeps it safe. For the handover team / TAFE. Last updated 2026-07-23._

---

## The short version

The control system (CMS) is **appropriately secured for what it is: an offline, classroom training tool used by trusted people on an isolated network.** It is **not** built to be exposed to the public internet. As long as it runs on the closed war-games network (as designed), its security is sound. The single most important rule is at the bottom: **keep it offline.**

---

## The security model

This system was deliberately designed to run on the **air-gapped Cyber War Games network** (`CWAG_CITY-WIFI`, VLAN 100) with **no internet connection**. Its security relies on that isolation: only people physically on that closed network can reach it, and those people are the trainer and their students. That assumption is normal and correct for a cyber-range exercise.

---

## What is protected (measures in place)

- **Passwords are securely hashed** (bcrypt) — never stored as plain text.
- **Access control is enforced on the server**, not just hidden in the screen. A Red-team student cannot perform a teacher's or another role's actions; students cannot change session settings. The permission rules were tested and hold.
- **Login is required** for every page and action, and live (real-time) connections from users who aren't logged in are rejected.
- **The database is protected against injection attacks** — all queries are parameterised, so malicious input can't tamper with the database.
- **Secrets are kept out of the shared code** — the database (which holds the password hashes) and the app's secret key are excluded from the code repository, so they can't leak through it.
- **Inputs are validated** — score ranges, session limits, and message lengths are checked.

---

## Known limitations (acceptable while the system stays offline)

Because the system assumes a closed, trusted network, it does **not** include the extra protections a public website needs. On the isolated war-games network these are low-risk; they would matter only if the system were exposed to the internet:

- Traffic uses **HTTP, not HTTPS** (not encrypted on the local network).
- **No login rate-limiting or account lockout** (no protection against repeated password guessing).
- **No CSRF protection**, and cross-origin requests are open.
- Runs on the built-in **development web server**, not a hardened production server.
- **Simple password rules** (short passwords allowed), and it ships with a **default admin password** that must be changed on first use.
- Security events (e.g. login attempts) are **not audit-logged** (game actions are logged).

None of these are defects for the intended offline use — they are the normal trade-offs of a closed-network classroom tool.

---

## ⭐ The one critical rule: keep it offline

**Run this system only on the isolated, air-gapped war-games network — never connect it to the public internet, and never expose its ports (5000, 8080) to the outside.** Its security depends on that isolation. Putting it online would remove the protection its design assumes.

---

## If you ever need to put it online (what it would require)

If a future decision is made to host this beyond the closed network (which is **not recommended**, as it breaks the cyber-range's own security model), the following would need to be added first by a developer:

- HTTPS/TLS encryption
- Login rate-limiting and account lockout
- CSRF protection and restricted cross-origin access
- A production-grade web server
- Stronger password requirements
- Security audit logging

Until those are in place, it should remain offline-only.

---

## Simple security checklist for whoever runs it

- ☐ **Change the default admin password** before the first real session.
- ☐ Give each person their **own account** (don't share logins).
- ☐ Run it **only on the closed war-games network**, never the open internet.
- ☐ Keep the code repository **private** (it should never be public).
- ☐ Keep the **database file backed up** (it holds accounts and session history).
- ☐ Delete or disable accounts that are **no longer needed**.

---

*Questions about security posture: contact the developer (details in the handover agreement).*
