# The stores' listing of the phone app

What Google Play and the App Store show for the app, in English (the other languages are kept with the store accounts). The screens are shot from
the demo stand, `tools/dev/readme_demo.py serve <port> <empty folder> store|store-iphone|store-android`; the icon and Play's feature graphic are in `play/`. The answers about data are in
`privacy.md` (the policy itself and the stores' forms, both from the code).

| Field | Limit | Value |
|---|---|---|
| Package / bundle id | | `com.icons8.hub.mobile` |
| Developer | | Icons8 LLC |
| Category | | Play: Productivity. App Store: Productivity, second Developer Tools |
| Price | | Free, no in-app purchases, no ads |
| Content rating | | Play: Everyone. App Store: 16+ (Unrestricted Web Access: yes, a hub is opened by any web address typed); no user-generated content shared with others |
| Website, support | | https://github.com/icons8/hub |
| Privacy policy | | https://icons8.github.io/hub/privacy/ |

## English

**Name** (30): Hub by Icons8

**Subtitle** (App Store, 30): Remote for AI coding agents

**Short description** (Play, 80): Remote for AI coding agents on your computer: see their questions, answer them

**Keywords** (App Store, 100): approval,inbox,monitor,notification,control,manager,orchestrator,alert,session,code,vibe,team,mobile

**Promotional text** (App Store, 170): Your agents work on your computer. When one has a question, it comes to your phone as a card: answer with a tap, follow the work, give the next task.

**Description** (4000):

Your AI coding agents work on your computer. Their questions come to your phone, and your answers go back.

Hub by Icons8 is the phone app for Hub, the free and open-source dispatcher of AI coding sessions. The hub runs on your computer or your own server and keeps your sessions in order: run 100 Claude Code or Codex sessions like 5. The app connects your phone to that hub. It does not run agents or code on the phone, and it needs a hub of your own: github.com/icons8/hub

What you do from the phone
• Answer only the decisions. A question from a session arrives as a card with buttons and a notification. Answer with a tap or in your own words; the answer goes to the session that asked.
• See one feed, with what needs you on top. Every session in one list; "Now" shows only what waits for you, what is new and what is working.
• Give the next task. Tell the hub's coordinator what you need in plain words, typed or dictated: on your computer it decides who does what, starts the right session and brings the result back.
• Open the files the agents made. Reports, screenshots and pages open right in the app.

Private by design
• Your hub stays on your computer, with your code and credentials. A phone paired by the QR code talks to it encrypted end to end, checked against your hub's key: directly over your Wi-Fi when it can, otherwise through the Icons8 connection service, which cannot read your pages, messages or notifications.
• No account, no ads, no tracking.

Getting started
1. Set up Hub on your computer: github.com/icons8/hub
2. On the hub's page, open Settings → General → Devices and tap "Pair a phone or Mac".
3. Scan the QR code with the app or with the phone's camera.

Claude Code is a product of Anthropic, Codex is a product of OpenAI. Hub is an independent product of Icons8, not affiliated with or endorsed by either company.

**Screenshots** (the captions, in the stores' order):
1. Your AI agents ask, you answer
2. See what needs you first
3. Follow the work on your computer
4. Give a task, the hub hands it out
5. Runs on your computer

**What's new** (first test build): The first build of Hub for phones: pairing by a QR code, the hub's page, a notification when a session waits for you, a direct connection at home.

## Review notes (App Review, Play's app access)

The app needs a hub to pair with, and a pairing code lives two minutes. Test tracks (Play's internal testing,
TestFlight's internal testers) need no review access. Before a public release the reviewers need a way in — a demo hub
of ours and a way to hand them a fresh code; it is not built yet. Without a hub the first screen shows what the app is
and how to pair.

## The stores' data forms (from the code)

What the app sends off the phone: the hub's page, messages, voice, photos and files, and the push token — all to the
hub the person paired, over TLS from the phone to the hub, pinned to the hub's key (end to end: hub-connect only moves
the bytes). The hub passes the push token to hub-connect for each notification; hub-connect stores nothing
(connect/README.md); the cluster's gateway keeps a 3-day log of connections. No analytics, crash reporting, ads or tracking SDKs: the only third-party SDK is Firebase Cloud
Messaging on Android.

**Google Play — Data safety** (not shown while the app is only on internal testing, filled for the first open track):
- Does the app collect or share user data: Yes.
- Device or other IDs — collected (Firebase Cloud Messaging: the installation ID and the push token), not shared;
  required; purpose: App functionality; not processed ephemerally.
- App info and performance → Other app performance data — collected: the gateway in front of hub-connect logs each
  connection (the IP address, time, bytes, duration; for HTTPS the path without parameters and the User-Agent) and
  keeps it 3 days; not shared; required; purposes: App functionality, Fraud prevention, security and compliance.
  (Play has no data type of its own for an IP address; it is not used for location.)
- Nothing else: the page, messages, audio, photos and files are end to end encrypted to the hub paired by the QR code
  (Play's rule: such data is not declared); a hub opened by address gets them directly from the phone; no location,
  contacts, personal info, financial info, app activity or crash logs.
- All data encrypted in transit: Yes, for the data declared above (it travels over TLS). A hub opened by its web
  address is a page of the person's own server, loaded as a browser would: nothing of it reaches us, and over http it
  is not encrypted; the app warns about it on the address screen.
- Users can request deletion: Yes (remove the hub in the app or delete the app;
  the developer e-mail of the listing; the gateway's log goes by itself after 3 days).
- Permissions declared: camera (QR and photos), microphone (voice messages, dictation, voice control),
  notifications, local network (the direct way at home).

**App Store — App Privacy**: Diagnostics → Other Diagnostic Data, Not Linked to You, purpose App Functionality: the
gateway's 3-day log of connections (IP address, time, bytes, duration). Nothing else is collected: the page and
everything typed go end to end to the person's own hub, and the push token reaches APNs (Apple's own service) and
hub-connect only in the moment of a notification, with nothing stored. No tracking (no App Tracking Transparency
prompt).

**Export compliance** (App Store): the app uses only the system's encryption (TLS, the Keychain, CryptoKit) — exempt
(`ITSAppUsesNonExemptEncryption` false).
