# Privacy policy: Hub by Icons8 for phones

*Effective December 9, 2026. Published at https://icons8.github.io/hub/privacy/ (the published page also gives the
company's contact address).*

Hub by Icons8 ("the app") is the phone app for Hub, the open-source hub that runs AI agents on your own computer. The
app is published by Icons8 LLC ("we"). This policy says what the app does with your data. In short: the app has no
account, no ads, no analytics and no tracking; what you see and type in it travels encrypted end to end between your
phone and your own hub.

## What stays on your phone

- The list of hubs you paired, the hub's key the app checks, and this phone's own key for the hub (kept in the
  phone's secure storage: the Keychain or the Android Keystore).
- The hub's page data the system keeps for a web page (cookies, cache), separately for each hub.

Removing a hub in the app, or deleting the app, removes them.

## What goes to your hub

Everything you do in the app — the hub's page, your messages and answers, voice messages, photos and files you attach,
the push token that lets your hub notify this phone — goes to the hub you paired, which runs on your own computer
and is under your control. It travels over TLS from the phone to the hub itself, checked against the hub's key that
came in the pairing QR code: nobody in between, including us, can read it. What your hub does with it is decided by
you and by the hub's settings, not by this app.

## What our connection service sees

Outside your home network the app reaches your hub through hub-connect, a connection service Icons8 runs, and the
hub's notifications go through it to Apple or Google. The service moves encrypted bytes without decrypting them.
To do this it sees:

- your hub's route (a fingerprint of the hub's key, with no name) and the server name in the connection,
- the network (IP) addresses of the phone and the hub, when connections open and how many bytes they carry,
- the push token of the phone and the size of each encrypted notification.

It does not see the page, your messages, answers, files, cookies, the hub's password or the text of notifications.
The service itself keeps no logs at the application level and no database. The gateway in front of it keeps a
technical log of connections: the client's IP address, the time, the amount of data transferred and the duration,
and for HTTPS requests the path without parameters and the User-Agent. This log is kept for 3 days and is used only
to run the service and keep it secure; the content of connections never gets into it. None of this is sold or
shared for advertising.

At home the app can connect to your hub directly over the local network, without the service.

## Notifications through Apple and Google

A notification is delivered by Apple Push Notification service (iPhone) or Firebase Cloud Messaging (Android). They
receive the push token, a neutral title ("Hub") and an encrypted block that only the app on your phone can open; the
text is decrypted on the phone. Their handling is described in Apple's and Google's privacy policies. On Android,
Firebase Cloud Messaging creates an installation identifier on the phone to deliver notifications.

## Permissions the app asks for

- **Camera**: to scan the hub's pairing QR code and to take photos you choose to attach in the hub. Photos go only to
  your hub.
- **Microphone**: to record voice messages and dictation when you hold or tap the microphone button on the hub's page,
  and to listen while voice control of the hub is on (it is off until you turn it on). The app sends the sound only to
  your hub.
- **Local network**: to open your hub directly when the phone is on the same network as the hub.
- **Notifications**: to tell you when a session waits for you. You can turn them off in the phone's settings.

Each is asked when first needed and can be refused; the app keeps working without it, minus that feature.

## Children

The app is a tool for developers and is not directed to children under 13. It does not knowingly collect data from
children.

## Your choices and rights

You can unpair a phone on the hub's page (Settings → General → Devices → Unpair), remove a hub in the app, turn
notifications off, or delete the app. We hold no account or profile about you. Questions or requests about your data:
the developer e-mail on the app's store page, or an issue at https://github.com/icons8/hub/issues.

## Changes

If this policy changes, the new version is published at the same address with its date.
