"""Move Pupper on the drive page: the crowd's phones tilt Pupper (crowd/), next to driving.

drive_both.py makes one of these. Two programs can move the legs, one at a time: drive_agent.py
(walking, jumps, tricks) and crowd/tilt_agent.py (the tilt). Both take the same lock, so:

    closed -> open (the QR code is up) -> standing -> taking -> live -> giving -> open

standing: Start was pressed while Pupper was lying: it stands up first, then the crowd takes over.
taking: drive_agent.py ends (Pupper stands still), tilt_agent.py starts and takes the legs.
giving: Pupper goes level, the walking policy stands again, and drive_agent.py starts again.
One robot only (drive_both.py --solo). STOP and the page closing go level; Lie down goes limp.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

from aiohttp import web

CROWD = Path(__file__).resolve().parent.parent / "crowd"
sys.path.insert(0, str(CROWD))
import server as crowd_server  # noqa: E402  (crowd/server.py)

STAND_S, READY_S, LIVE_S, GIVE_S = 15.0, 30.0, 8.0, 8.0  # the longest each change of hands may take
NO_PAGE_S = 2.0  # no page open for this long while the crowd has Pupper: level


class MovePupper:
    def __init__(self, agent, lean: str = "small", mirror: bool = False, port: int = crowd_server.PUBLIC_PORT) -> None:
        self.agent, self.lean, self.mirror, self.port = agent, lean, mirror, port  # agent: drive_both's, for the legs
        self.phase, self.why, self.show = "closed", "", None
        self.tasks: list[asyncio.Task] = []
        self.runner = None
        self.change: asyncio.Task | None = None  # taking or giving
        self.heard = asyncio.Queue()  # what tilt_agent.py says
        self.page_at = 0.0

    def busy(self) -> bool:
        """The crowd has the legs, or they are changing hands: nothing else may move Pupper."""
        return self.phase in ("standing", "taking", "live", "giving")

    def as_dict(self) -> dict:
        out = {"phase": self.phase, "why": self.why, "lean": self.lean, "leans": list(crowd_server.LEANS)}
        return {**out, **self.show.state()} if self.show else out

    # ------------------------------------------------------------ the QR code and the phones
    async def open(self) -> None:
        if self.show:
            return
        program = crowd_server.find_cloudflared()
        if not program:
            self.why = "cloudflared isn't installed (README, Crowd tilt)"
            return
        self.show, self.why = crowd_server.Show("", mirror=self.mirror, lean=self.lean), ""
        self.runner = web.AppRunner(crowd_server.public_app(self.show), access_log=None)
        await self.runner.setup()
        try:
            await web.TCPSite(self.runner, "127.0.0.1", self.port).start()
        except OSError:  # crowd/server.py is running too
            self.why = f"port {self.port} is taken: quit crowd/server.py (pup phones, pup game) first"
            await self.runner.cleanup()
            self.show = self.runner = None
            return
        self.phase = "open"
        self.tasks = [asyncio.create_task(crowd_server.tunnel(self.show, program, self.port)), asyncio.create_task(self.loop())]

    async def close(self) -> None:
        """Give the legs back if the crowd has them, then take the QR code down."""
        while self.busy():
            self.level()  # if it is live; taking or giving finishes first
            await asyncio.sleep(0.1)
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.runner:
            await self.runner.cleanup()
        self.phase, self.show, self.runner, self.tasks = "closed", None, None, []

    async def loop(self) -> None:
        while True:
            now = time.monotonic()
            self.show.tell(self.show.tick(now))
            if self.phase == "live" and now - self.page_at > NO_PAGE_S:
                self.why = "the page closed"
                self.level()
            await asyncio.sleep(1 / crowd_server.SEND_HZ)

    def set_lean(self, lean: str) -> None:
        """How far it tilts. Not while the crowd has it: it would jump to a new limit by surprise."""
        if lean in crowd_server.LEANS and not self.busy():
            self.lean = lean
            if self.show:
                self.show.follower.share = crowd_server.LEANS[lean]

    # ------------------------------------------------------------ the legs
    def go(self) -> None:
        """Let the crowd tilt Pupper. Only from standing still."""
        if self.phase != "open":
            return
        if not self.agent.state.startswith("standing, ready to walk"):
            self.why = "Stand Pupper up first (S), and wait until it says ready to walk."
            return
        self.why, self.phase = "", "taking"
        self.change = asyncio.create_task(self.take())

    def start(self) -> None:
        """One button: stand up if it is lying, then let the crowd tilt Pupper."""
        if self.phase != "open":
            return
        if self.agent.state.startswith("standing, ready to walk"):
            self.go()
            return
        self.why, self.phase = "", "standing"
        self.change = asyncio.create_task(self.stand())

    async def stand(self) -> None:
        self.agent.send("stand")
        before, end = self.agent.last, time.monotonic() + STAND_S
        while time.monotonic() < end and self.phase == "standing":
            await asyncio.sleep(0.1)
            if self.agent.state.startswith("standing, ready to walk"):
                self.phase = "open"
                self.go()
                return
            if self.agent.last != before and self.agent.last.startswith("no "):
                self.why = self.agent.last
                break
        if self.phase == "standing":
            self.why = self.why or f"it did not stand up ({self.agent.state})"
            self.phase = "open"

    def cancel(self, line: str) -> None:
        """Stop (or Lie down) while it is standing up: no Start any more."""
        self.phase = "open"
        self.agent.send(line)

    def level(self) -> None:
        if self.phase == "standing":
            self.cancel("stop")
        elif self.phase == "live":
            self.phase = "giving"
            self.show.live = False
            self.show.tell("stop")
            self.change = asyncio.create_task(self.give())

    def limp(self) -> None:
        if self.phase == "standing":
            self.cancel("lie")
        elif self.phase == "live":
            self.show.live = False
            self.show.tell("relax")  # tilt_agent.py says when it is limp, and watch() gives the legs back

    async def says(self, *starts: str, seconds: float) -> str:
        """Wait for tilt_agent.py to say one of these (or "gone"); "" if it doesn't."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            try:
                line = await asyncio.wait_for(self.heard.get(), left)
            except asyncio.TimeoutError:
                break
            if line == "gone" or line.startswith(starts):
                return line
        return ""

    async def listen(self, proc) -> None:
        async for raw in proc.stdout:
            line = raw.decode(errors="replace").strip()
            self.show.robot = line[:160]
            self.heard.put_nowait(line)
        self.heard.put_nowait("gone")

    async def take(self) -> None:
        self.heard = asyncio.Queue()
        await self.agent.close()  # drive_agent.py stands still and lets go of the lock
        proc = self.show.agent = await crowd_server.start_agent()
        self.tasks.append(asyncio.create_task(self.listen(proc)))
        said = await self.says("ok ready", "no ", seconds=READY_S)
        if said.startswith("ok"):
            self.show.tell("start")
            said = await self.says("ok the crowd has it", "no ", seconds=LIVE_S)
        if said.startswith("ok the crowd"):
            self.show.play("average")
            self.show.live, self.phase, self.page_at = True, "live", time.monotonic()
            self.tasks.append(asyncio.create_task(self.watch()))
            return
        self.why = said or "the tilt program did not answer"
        await self.hand_back()

    async def watch(self) -> None:
        """While live: if tilt_agent.py stops by itself (limp, or gone), take the legs back."""
        while self.phase == "live":
            said = await self.says("no ", seconds=1.0)
            if said and self.phase == "live":
                self.why, self.phase = said, "giving"
                self.show.live = False
                await self.hand_back()

    async def give(self) -> None:
        said = await self.says("ok level", "no ", seconds=GIVE_S)
        if not said.startswith("ok"):
            self.why = said or "it did not say it was level"
        await self.hand_back()

    async def hand_back(self) -> None:
        """End tilt_agent.py (it levels and lets go first), then start drive_agent.py again."""
        proc = self.show.agent
        if proc and proc.returncode is None:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), GIVE_S)
            except asyncio.TimeoutError:
                proc.terminate()
                await proc.wait()
        self.show.agent = None
        await self.agent.start()
        self.phase = "open"
