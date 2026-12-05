# Website media

Drop photos and videos here with these names and the website (`docs/index.html`) picks them up.
A missing file shows a grey placeholder naming the file it wants.

| File | What |
| --- | --- |
| `hero.mp4` (+ `hero.jpg` poster) | the main demo video, all three modes (1-2 min) |
| `hands.mp4` | steering the Puppers with hand gestures |
| `jumprope.mp4`, `jumprope-slowmo.mp4`, `jumprope-camera.jpg` | jump rope, a slow-motion hop, the page tracking the rope |
| `crowd.mp4`, `crowd-qr.jpg`, `crowd-phone.jpg` | crowd control, the projector screen, the phone page |
| `gallery-1.jpg` ... `gallery-6.jpg` | behind-the-scenes photos |
| `team-keshav.jpg`, `team-ed.jpg` | square headshots |

Keep videos small (GitHub refuses files over 100 MB; aim for under 25 MB):

    ffmpeg -i in.mov -vf scale=1280:-2 -c:v libx264 -crf 28 -preset slow -an out.mp4

For a long video, upload it to YouTube instead and use `data-youtube="VIDEO_ID"` on its slot.
