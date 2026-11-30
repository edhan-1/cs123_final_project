// Passes the watch's motion (WatchConnectivity, over Bluetooth) on to the Pi (a
// WebSocket, over the Wi-Fi): ws://<Pi address>:8021/watch?token=<token>. Every batch
// is passed on as it is. Reconnects by itself every 2 s while Connect is on.
//
// Or, with "Send this phone's motion" on, sends the phone's own motion instead,
// worked out the same way as on the watch (WristMotion.swift): the upward acceleration
// with gravity taken out, 50 a second, 4 to a message. Tape the phone to the rope
// handle, or wear it on the turning forearm. The watch's messages are dropped meanwhile.

import CoreMotion
import Foundation
import WatchConnectivity

@MainActor
final class PhoneRelay: NSObject, ObservableObject {
    @Published var status = "Not connected"
    @Published var watchStatus = "Watch: no motion yet"
    @Published var batches = 0
    @Published var wanted = false  // Connect pressed (and not Disconnect)
    @Published var phoneMotion = false  // sending this phone's motion instead of the watch's
    @Published var up = 0.0  // this phone's latest upward acceleration, in g

    private let motion = CMMotionManager()
    private var times: [Double] = []
    private var ups: [Double] = []
    private var tilts: [Double] = []  // gravity along the phone's long side: the handle's tilt (see addPhoneMotion)
    private var uptimeToUnix = 0.0  // motion timestamps count from boot; the page wants clock time
    private var passedOn = 0  // batches passed on (shown once a second: redrawing 12 times a second is wasteful)
    private var shownUpAt = Date.distantPast

    private var socket: URLSessionWebSocketTask?
    private var url: URL?
    private var lastBatch = Date.distantPast
    private var timer: Timer?

    override init() {
        super.init()
        if WCSession.isSupported() {
            WCSession.default.delegate = self
            WCSession.default.activate()
        }
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.showWatch() }
        }
    }

    func connect(address: String, token: String) {
        let host = address.trimmingCharacters(in: .whitespaces), key = token.trimmingCharacters(in: .whitespaces)
        guard let u = URL(string: "ws://\(host):8021/watch?token=\(key)") else {
            status = "That address doesn't look right"
            return
        }
        url = u
        wanted = true
        open()
    }

    func disconnect() {
        wanted = false
        socket?.cancel(with: .goingAway, reason: nil)
        socket = nil
        status = "Not connected"
    }

    private func open() {
        guard wanted, let url else { return }
        socket?.cancel(with: .goingAway, reason: nil)
        let task = URLSession.shared.webSocketTask(with: url)
        socket = task
        status = "Connecting to \(url.host ?? "the Pi")…"
        task.resume()
        // URLSession answers on a background thread: these closures are @Sendable (not tied to
        // the main thread) and hop back to it themselves
        task.sendPing { @Sendable [weak self] error in  // answers once the connection is open (or failed)
            let message = error?.localizedDescription
            Task { @MainActor in self?.opened(task, failure: message) }
        }
        listen(task)
    }

    private func opened(_ task: URLSessionWebSocketTask, failure: String?) {
        guard task === socket else { return }
        if let failure {
            status = "Couldn't connect: \(failure) (the address, the token, and is drive_both.py running?)"
            retry()
        } else {
            status = "Connected to the Pi"
        }
    }

    private func listen(_ task: URLSessionWebSocketTask) {
        task.receive { @Sendable [weak self] result in  // the Pi sends nothing; this notices the connection closing
            var failure: String?
            if case .failure(let e) = result { failure = e.localizedDescription }
            Task { @MainActor in
                guard let self, task === self.socket else { return }
                if let failure {
                    self.status = "Disconnected: \(failure)"
                    self.retry()
                } else {
                    self.listen(task)
                }
            }
        }
    }

    private func retry() {
        socket = nil
        guard wanted else { return }
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 2_000_000_000)
            if self.wanted && self.socket == nil { self.open() }
        }
    }

    func setPhoneMotion(_ on: Bool) {
        if on {
            guard motion.isDeviceMotionAvailable, !motion.isDeviceMotionActive else { return }
            uptimeToUnix = Date().timeIntervalSince1970 - ProcessInfo.processInfo.systemUptime
            motion.deviceMotionUpdateInterval = 1.0 / 50.0
            motion.startDeviceMotionUpdates(to: .main) { [weak self] m, _ in
                if let m { self?.addPhoneMotion(m) }
            }
        } else {
            motion.stopDeviceMotionUpdates()
            times.removeAll()
            ups.removeAll()
            tilts.removeAll()
        }
        phoneMotion = on
    }

    private func addPhoneMotion(_ m: CMDeviceMotion) {
        // As on the watch: userAcceleration is the reverse of the real acceleration, and
        // gravity points down, so the real acceleration upward is userAcceleration along gravity.
        let g = m.gravity, a = m.userAcceleration
        let length = max((g.x * g.x + g.y * g.y + g.z * g.z).squareRoot(), 1e-6)
        let upNow = (a.x * g.x + a.y * g.y + a.z * g.z) / length
        times.append(uptimeToUnix + m.timestamp)
        ups.append(upNow)
        // Taped along the rope handle, top end towards the rope: gravity along the phone's
        // long side (y) is about -1 g when the rope end points up and +1 g when it points
        // down. The handle tilts that way once a turn, smoothly at any speed.
        tilts.append(g.y)
        if Date().timeIntervalSince(shownUpAt) > 0.1 {  // the screen: 10 times a second is plenty
            up = upNow
            shownUpAt = Date()
        }
        guard times.count >= 4 else { return }
        let payload: [String: Any] = ["t": times, "up": ups, "tilt": tilts, "sent": Date().timeIntervalSince1970]
        times.removeAll(keepingCapacity: true)
        ups.removeAll(keepingCapacity: true)
        tilts.removeAll(keepingCapacity: true)
        if let data = try? JSONSerialization.data(withJSONObject: payload) { forward(data) }
    }

    fileprivate func fromWatch(_ data: Data) {
        if !phoneMotion { forward(data) }  // only one source at a time
    }

    fileprivate func forward(_ data: Data) {
        lastBatch = Date()
        passedOn += 1
        guard let socket, let text = String(data: data, encoding: .utf8) else { return }
        socket.send(.string(text)) { @Sendable _ in }
    }

    private func showWatch() {
        batches = passedOn
        if phoneMotion {
            watchStatus = "Sending this phone's motion (the watch's is ignored)"
        } else if Date().timeIntervalSince(lastBatch) < 1 {
            watchStatus = "Watch: sending"
        } else if WCSession.default.isReachable {
            watchStatus = "Watch: connected, not sending (press Start on the watch)"
        } else {
            watchStatus = "Watch: not reachable (open the watch app)"
        }
    }
}

extension PhoneRelay: WCSessionDelegate {
    nonisolated func session(_ session: WCSession, activationDidCompleteWith activationState: WCSessionActivationState,
                             error: Error?) {}

    nonisolated func sessionDidBecomeInactive(_ session: WCSession) {}

    nonisolated func sessionDidDeactivate(_ session: WCSession) { session.activate() }

    nonisolated func session(_ session: WCSession, didReceiveMessageData messageData: Data) {
        Task { @MainActor in self.fromWatch(messageData) }
    }
}
