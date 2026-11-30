"""Crowd tilt: people scan a QR code and tilt their phones, and Pupper leans (games.py: the
average, Copycat, or Sync to unlock).

    python3 crowd/server.py --tunnel                             a real web address, no warnings; nothing moves
    python3 crowd/server.py --url https://<your own tunnel>      the same, with a tunnel you run yourself
    python3 crowd/server.py --self-signed                        no tunnel: phones on the same Wi-Fi
    python3 crowd/server.py --url ... --robot                    and Pupper (crowd/tilt_agent.py; README first)
    ... --bark                                                   Pupper's own speaker woofs, too

Two pages, on two ports:
- PUBLIC_PORT, for the phones, behind the tunnel. Only whoever has the QR code's random word
  gets in, and all a phone can do is say two numbers. Nothing is stored.
- SCREEN_PORT, on this computer only: the QR code to project, the average, and the buttons
  that let the crowd move Pupper. http://localhost:8031 (VS Code forwards it).

Phones give their tilt to https pages only. --tunnel starts Cloudflare's free tunnel program
(cloudflared; README, "Crowd tilt", says how to get it), which puts the phones' page on the
internet at a new https address each run, with a real certificate, and the QR code follows it.
--self-signed needs no internet, but phones show a scary warning first.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import time
import wave
from pathlib import Path

import cv2
import numpy as np
from aiohttp import ClientError, ClientSession, ClientTimeout, web

from crowd import LEANS, PUPPER_PITCH_DEG as PITCH_DEG, PUPPER_ROLL_DEG as ROLL_DEG, Crowd, Follower  # (move_pupper.py uses some of these)
from games import GAMES, Average, Game

HERE = Path(__file__).resolve().parent
PUBLIC_PORT, SCREEN_PORT = 8030, 8031
SEND_HZ = 20
CERT_DIR = Path.home() / ".config" / "crowd-tilt"  # the self-signed certificate: not in the repo
PHONE_ID = re.compile(r"[A-Za-z0-9-]{8,40}")
NO_CACHE = {"Cache-Control": "no-store"}


SCAN_AGAIN = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Move Pupper</title>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;font:20px/1.4 system-ui,sans-serif;text-align:center;padding:24px;background:#fbf7ee;color:#1d1b16">
<div><h1 style="margin:0 0 8px">Move Pupper</h1>Scan the code on the big screen to join.</div>"""


class Show:
    """Everything the pages see: the crowd, what Pupper is asked to do, and whether it may."""

    def __init__(self, url: str, agent: asyncio.subprocess.Process | None = None, mirror: bool = False, bark=None, lean: str = "wild") -> None:
        self.word = secrets.token_urlsafe(6)  # in the QR code; new every run
        self.at(url)
        self.crowd, self.follower = Crowd(), Follower(LEANS[lean])
        self.agent, self.mirror, self.bark = agent, mirror, bark
        self.mode, self.game = "average", Average()
        self.live = False  # the crowd moves Pupper (or the preview says "live")
        self.robot = "preview only (no --robot)" if agent is None else "starting"
        self.n, self.roll, self.pitch, self.out = 0, 0.0, 0.0, (0.0, 0.0)

    def at(self, url: str) -> None:
        """The public address: what the QR code says ("" until the tunnel is open)."""
        self.link = f"{url.rstrip('/')}/j/{self.word}" if url else ""

    def play(self, mode: str) -> None:
        """Start a game from its beginning. The woof counts go on, so a page never woofs for an old one."""
        new: Game = GAMES[mode]()
        new.woofs, new.phone_woofs = self.game.woofs, self.game.phone_woofs
        self.mode, self.game = mode, new

    def tick(self, now: float) -> str:
        """Once every 1/SEND_HZ s: the line for the agent."""
        self.n, self.roll, self.pitch = self.crowd.average(now)
        woofs, goal = self.game.woofs, (0.0, 0.0)
        if self.live:
            self.game.step(now, self.crowd.tilts(now), self.crowd.names)
            goal = self.game.goal
            if self.bark and self.game.woofs > woofs:
                self.bark()
        sign = -1.0 if self.mirror else 1.0  # the audience faces Pupper's nose: its right is their left
        self.out = self.follower.step(now, sign * goal[0], sign * goal[1])
        return f"tilt {self.out[0]:.2f} {self.out[1]:.2f}"

    def tell(self, line: str) -> None:
        if self.agent and self.agent.returncode is None:
            try:
                self.agent.stdin.write((line + "\n").encode())
            except (ConnectionError, RuntimeError):
                self.robot = "the agent is gone"

    def state(self) -> dict:
        scores = sorted(getattr(self.game, "scores", {}).items(), key=lambda s: -s[1])[:5]
        return {"n": self.n, "roll": round(self.roll, 1), "pitch": round(self.pitch, 1), "live": self.live,
                "out": [round(x, 1) for x in self.out], "robot": self.robot, "link": self.link, "mode": self.mode, "modes": list(GAMES),
                "text": self.game.text if self.live else "", "progress": round(self.game.progress, 2) if self.live else 0,
                "woofs": self.game.woofs, "scores": [[self.crowd.names.get(p, "?"), s] for p, s in scores]}

    def for_phone(self, phone: str) -> dict:
        mine = self.game.phone(phone)
        if not self.live:
            mine.update(text="Get ready. Pupper isn't moving yet.", win=False, hide=False)
        return {"n": self.n, "roll": round(self.roll, 1), "pitch": round(self.pitch, 1), "live": self.live,
                "name": self.crowd.names.get(phone, ""), **mine}


