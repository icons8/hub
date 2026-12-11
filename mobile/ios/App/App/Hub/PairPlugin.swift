import Capacitor
import CryptoKit
import HubKit
import UIKit
import UserNotifications

/// Pairing with a hub (§3.3): a device key made here that never leaves the Secure Enclave, a push key for the hub's
/// encrypted pushes, one request over the pinned channel with the QR's one-time token. The hub answers with the
/// device's certificate; from then on every request carries it (mutual TLS). The same steps as the Android Pairing.
enum Pairing {
    struct Failed: Error {
        let code: String
        let detail: String
    }

    struct Paired {
        let device: String
        let hub: String
        let status: String?
    }

    /// The new key and all the hub gives for it go into the next slot of the Vault; the pairing in use (pairing again)
    /// stays until all of it is in, so a refused code or a broken network leaves the hub as it was (the audit, 08.12).
    static func pair(_ channel: Channel, token: String, phone: String) throws -> Paired {
        let route = channel.route
        let slot = Vault.nextSlot(route)
        let key: SecKey
        do { key = try Vault.makeDeviceKey(route, slot: slot) } catch {
            Vault.forgetSlot(route, slot)
            throw Failed(code: "pair_failed", detail: "\(error)")
        }
        do {
            guard let pub = SecKeyCopyPublicKey(key),
                  let point = SecKeyCopyExternalRepresentation(pub, nil) as Data? else {
                throw Failed(code: "pair_failed", detail: "no public key")
            }
            let spki = Der.p256Spki(point: Array(point))
            let name = String(phone.prefix(64))
            let csr = try Der.csr(spki: spki, name: name) { info in
                var err: Unmanaged<CFError>?
                guard let sig = SecKeyCreateSignature(key, .ecdsaSignatureMessageX962SHA256, Data(info) as CFData, &err)
                else { throw err!.takeRetainedValue() as Error }
                return Array(sig as Data)
            }
            let push = Curve25519.KeyAgreement.PrivateKey()
            let body: [String: Any] = [
                "v": 1, "token": token, "csr": Der.pem(csr), "name": name, "model": model(),
                "os": "iOS \(UIDevice.current.systemVersion)",
                "push_key": Der.base64url(push.publicKey.rawRepresentation),
            ]
            // no device certificate yet: the hub answers this one path without it
            let client = HubClient(channel: channel, identity: { nil }, cookies: CookieJar(), saveCookies: { _ in })
            let json = try JSONSerialization.data(withJSONObject: body)
            var (status, text) = try send(client, json)
            if status == 503, String(decoding: text, as: UTF8.self).contains("\"busy\"") {   // the hub's file of devices
                Thread.sleep(forTimeInterval: 2)                                             // held by another process
                (status, text) = try send(client, json)
            }
            let answer = (try? JSONSerialization.jsonObject(with: text) as? [String: Any]) ?? [:]
            guard status == 200 else {
                let c = answer["code"] as? String ?? ""
                throw Failed(code: c.isEmpty ? "http_\(status)" : c, detail: "pair: \(status)")
            }
            guard let pem = answer["cert"] as? String, let cert = certificate(pem) else {
                throw Failed(code: "bad_cert", detail: "no certificate")
            }
            guard let certKey = SecCertificateCopyKey(cert),
                  let certPoint = SecKeyCopyExternalRepresentation(certKey, nil) as Data?, certPoint == point else {
                throw Failed(code: "bad_cert", detail: "not our key")
            }
            guard let device = answer["device"] as? String, LinkPolicy.matches(device, "^[a-z2-7]{26}$") else {
                throw Failed(code: "bad_answer", detail: "device id")
            }
            do { try Vault.keepCertificate(route, cert, slot: slot) } catch {
                throw Failed(code: "pair_failed", detail: "\(error)")
            }
            var ch: [String: Any] = ["s": channel.s, "k": channel.pin]
            if let d = channel.dialPort { ch["dial"] = d }
            guard Vault.turn(route, to: slot, push: push.rawRepresentation, device: Data(device.utf8),
                             channel: try JSONSerialization.data(withJSONObject: ch)) else {
                throw Failed(code: "pair_failed", detail: "the Keychain did not keep the pairing")
            }
            let status2 = (answer["status"] as? String).flatMap { $0.hasPrefix("https://") ? $0 : nil }
            return Paired(device: device, hub: answer["hub"] as? String ?? "", status: status2)
        } catch {
            if Vault.slot(route) != slot { Vault.forgetSlot(route, slot) }   // the pairing in use stays
            if let f = error as? Failed { throw f }
            if let c = error as? ChannelFailure { throw Failed(code: c.reason, detail: c.detail) }
            throw Failed(code: "pair_failed", detail: "\(error)")
        }
    }

