# Apple Watch for jump rope mode

The watch on the turning wrist sends the wrist's motion to the drive page instead of
the webcam ("Track: watch", the T key in the jump rope panel):

    watch app --Bluetooth--> iPhone app --Wi-Fi--> drive_both.py (port 8021) --> the drive page

- **What it sends:** the wrist's upward acceleration with gravity taken out, 50 times
  a second, in batches of 4.
- **Why that works:** going round a circle, the hand's acceleration points at the
  circle's centre. So at the bottom of each turn it points straight up, at its
  strongest, and the page takes those peaks as the bottoms of the turns. The same goes
  for the bottom of each pass of a swing under Pupper. No calibration, and no camera.
- **Port 8021** takes only this motion, and only with the token: it can't drive
  anything. The robot controls stay on localhost.
- **The token** is made the first time `drive_both.py` runs, kept in
  `~/.config/cs123/watch_token`, and printed when it starts.

## Build it (once, on a Mac with Xcode)

1. **Make the project.** In Xcode: File > New > Project > watchOS > App.
   - Product name `RopeWatch`.
   - Choose **Watch App with New Companion iOS App**, interface SwiftUI.
   - That makes two folders: `RopeWatch` (the iPhone app) and `RopeWatch Watch App`.
2. **Put in our code.** Do this in each of the two folders:
   - Replace the contents of its `ContentView.swift` with ours, from the folder of the
     same name here.
   - Drag in its other file: `RopeWatch/PhoneRelay.swift` and
     `RopeWatch Watch App/WristMotion.swift`.
   - When Xcode asks, tick only that folder's target. Leave the `...App.swift` files as
     Xcode made them.
3. **Set up the watch target** ("RopeWatch Watch App", Signing & Capabilities):
   - your Apple ID as the team;
   - **+ Capability > Background Modes**, with Session type **Physical therapy**. That
     keeps it running with your wrist down and the screen off.
4. **Set up the iPhone target** ("RopeWatch"):
   - The same team.
   - In Info, add **Privacy - Local Network Usage Description**, with "Sends the
     watch's motion to the robot".
   - Also add **App Transport Security Settings**, and inside it **Allow Arbitrary
     Loads** = YES. The Pi is a plain `ws://` address.
5. **Install.** Turn on **Developer Mode** on the iPhone and on the watch (Settings >
   Privacy & Security). Plug in the iPhone, pick the RopeWatch scheme, then run it on
   the iPhone and on the watch. Installing on the watch can take a few minutes.
   - With a free Apple ID, the apps stop opening after 7 days: run them from Xcode
     again.

## Use it

1. **On the Pi**, run `python3 robot/drive_both.py`. It prints the Pi's address and the
   token: `Apple Watch: in the iPhone app, Pi address 10.5.6.103, token ...`.
2. **On the iPhone** (on the same Wi-Fi as the Pi), open RopeWatch, enter the address
   and the token, and press **Connect**.
   - Allow local network access when asked.
   - It should say "Connected to the Pi". Keep the app open; the phone stays awake.
3. **On the watch**, open RopeWatch and press **Start**.
   - **Check the sign once:** with the watch on your wrist, lift your arm sharply. The
     number on the watch should jump positive ("up +0.5 g" or so).
   - The iPhone should now say "Watch: sending".
4. **On the drive page**, press **T** until the button says "Track: watch".
   - The canvas shows the upward acceleration: a wave with one dip per turn, at the
     bottom of the turn (the canvas is drawn upside down from the acceleration, like
     the wrist's height).
   - The status line shows "watch delay N ms".
5. Press **J** as usual. Beat timing works best: the beeps set the hops, and the watch
   only checks the rope is turning, and follows you if you're a little off the beat.

## No watch? Use the iPhone itself

The iPhone app can send the **phone's own motion** instead, worked out the same way,
straight to the Pi. The watch app isn't needed for this.

1. **Mount the phone** where it goes round with the rope: taped to the rope handle (the
   best place: the handle is what goes round the circle), or in an armband on the
   turning forearm.
2. **In the iPhone app,** Connect as above, then turn on **Send this phone's motion**.
   - Check the sign once: lift the phone sharply. "up" should jump positive.
   - Keep the app open with the screen on (it keeps the phone awake): iOS stops the
     motion when the app goes to the background or the screen locks.
3. **On the drive page,** use "Track: watch" as above. The page doesn't know or mind
   that it's the phone.

## If it doesn't work

- **"No motion from the watch" on the page:**
  - Is the watch app on Start, and the iPhone app open and connected?
  - Is the page set to "Track: watch"?
- **"Couldn't connect" on the iPhone:**
  - Check the address and the token, and that `drive_both.py` is running.
  - Settings > Privacy & Security > Local Network must allow RopeWatch.
- **The watch delay is negative, or over 0.5 s:** the watch's clock and the laptop's
  disagree, or WatchConnectivity is queueing.
  - The beat still works, but its "follow the turner" part can be off by that much.
- **The wave peaks at the top of the turn instead of the bottom:** the sign is the
  wrong way round. Tell us, and we'll flip it in `rope_cam.js` (`WATCH_SCALE`).