# ------------------------------------------------------------ the phones' side
def public_app(show: Show) -> web.Application:
    app = web.Application(client_max_size=300)

    def inside(request: web.Request) -> None:
        if not secrets.compare_digest(request.match_info["word"].encode(), show.word.encode()):
            raise web.HTTPNotFound(text=SCAN_AGAIN, content_type="text/html")

    async def lost(_r: web.Request) -> web.Response:
        return web.Response(status=404, text=SCAN_AGAIN, content_type="text/html")

    async def page(request: web.Request) -> web.StreamResponse:
        inside(request)
        page = (HERE / "phone.html").read_text().replace('src="WORD/', f'src="/j/{show.word}/')
        return web.Response(text=page, content_type="text/html", headers=NO_CACHE)

    async def tilt(request: web.Request) -> web.Response:
        inside(request)
        try:
            d = json.loads(await request.read())
            phone, roll, pitch = d["id"], float(d["roll"]), float(d["pitch"])
        except (ValueError, KeyError, TypeError, RecursionError):
            raise web.HTTPBadRequest()
        if not (isinstance(phone, str) and PHONE_ID.fullmatch(phone)):
            raise web.HTTPBadRequest()
        ok = show.crowd.heard(time.monotonic(), phone, roll, pitch)
        return web.json_response({"ok": ok, **show.for_phone(phone)})

    async def woof(request: web.Request) -> web.StreamResponse:
        inside(request)
        return web.FileResponse(HERE / "woof.js", headers=NO_CACHE)

    app.router.add_get("/j/{word}", page)
    app.router.add_get("/j/{word}/woof.js", woof)
    app.router.add_post("/j/{word}/tilt", tilt)
    app.router.add_get("/{anything:.*}", lost)
    return app


