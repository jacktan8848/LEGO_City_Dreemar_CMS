# Device Testing Runbook — AR Lego City

_Last updated 2026-07-14. Target: full end-to-end test before travel (~29 Jul), hard deadline 2 Aug 2026._

> ## ⚠ Two rules that decide everything
>
> **1. The Mac is a BUILD machine only — it is NOT needed on demo day.** Its one job is to build the app and install it on the iPads. After that the iPads are self-contained. On demo day you run **only your Windows laptop** (CMS + gateway) + the iPads + glasses. The Mac never has to travel or be present.
>
> **2. You cannot rebuild without the Mac — so do ALL device testing WHILE you have it.** Get the app to a *fully-tested, working-against-the-real-Lego-city* state before the Mac (and the iPads) go away. If you build now, travel, then hit a bug at the demo, there's no way to fix it. Treat "Mac available" as your real deadline, not "demo day." With the **paid** Apple Developer account the installed app stays valid ~1 year, so it won't expire between building and the demo.

## The three layers and what each one needs

| Layer | Hardware | Needs a Mac? | Needs Apple account? |
|---|---|---|---|
| CMS + Gateway | Windows PC | No | No | **DONE & tested** |
| Unity AR app | iPad Pro 12.9" 6th gen | **YES** (to build) | Yes — **paid** account for a build that lasts ~1 year (free ID works but expires in 7 days) |
| VITURE Pro XR glasses | plug into iPad USB-C | No | No — plug-and-play display |

**Key realisation:** the VITURE glasses are a *wearable monitor*, not a headset. There is **no VR build**. They mirror whatever the iPad displays over USB-C. So your entire build/deploy problem is **just the iPad**. Everything else is downstream of it.

---

## Phase 0 — Mac-free prep (do this NOW on the Windows laptop)

Prove the integration works before you ever touch a Mac or iPad, so you don't burn the physical window debugging logic.

- **0.1** Install Unity Hub, then Unity **6000.3.11f1** (this EXACT version — the project uses it). Add the "iOS Build Support" module.
- **0.2** Unity Hub → Add → open `C:\Users\vedan\Documents\Dreemar-AR-LegoCity\ARLegoCity`. First open re-imports assets (10–30 min).
- **0.3** Confirm it **compiles with zero errors** (Console window). Compile errors are the first thing to fix — this is the biggest unverified unknown in the whole project.
- **0.4** Open `SampleScene`, press **Play**. Use the on-screen **TrainerConsole** to fire events manually and confirm the VFX (fire/smoke/water) trigger. (`EventListener.disablePollingInEditor` is `true` by default, so polling is off in the Editor.)
- **0.5** **Full-loop desk test:** set `EventListener.disablePollingInEditor = false`, keep `emitterURL = http://localhost:8080`, run the gateway + CMS on the same PC, log into the CMS as Red, fire "Attack Power Station". The Editor scene should react within ~1s. **This proves gateway → Unity works with zero Apple hardware.**

---

## Phase 1 — Build onto the iPad (needs Mac + Apple account)

- **1.1** On the Mac: install Unity Hub + Unity **6000.3.11f1** (exact version) + **iOS Build Support**.
- **1.2** Get the project onto the Mac: `git clone` the repo (or copy the folder) — but **do NOT copy the `Library/` folder**; let the Mac re-import it (30–60 min first time). Copying Library between machines corrupts it.
- **1.3** **Give the control PC a FIXED IP first.** Decide the address the Windows PC will use on the demo network and set it as a static IP (e.g. `192.168.1.50`) — not a DHCP-assigned one that can change. Why: the gateway address is baked into the app at build time (next step). If the PC's IP changes between build day and demo day, the iPads won't find the gateway and you'd need the Mac to rebuild — which you won't have. A fixed IP makes the build work every time.
- **1.4** **THE critical pre-build change:** in `SampleScene`, select the **`EventListener`** object and set **`emitterURL`** to `http://<that-fixed-PC-IP>:8080` (e.g. `http://192.168.1.50:8080`). On the iPad, `localhost` = the iPad itself, so it finds nothing and shows no effects. **This is the #1 thing that breaks on device.** Confirm the same fixed IP is what the PC actually uses when you run the CMS on test/demo day.
- **1.5** Switch platform to **iOS** in Build Settings → Build → produces an Xcode project.
- **1.6** Open in Xcode → Settings → Accounts → sign in with the **paid Apple Developer account** → set the Signing Team to that team, enable "Automatically manage signing" (a paid-account build stays valid ~1 year; a free-ID build dies in 7 days).
- **1.7** Plug **each iPad** in via USB-C in turn, pick it as the run target, press **Run** to install. Do **both** iPads. First install on each: Settings → General → VPN & Device Management → **trust** the developer certificate.
- **1.8** **Build everything and test it (Phase 2) while the Mac is still with you** — see the ⚠ box at the top. No rebuilds are possible once the Mac is gone.

