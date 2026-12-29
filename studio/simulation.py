"""The virtual follower with weight, friction and things it can take. The physics runs in the loop of the arm, the pictures are drawn in a thread of their own."""
import logging
import math
import threading
import time
from collections import deque

import mujoco
import numpy as np

from . import scene as things
from .arm_feed import Feed
from .kinematics import JAW_CLOSED
from .table import aim, taken

STEP = 0.002                                        # s of the physics
LONGEST = 0.1                                       # s that are caught up after a pause, more would only cost time
# How the real motors followed their commands in the 30 episodes, s: silent for a while, then with a lag.
DELAY = (0.050, 0.100, 0.083, 0.083, 0.067, 0.050)
LAG = (0.100, 0.033, 0.067, 0.067, 0.067, 0.100)
RATE, VIEW_RATE = 30, 15                            # pictures per second
VIEW = {"turn": 140.0, "lift": -28.0, "away": 900.0}
LOOK_AT = (0.17, 0.08, 0.08)                        # m: the middle of the free view
VIEW_LASTS = 3.0                                    # s: it is drawn only while the window asks for it


class Simulation:
    def __init__(self, geometry, place, scene, angles):
        self.lock, self.changes = threading.Lock(), 0                # changes: how often the model was built anew
        self._now, self._rest, self._sent, self._goal, self._power = None, 0.0, deque(maxlen=60), None, False
        self._take(things.build(geometry, scene), geometry, place, scene, angles)

    def _take(self, model, geometry, place, scene, angles):
        self.model, self.data, self.geometry, self.place, self.scene = model, mujoco.MjData(model), geometry, place, scene
        model.opt.disableactuator = 0 if self._power else 1
        things.pose(model, self.data, geometry, angles)
        things.arrange(model, self.data, scene, place["table"])
        mujoco.mj_forward(model, self.data)

    def replace(self, model, geometry, place, scene):
        """Other things need another model. The arm stays where it is."""
        with self.lock:
            self._take(model, geometry, place, scene, self.angles())
            self.changes += 1
            if self._power and self._goal:
                self.data.ctrl[:] = [math.radians(a) for a in geometry.model(self._goal)]

    def arrange(self, geometry, place, scene, put=None):
        """put: see scene.arrange()."""
        with self.lock:
            angles = self.angles()
            self.geometry, self.place, self.scene = geometry, place, scene
            for name, ends in zip(things.JOINTS, things.ends(geometry)):          # the limits or the zero may be new
                self.model.joint(name).range = self.model.actuator(name).ctrlrange = ends
            things.pose(self.model, self.data, geometry, angles)
            things.arrange(self.model, self.data, scene, place["table"], put)
            mujoco.mj_forward(self.model, self.data)

    def put_back(self):
        self.arrange(self.geometry, self.place, self.scene)

    def angles(self):
        model = np.degrees(self.data.qpos[:6])
        return [float(m - z) for m, z in zip(model, self.geometry.zero)] + [float((model[5] - JAW_CLOSED) / self.geometry.jaw * 100)]

    def run(self, now, goal, power):
        """Goes on to the present moment. goal: what has stood in the motors since the last call."""
        since, self._now = now if self._now is None else self._now, now
        seconds = min(max(0.0, now - since), LONGEST)
        if power != self._power:
            self._power, self._goal = power, self.angles()
            self._sent.clear()
            self.model.opt.disableactuator = 0 if power else 1
        self._sent.append((since, list(goal)))
        if power:
            for i in range(6):
                delayed = next((g[i] for at, g in reversed(self._sent) if now - at >= DELAY[i]), self._goal[i])
                self._goal[i] += (delayed - self._goal[i]) * (1 - math.exp(-seconds / LAG[i]))
            self.data.ctrl[:] = [math.radians(a) for a in self.geometry.model(self._goal)]
        self._rest += seconds
        steps = int(self._rest / STEP)
        self._rest -= steps * STEP
        with self.lock:
            if steps:
                mujoco.mj_step(self.model, self.data, steps)
            return self.angles()

    def things(self):
        """{id: place in mm} of everything that can be moved, and whether the thing to take is where it belongs. None when nothing says where that is."""
        places = {one["id"]: [round(float(v) * 1000) for v in self.data.body(f"thing {one['id']}").xpos] for one in self.scene["things"] if not one["fixed"]}
        thing, to = taken(self.scene), aim(self.scene)
        if not thing or not to:
            return {"places": places, "there": None}
        (x, y, z), turn, floor = places[thing["id"]], math.radians(-to["turn"]), self.place["table"]
        if to["id"] in places:                # it has to stand on another loose thing, wherever that is now
            to, floor = to | dict(zip("xy", places[to["id"]])), floor + to["size"][2]
        ahead = (x - to["x"]) * math.cos(turn) - (y - to["y"]) * math.sin(turn)
        side = (x - to["x"]) * math.sin(turn) + (y - to["y"]) * math.cos(turn)
        top = to["size"][2] if to["shape"] == "tray" else max(thing["size"]) / 2 + 5         # on a mark it has to stand on the table
        return {"places": places, "there": bool(abs(ahead) < to["size"][0] / 2 and abs(side) < to["size"][1] / 2 and floor < z < floor + top)}