    static func send(_ client: HubClient, _ json: Data) throws -> (Int, Data) {
        try client.request("POST", "/connect/v1/pair", json: json)
    }

    static func certificate(_ pem: String) -> SecCertificate? {
        let b = pem.components(separatedBy: "\n").filter { !$0.hasPrefix("-----") }.joined()
        guard let der = Data(base64Encoded: b) else { return nil }
        return SecCertificateCreateWithData(nil, der as CFData)
    }

    static func model() -> String {
        var s = utsname()
        uname(&s)
        let m = withUnsafeBytes(of: s.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
        return ProcessInfo.processInfo.environment["SIMULATOR_MODEL_IDENTIFIER"] ?? m
    }
}

/// The shell's pairing: pair({s, r, k, t, n}) after the person confirmed "Pair with <n>?" on the screen, and forget(r).
@objc(PairPlugin)
public class PairPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "PairPlugin"
    public let jsName = "HubPair"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "pair", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "forget", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "openSettings", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "environment", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "decode", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "paste", returnType: CAPPluginReturnPromise),
    ]

    /// Where the app runs: `mac` — an iPhone app on an Apple Silicon Mac (no camera for the scanner: the shell asks for
    /// a picture of the code instead). A build without this method says nothing, and the shell takes it for a phone.
    @objc func environment(_ call: CAPPluginCall) {
        call.resolve(["mac": ProcessInfo.processInfo.isiOSAppOnMac])
    }

    /// The QR strings of a picture the shell read (a dropped or chosen file, a pasted image): {image: base64} →
    /// {codes: [string]}. What a string is — the shell's own check, the same as for the scanner's. Codes: no_qr — a
    /// picture with none, bad_image — not a picture, or too big; `paste` adds no_picture — nothing to read on the clipboard.
    @objc func decode(_ call: CAPPluginCall) {
        guard let b64 = call.getString("image"), b64.utf8.count <= QRImage.maxBytes / 3 * 4 + 8,
              let data = Data(base64Encoded: b64) else { return call.reject("bad image", "bad_image") }
        Self.read(data, call)
    }

    /// The same from the clipboard (the shell's "Paste" and the keys when the page's paste event brings no picture):
    /// a screenshot taken to the clipboard (⌘⇧⌃4) is a PNG there.
    @objc func paste(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            let board = UIPasteboard.general
            var data: Data?
            for type in ["public.png", "public.jpeg", "public.tiff"] where data == nil { data = board.data(forPasteboardType: type) }
            if data == nil { data = board.image?.pngData() }
            guard let data else { return call.reject("no picture on the clipboard", "no_picture") }
            Self.read(data, call)
        }
    }

    private static func read(_ data: Data, _ call: CAPPluginCall) {
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                call.resolve(["codes": try QRImage.decode(data)])
            } catch QRImage.Failure.noCode {
                call.reject("no code in the picture", "no_qr")
            } catch {
                call.reject("not a usable picture", "bad_image")
            }
        }
    }

    @objc func pair(_ call: CAPPluginCall) {
        guard let dial = HubViewPlugin.dialPort(call.getString("dial")) else { return call.reject("bad dial", "bad_link") }
        guard let channel = try? Channel(route: call.getString("r") ?? "", s: call.getString("s") ?? "",
                                         pin: call.getString("k") ?? "", dialPort: dial) else {
            return call.reject("bad link", "bad_link")
        }
        let token = call.getString("t") ?? ""
        guard LinkPolicy.matches(token, "^[A-Za-z0-9_-]{16,64}$") else { return call.reject("bad token", "bad_link") }
        let phone = UIDevice.current.name
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                let p = try Pairing.pair(channel, token: token, phone: phone)
                var ret: [String: Any] = ["device": p.device, "hub": p.hub]
                if let s = p.status { ret["status"] = s }
                call.resolve(ret)
                Pushes.afterPairing()
            } catch let f as Pairing.Failed {
                NSLog("HubPair failed: %@ (%@)", f.code, f.detail)
                call.reject(f.detail, f.code)
            } catch {
                call.reject("\(error)", "pair_failed")
            }
        }
    }

    @objc func forget(_ call: CAPPluginCall) {
        guard let r = call.getString("r") else { return call.reject("no route") }
        guard LinkPolicy.matches(r, "^[a-z2-7]{26}$") else { return call.reject("bad route") }
        Vault.forget(r)
        PageStore.forget(route: r)   // the page's document and strings kept for its start
        Pushes.clearHub(r)
        call.resolve()
    }

    /// The app's page in the phone's Settings (the camera refused: the system asks only once, the rest is there).
    @objc func openSettings(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            guard let url = URL(string: UIApplication.openSettingsURLString) else { return call.reject("no settings") }
            UIApplication.shared.open(url) { _ in call.resolve() }
        }
    }
}
