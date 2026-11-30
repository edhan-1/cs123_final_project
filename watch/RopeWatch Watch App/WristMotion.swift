// The wrist's motion for jump rope mode ("Track: watch" on the drive page): its upward
// acceleration with gravity taken out, 50 times a second, sent to the iPhone app in
// batches of 4. The iPhone app passes them on to the Pi. See ../README.md.
//
// Why upward acceleration: going round a circle, the hand's acceleration points at the
// circle's centre, so at the bottom of each turn it points straight up, at its strongest.
// The page takes its peaks as the bottoms of the turns. No calibration.

import CoreMotion
import Foundation
import WatchConnectivity
import WatchKit

@MainActor
final class WristMotion: NSObject, ObservableObject {
    @Published var running = false
    @Published var phoneReachable = false
    @Published var up = 0.0  // the latest upward acceleration, in g
    @Published var perSecond = 0.0  // samples sent a second

    static let rate = 50.0  // samples a second
    static let batch = 4  // samples a message

    private let motion = CMMotionManager()
    private var runtime: WKExtendedRuntimeSession?
    private var times: [Double] = []
    private var ups: [Double] = []
    private var uptimeToUnix = 0.0  // motion timestamps count from boot; the page wants clock time
    private var sentSamples = 0
    private var countSince = Date()

    override init() {
        super.init()
        if WCSession.isSupported() {
            WCSession.default.delegate = self
            WCSession.default.activate()
        }
    }

    func start() {
        guard !running, motion.isDeviceMotionAvailable else { return }
        // An extended runtime session (physical therapy) keeps the app and its sensors
        // running with the wrist down and the screen off.
        let session = WKExtendedRuntimeSession()
        session.delegate = self
        session.start()
        runtime = session
        uptimeToUnix = Date().timeIntervalSince1970 - ProcessInfo.processInfo.systemUptime
        motion.deviceMotionUpdateInterval = 1.0 / Self.rate
        motion.startDeviceMotionUpdates(to: .main) { [weak self] m, _ in
            if let m { self?.add(m) }
        }
        running = true
    }

    func stop() {
        motion.stopDeviceMotionUpdates()
        runtime?.invalidate()
        runtime = nil
        times.removeAll()
        ups.removeAll()
        running = false
    }

    private func add(_ m: CMDeviceMotion) {
        // CoreMotion reads like the raw accelerometer: gravity points down, and
        // userAcceleration is the reverse of the watch's real acceleration. So the real
        // acceleration upward is userAcceleration along gravity's direction.
        let g = m.gravity, a = m.userAcceleration
        let length = max((g.x * g.x + g.y * g.y + g.z * g.z).squareRoot(), 1e-6)
        let upNow = (a.x * g.x + a.y * g.y + a.z * g.z) / length
        times.append(uptimeToUnix + m.timestamp)
        ups.append(upNow)
        up = upNow
        if times.count >= Self.batch { send() }
    }

    private func send() {
        let payload: [String: Any] = ["t": times, "up": ups, "sent": Date().timeIntervalSince1970]
        let count = times.count
        times.removeAll(keepingCapacity: true)
        ups.removeAll(keepingCapacity: true)
        let session = WCSession.default
        guard session.activationState == .activated, session.isReachable,
              let data = try? JSONSerialization.data(withJSONObject: payload) else { return }
        session.sendMessageData(data, replyHandler: nil, errorHandler: nil)
        sentSamples += count
        let now = Date(), seconds = now.timeIntervalSince(countSince)
        if seconds >= 1 {
            perSecond = Double(sentSamples) / seconds
            sentSamples = 0
            countSince = now
        }
    }

    fileprivate func setReachable(_ reachable: Bool) { phoneReachable = reachable }
    fileprivate func runtimeEnded() { if running { stop() } }
}

extension WristMotion: WCSessionDelegate {
    nonisolated func session(_ session: WCSession, activationDidCompleteWith activationState: WCSessionActivationState,
                             error: Error?) {
        let reachable = session.isReachable
        Task { @MainActor in self.setReachable(reachable) }
    }

    nonisolated func sessionReachabilityDidChange(_ session: WCSession) {
        let reachable = session.isReachable
        Task { @MainActor in self.setReachable(reachable) }
    }
}

extension WristMotion: WKExtendedRuntimeSessionDelegate {
    nonisolated func extendedRuntimeSessionDidStart(_ extendedRuntimeSession: WKExtendedRuntimeSession) {}

    nonisolated func extendedRuntimeSessionWillExpire(_ extendedRuntimeSession: WKExtendedRuntimeSession) {}

    nonisolated func extendedRuntimeSession(_ extendedRuntimeSession: WKExtendedRuntimeSession,
                                            didInvalidateWith reason: WKExtendedRuntimeSessionInvalidationReason,
                                            error: Error?) {
        Task { @MainActor in self.runtimeEnded() }  // it ran out (an hour at most): press Start again
    }
}