class Painter(threading.Thread):
    """Draws what both cameras see, and a free view for the window. Only this thread may touch the graphics card."""

    def __init__(self, simulation, clock=time.perf_counter):
        super().__init__(daemon=True, name="painter")
        self._simulation, self._clock, self._closing = simulation, clock, threading.Event()
        self.feeds = {name: Feed() for name in ("front", "gripper", "view")}
        self.new = threading.Condition()
        self.view, self.view_until, self.failed = dict(VIEW), 0.0, None

    def look(self, turn, lift, away, now):
        self.view = {"turn": float(turn) % 360, "lift": max(-89.0, min(-5.0, float(lift))), "away": max(300.0, min(1500.0, float(away)))}
        self.view_until = now + VIEW_LASTS

    def run(self):
        renderer = None
        try:
            planned, viewed_at, changes = time.perf_counter(), 0.0, None
            while not self._closing.is_set():
                if changes != self._simulation.changes:
                    if renderer:
                        renderer.close()
                    with self._simulation.lock:
                        model, changes = self._simulation.model, self._simulation.changes
                    data, renderer = mujoco.MjData(model), mujoco.Renderer(model, things.SIZE[1], things.SIZE[0])
                with self._simulation.lock:
                    if changes != self._simulation.changes:
                        continue
                    data.qpos[:] = self._simulation.data.qpos
                    mujoco.mj_kinematics(model, data)
                    mujoco.mj_camlight(model, data)
                now, wanted = time.perf_counter(), ["front", "gripper"]
                if self._clock() < self.view_until and now - viewed_at > 0.9 / VIEW_RATE:
                    wanted.append("view")
                    viewed_at = now
                for name in wanted:
                    picture = self._draw(renderer, data, name)
                    with self.new:
                        self.feeds[name].put(picture, self._clock())
                        self.new.notify_all()
                planned = max(planned + 1 / RATE, time.perf_counter() - 0.1)
                self._closing.wait(max(0.0, planned - time.perf_counter()))
        except Exception as error:
            logging.exception("the simulation cannot draw")
            self.failed = f"{type(error).__name__}: {error}"
            with self.new:
                self.new.notify_all()
        finally:
            if renderer:
                renderer.close()

    def _draw(self, renderer, data, name):
        option = mujoco.MjvOption()
        option.geomgroup[:] = 0
        option.geomgroup[[0, 2]] = 1
        option.geomgroup[things.OWN_BODY] = name != "gripper"
        camera = name
        if name == "view":
            camera, view = mujoco.MjvCamera(), self.view
            camera.lookat[:], camera.distance, camera.azimuth, camera.elevation = LOOK_AT, view["away"] / 1000, view["turn"], view["lift"]
        renderer.update_scene(data, camera, option)
        picture = renderer.render()
        picture[0, 0, 0] = picture[0, 0, 0] & 254 | self.feeds[name].number & 1      # a living camera never gives two equal pictures
        return picture

    def close(self):
        self._closing.set()