def qr_png(link: str) -> bytes:
    code = cv2.QRCodeEncoder.create().encode(link)
    code = cv2.copyMakeBorder(code, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    return cv2.imencode(".png", cv2.resize(code, None, fx=12, fy=12, interpolation=cv2.INTER_NEAREST))[1].tobytes()


# ------------------------------------------------------------ the operator's side (this computer only)
def screen_app(show: Show) -> web.Application:
    app = web.Application()

    async def page(_r: web.Request) -> web.StreamResponse:
        return web.FileResponse(HERE / "screen.html", headers=NO_CACHE)

    async def qr(_r: web.Request) -> web.Response:
        if not show.link:
            raise web.HTTPNotFound()
        return web.Response(body=qr_png(show.link), content_type="image/png", headers=NO_CACHE)

    async def state(_r: web.Request) -> web.Response:
        return web.json_response(show.state(), headers=NO_CACHE)

    async def press(request: web.Request) -> web.Response:
        if request.headers.get("X-Crowd") != "1":  # another web page can't send this header
            raise web.HTTPForbidden()
        what = request.match_info["what"]
        show.live = what == "go"
        show.play(show.mode)  # Go starts the game from its beginning
        show.tell({"go": "start", "level": "stop", "relax": "relax"}[what])
        return web.json_response(show.state())

    async def mode(request: web.Request) -> web.Response:
        if request.headers.get("X-Crowd") != "1":
            raise web.HTTPForbidden()
        show.play(request.match_info["mode"])
        return web.json_response(show.state())

    async def woof(_r: web.Request) -> web.StreamResponse:
        return web.FileResponse(HERE / "woof.js", headers=NO_CACHE)

    app.router.add_get("/", page)
    app.router.add_get("/woof.js", woof)
    app.router.add_post("/mode/{mode:" + "|".join(GAMES) + "}", mode)
    app.router.add_get("/qr.png", qr)
    app.router.add_get("/state", state)
    app.router.add_post("/{what:go|level|relax}", press)
    return app


def self_signed(host: str) -> ssl.SSLContext:
    CERT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    cert, key = CERT_DIR / f"{host}.pem", CERT_DIR / f"{host}.key"
    if not cert.exists():
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-subj", "/CN=pupper",
                        "-addext", f"subjectAltName=IP:{host}", "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        key.chmod(0o600)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    return ctx


def make_woof(path: Path, rate: int = 24000) -> None:
    """A woof for Pupper's speaker: two barks, each a buzz whose pitch jumps up and falls."""
    sound = np.zeros(int(rate * 0.6))
    for start, pitch in ((0.0, 190.0), (0.3, 170.0)):
        t = np.arange(int(rate * 0.25)) / rate
        f = np.where(t < 0.04, pitch * (1.1 + 15 * t), pitch * 1.7 * (0.6 / 1.7) ** ((t - 0.04) / 0.21))
        angle = 2 * np.pi * np.cumsum(f) / rate
        buzz = sum(np.sin(k * angle) * np.exp(-((k * f - 700) / 600) ** 2) for k in range(1, 12))  # a throat near 700 Hz
        breath = np.random.default_rng(0).standard_normal(len(t)) * np.exp(-t * 40) * 0.6
        i = int(start * rate)
        sound[i:i + len(t)] += (buzz + breath) * np.minimum(1, t / 0.015) * np.exp(-t * 11)
    data = (0.85 * 32767 * sound / np.abs(sound).max()).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())


