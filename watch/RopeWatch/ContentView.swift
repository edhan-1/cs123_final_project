// The iPhone's screen: the Pi's address and token, Connect, and what is getting through.
// Keep this app open (the phone stays awake while it is): the watch talks to it.
import SwiftUI

struct ContentView: View {
    @StateObject private var relay = PhoneRelay()
    @AppStorage("piAddress") private var address = "10.5.6.103"
    @AppStorage("token") private var token = ""
    @AppStorage("phoneMotion") private var phoneMotionOn = true  // the phone's own motion by default

    var body: some View {
        Form {
            Section("Pi") {
                TextField("Pi address", text: $address)
                    .keyboardType(.numbersAndPunctuation)
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
                TextField("Token (drive_both.py prints it)", text: $token)
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
                Button(relay.wanted ? "Disconnect" : "Connect") {
                    if relay.wanted { relay.disconnect() } else { relay.connect(address: address, token: token) }
                }
            }
            Section("Motion") {
                Toggle("Send this phone's motion", isOn: Binding(get: { relay.phoneMotion },
                                                                  set: { relay.setPhoneMotion($0); phoneMotionOn = $0 }))
                if relay.phoneMotion {
                    Text(String(format: "up %+.2f g", relay.up)).font(.system(.title2, design: .monospaced))
                }
            }
            Section("Status") {
                Text(relay.status)
                Text(relay.watchStatus)
                Text("\(relay.batches) batches passed on")
            }
        }
        .onAppear {
            UIApplication.shared.isIdleTimerDisabled = true
            if phoneMotionOn { relay.setPhoneMotion(true) }  // on unless it was turned off last time
        }
    }
}