---

## Phase 2 — Physical integration test (iPad + PC + Lego city)

- **2.1** Put the PC and iPad on the **same WiFi**. The air-gapped CWAG router is ideal (no internet needed). A plain router or a phone hotspot also works. **Avoid guest/public WiFi** — "AP isolation" blocks device-to-device traffic.
- **2.2** **Windows Firewall:** allow inbound TCP on ports **8080** and **5000**, or the iPad can't reach the PC. _(Claude can set this rule up for you.)_
- **2.3** Start the gateway + CMS on the PC (`gateway\start_all.bat`).
- **2.4** Launch the app on the iPad. iOS pops **"allow Local Network access"** — you **MUST tap Allow**, or polling fails silently. (If missed: Settings → Privacy & Security → Local Network → enable the app.)
- **2.5** Point the iPad camera at the Lego city, let AR anchor.
- **2.6** From the CMS Red/Teacher panels, fire each event and confirm on the Lego city through the iPad screen:
  - Attack Power Station → fire / smoke / arc flash at substation
  - Attack Water → water plume / discolouration
  - Multi-target → both at once
  - Blue "Deploy Emergency Response" → clears
  - Teacher TV announcement → announcer UI + ticker
- **2.7** Confirm ~1s latency and no missed/duplicate events.
- **2.8** **Test BOTH iPads at once** — with both apps open and pointed at the city, fire one attack and confirm it shows on **both** (the gateway v1.1.0 delivers every event to every device). This is the multi-device path; it's only ever been verified in simulation, so this is where it gets proven for real.

---

## Phase 3 — VITURE Pro XR glasses (~5 minutes)

- **3.1** Plug the VITURE glasses into the iPad's USB-C port. They appear as an external display in seconds — no app, no pairing.
- **3.2** They mirror the iPad; the wearer sees the iPad's AR view of the Lego city.
- **3.3** For a long session, use the VITURE **USB-C charging adapter / neckband** so the iPad stays powered while the glasses occupy the port.
- **3.4** **Ergonomics to settle with your supervisor:** the iPad camera must point at the Lego city while someone wears the mirroring glasses. Decide the physical rig (tripod/mount for the iPad?) before the event — this is a setup decision, not a software one.

---

## Phase 4 — Full dress rehearsal

Everything together on the CWAG WiFi: run a complete mock battle end-to-end with the CMS driving, iPad showing AR on the Lego city, glasses mirroring. This is your "test everything once."

---

## Time-wasters — know these in advance, don't discover them

- **`localhost` or a changing IP in `emitterURL`** → nothing works on the iPad. Set it to the PC's **fixed** IP (Phase 1.3–1.4), and make sure the PC actually uses that IP on demo day.
- **iOS "Local Network" permission denied** → silent failure. Re-enable in Settings → Privacy → Local Network.
- **Windows Firewall** blocking 8080/5000 → iPad can't reach the PC.
- **Signing account** → build with the **paid** Apple Developer account (valid ~1 year). A free Apple ID expires in **7 days** and caps at 3 apps — fine for a quick test, unworkable for the demo/handover.
- **Rebuilds need the Mac** → finish and fully test everything before the Mac leaves. There is no way to change the app afterwards.
- **Unity version mismatch** → re-import errors. Use **6000.3.11f1** on every machine.
- **Copying `Library/` between machines** → corruption. Let each machine re-import.
- **Guest/public WiFi (AP isolation)** → devices can't see each other. Use the CWAG router or a hotspot.
- **Only one USB-C port on the iPad** → glasses + power needs the VITURE charging adapter.