def barker():
    """A function that plays the woof on this computer's speaker, without waiting for it."""
    path = Path("/tmp/crowd-woof.wav")
    make_woof(path)

    def bark() -> None:
        try:
            subprocess.Popen(["pw-play", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            print(f"no bark: {e}", flush=True)
    return bark


TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def find_cloudflared() -> str | None:
    return shutil.which("cloudflared") or next((str(p) for p in (Path.home() / ".local/bin/cloudflared", HERE / "cloudflared") if p.exists()), None)


async def address_is_live(host: str) -> None:
    """Wait until the new address is in the world's DNS (about 5 s). A phone that asks too early is told
    "no such site", and remembers it. So does a resolver: that's why this waits first, asks over https (nothing
    nearby remembers), and takes any one answer, Google's first."""
    end = time.monotonic() + 45
    await asyncio.sleep(3)
    async with ClientSession(timeout=ClientTimeout(total=5)) as web_:
        while time.monotonic() < end:
            for url in ("https://dns.google/resolve", "https://1.1.1.1/dns-query"):
                try:
                    async with web_.get(url, params={"name": host, "type": "A"}, headers={"accept": "application/dns-json"}) as r:
                        if any(a.get("type") == 1 for a in json.loads(await r.text()).get("Answer", [])):
                            await asyncio.sleep(1)
                            return
                except (ClientError, asyncio.TimeoutError, ValueError):
                    pass
            await asyncio.sleep(1.5)


async def tunnel(show: Show, program: str, port: int, live=address_is_live) -> None:
    """Keep a Cloudflare tunnel open to the phones' page. Its address is new each time; the QR code follows."""

    async def announce(url: str) -> None:
        await live(url.removeprefix("https://"))
        show.at(url)
        print(f"Phones: {show.link}", flush=True)
    while True:
        proc = await asyncio.create_subprocess_exec(program, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}",
                                                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        announcing = None
        try:
            async for raw in proc.stdout:
                line = raw.decode(errors="replace")
                if announcing is None and (m := TUNNEL_URL.search(line)) and "api.trycloudflare" not in m[0]:
                    announcing = asyncio.create_task(announce(m[0]))
                elif " ERR " in line:
                    print(f"tunnel: {line.strip()[:200]}", flush=True)
        finally:  # it ended, or we did
            if announcing:
                announcing.cancel()
            show.at("")
            if proc.returncode is None:
                proc.terminate()
            await asyncio.shield(proc.wait())
        print("the tunnel closed; opening another", flush=True)
        await asyncio.sleep(5)


def my_address() -> str:
    """This computer's address on the Wi-Fi (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]


async def start_agent() -> asyncio.subprocess.Process:
    cmd = ("source /opt/ros/jazzy/setup.bash; source ~/pupperv3-monorepo/ros2_ws/install/local_setup.bash;"
           f" export ROS_LOCALHOST_ONLY=1; exec python3 -u {HERE / 'tilt_agent.py'}")
    return await asyncio.create_subprocess_exec("bash", "-c", cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)


async def main(args: argparse.Namespace) -> None:
    tls, url, program = None, args.url, None
    if args.tunnel:
        program = find_cloudflared()
        if not program:
            print("--tunnel needs Cloudflare's program, cloudflared. See the README, \"Crowd tilt\".", flush=True)
            return
        url = ""
    if args.self_signed:
        host = my_address()
        tls, url = self_signed(host), f"https://{host}:{args.port}"
    show = Show(url, await start_agent() if args.robot else None, args.mirror, barker() if args.bark else None, args.lean)

    async def listen() -> None:
        async for raw in show.agent.stdout:
            show.robot = raw.decode(errors="replace").strip()[:160]
            print(f"robot: {show.robot}", flush=True)
            if show.robot.startswith("no "):  # it stopped by itself: the crowd has nothing to move
                show.live = False
        show.robot, show.live = "the agent is gone", False

    async def loop() -> None:
        while True:
            show.tell(show.tick(time.monotonic()))
            await asyncio.sleep(1 / SEND_HZ)

    runners = []
    for app, host, port, ctx in ((public_app(show), "0.0.0.0" if tls else "127.0.0.1", args.port, tls),
                                 (screen_app(show), "127.0.0.1", args.screen_port, None)):
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, host, port, ssl_context=ctx).start()
        runners.append(runner)
    tasks = [asyncio.create_task(loop())] + ([asyncio.create_task(listen())] if show.agent else [])
    if program:
        tasks.append(asyncio.create_task(tunnel(show, program, args.port)))
    print(f"Screen (this computer): http://localhost:{args.screen_port}\nPhones: {show.link or 'opening the tunnel...'}\nCtrl-C to quit.", flush=True)
    ended = asyncio.Event()
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):  # Ctrl-C, robot/stop.sh, or the terminal closing: never leave a tunnel open
        asyncio.get_running_loop().add_signal_handler(s, ended.set)
    try:
        await ended.wait()
    finally:  # Pupper goes level, then the agent ends
        show.tell("stop")
        for t in tasks:
            t.cancel()
        if show.agent and show.agent.returncode is None:
            show.agent.stdin.close()
            try:
                await asyncio.wait_for(show.agent.wait(), 8)
            except asyncio.TimeoutError:
                show.agent.terminate()
        await asyncio.gather(*tasks, return_exceptions=True)  # the tunnel closes
        for r in runners:
            await r.cleanup()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="People's phones tilt Pupper.")
    ap.add_argument("--url", default=f"http://localhost:{PUBLIC_PORT}", help="the public https address of the phones' page (your tunnel's)")
    ap.add_argument("--tunnel", action="store_true", help="open a Cloudflare tunnel: a real https address, on the internet, new each run")
    ap.add_argument("--self-signed", action="store_true", help="serve https here, with a certificate phones warn about")
    ap.add_argument("--robot", action="store_true", help="let the crowd tilt Pupper (after pressing Go on the screen)")
    ap.add_argument("--bark", action="store_true", help="woof on this computer's speaker, too (Pupper's, when run on the Pi)")
    ap.add_argument("--lean", choices=LEANS, default="wild", help="how far: big (20 degrees forward or back, 16 sideways) or wild (31, 24)")
    ap.add_argument("--mirror", action="store_true", help="the audience faces Pupper's nose")
    ap.add_argument("--port", type=int, default=PUBLIC_PORT)
    ap.add_argument("--screen-port", type=int, default=SCREEN_PORT)
    try:
        asyncio.run(main(ap.parse_args()))
    except KeyboardInterrupt:
        pass
