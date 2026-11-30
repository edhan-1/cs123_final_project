// The watch's screen: Start / Stop, and whether the motion is going out.
import SwiftUI

struct ContentView: View {
    @StateObject private var wrist = WristMotion()

    var body: some View {
        VStack(spacing: 6) {
            Text(wrist.running ? "Sending" : "Stopped").font(.headline)
            Text(wrist.phoneReachable ? "iPhone: connected" : "iPhone: open its app").font(.footnote)
            Text(String(format: "up %+.2f g", wrist.up)).font(.system(.title3, design: .monospaced))
            Text(String(format: "%.0f a second", wrist.perSecond)).font(.footnote)
            Button(wrist.running ? "Stop" : "Start") {
                if wrist.running { wrist.stop() } else { wrist.start() }
            }
            .tint(wrist.running ? .red : .green)
        }
    }
}
