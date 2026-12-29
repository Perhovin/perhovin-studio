"""The process of the arm. It alone owns the ports, the cameras, the STOP key and the safety module.

The rest of the program talks to it through two pipes. When it falls silent, the arm stops.
"""
import ctypes
import faulthandler
import logging
import logging.handlers
import math
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import psutil

from . import checks, table
from .arm import ARMS, HEALTH, Arm
from .arm_feed import Feed
from .devices import Outside, RealDevices
from .driving import Brain, Drive
from .calibrating import path
from .episodes import CAMERAS, Episodes, Pictures, open_recording
from .guides import RATE, Follow, Halt, Player, Steps, StopWatch, far
from .kinematics import Geometry, outside
from .safety import JOINTS, USUAL, VOLTS, Facts, Reason, Refused, Safety
from .stop_key import StopKey
from .virtual import FAULTS, SERIALS, PATHS, VirtualDevices

PICTURES = 12         # per second to the window
SPEEDS = (5, 90)      # °/s that a person may choose for sliders
SAME_PLACE = 1.0      # °: a planned way is good only for an arm that still stands where the way begins
LATER = object()      # the answer to this command comes from another thread
SETTLE = 0.3          # s after which the drawn pictures show the things at their places again
SURE = 0.7            # s: a problem is shown when it lasts this long. The arm stops much earlier, see safety.py


def limits_of(calibration):
    """Degrees from the middle of the calibrated range, the same way as LeRobot counts them."""
    half = [(calibration[name]["range_max"] - calibration[name]["range_min"]) / 2 * 360 / 4095 for name in JOINTS[:5]]
    return [(-h, h) for h in half] + [(0.0, 100.0)]


def stay_awake(on):
    """Windows counts only the mouse and the keyboard, so ten minutes with the leader look to it like an empty room, and it falls asleep."""
    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000003 if on else 0x80000000))


class Outbox(threading.Thread):
    """Sends reports from a thread of its own, so a frozen window can never hold up the arm."""

    def __init__(self, pipe):
        super().__init__(daemon=True, name="outbox")
        self._pipe, self._messages, self._state, self._feeds = pipe, deque(maxlen=1000), None, {}
        self._sent, self._wake, self._pictures_at = {}, threading.Event(), 0.0
        self.closed = False
        self.start()

    def send(self, kind, content):
        self._messages.append((kind, content))
        self._wake.set()

    def live(self, state, feeds):
        self._feeds, self._state = feeds, state
        self._wake.set()

    def run(self):
        try:
            while True:
                self._wake.wait()
                self._wake.clear()
                while self._messages:
                    self._pipe.send(self._messages.popleft())
                state, self._state = self._state, None
                if state:
                    self._pipe.send(("live", state))
                if time.perf_counter() - self._pictures_at >= 1 / PICTURES:
                    self._pictures_at = time.perf_counter()
                    self._send_pictures()
        except OSError:
            self.closed = True

    def _send_pictures(self):
        for role, feed in self._feeds.items():
            if feed.picture is None or self._sent.get(role) == (id(feed), feed.number):
                continue
            self._sent[role] = (id(feed), feed.number)
            ok, data = cv2.imencode(".jpg", cv2.cvtColor(feed.picture, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 82])
            if ok:
                self._pipe.send(("picture", role, data.tobytes()))


class Recorded(threading.Thread):
    """The recorded view from above at the same moment while the simulation repeats an episode."""

    def __init__(self, world, guide):
        super().__init__(daemon=True, name="recorded")
        self.feed, self._world, self._guide, self.over = Feed(), world, guide, False
        self.start()

    def run(self):
        file, start = self._guide.recording.video(self._guide.episode, "front")
        pictures = Pictures(file)
        try:
            while not self.over:
                self.feed.put(pictures.at(start + self._world.shown[1]).copy(), time.perf_counter())
                time.sleep(1 / PICTURES)
        except Exception:
            logging.exception("recorded pictures")
        finally:
            pictures.close()


class Loop:
    def __init__(self, options, outbox, clock=time.perf_counter, devices=None, key=None):
        self.options, self.outbox, self.clock = options, outbox, clock
        self.calibration, self.training = options["calibration"], options["training"]
        self.reference = cv2.imread(options["reference"]) if options.get("reference") else None
        if self.reference is not None:
            self.reference = cv2.cvtColor(self.reference, cv2.COLOR_BGR2RGB)
        self.top_speed = self.training["speed_max"]
        self.safety = Safety(limits_of(self.calibration["follower"]), self.top_speed)
        if options.get("limits"):
            try:
                self.safety.narrow(options["limits"])
            except (ValueError, TypeError):
                logging.exception("limits from the settings")
                outbox.send("event", {"code": "limits_ignored", "params": {}, "virtual": False})
        zero = options.get("zero") or table.ZERO
        self.place, self.scene = table.clean_place(options.get("place") or table.PLACE), table.clean_scene(options.get("scene") or table.SCENE)
        self.geometry = Geometry(self.safety.allowed, zero, path(self.calibration["follower"]["gripper"]))
        self.safety.zone = lambda angles: outside(self.place, self.geometry, angles)
        self.planner, self.planned, self._plans = None, None, 0
        self._done, self.desk = deque(), ThreadPoolExecutor(1, "desk")       # longer calculations, one after another; their results come back into the loop
        if options.get("prepare"):
            self.desk.submit(self._prepare)          # MuJoCo needs half a second, so it is loaded before the arm can move
        self.speed = options.get("speed", 30)
        self.key = key or StopKey(options.get("stop_key", "Esc"))
        self.window, self.beat_at = "ok", clock()
        self.recorded = None
        self.recorder, self._closing = None, None            # the episode that is recorded now, and the thread that closes the last one
        self.guide, self.late, self._starts, self._cycle, self._shown = None, 0, deque(maxlen=RATE + 1), 0, None
        self._watch, self._places, self._mistakes, self._blind, self._awake = None, deque(maxlen=4), (0, 0), set(), False
        self._dip_at = -60.0
        self._to_apply = set(ARMS) if options.get("apply") else set()       # arms whose motors still need the calibration that was chosen
        self._problems, self._noticed, self._gone, self._crash = {}, {}, {}, None
        self.busy = BusyProgram()
        self.arm = None
        self.use(options["arm"], devices)

    # Devices

    def use(self, kind, devices=None):
        if self.arm:
            self.arm.close()
            if getattr(self.arm.devices, "painter", None):
                self.arm.devices.painter.close()
        self.planned = None
        self.safety.switch_off()
        self._end_movement()
        self._problems, self._noticed, self._crash, self._watch = {}, {}, None, None
        self._places.clear()
        if devices is None:
            devices = self._virtual() if kind == "virtual" else RealDevices()
        known = {**SERIALS, **PATHS} if devices.kind == "virtual" else self.options["known"]
        if getattr(devices, "lent", None):
            known["leader"] = devices.lent[1]
        drawn = getattr(devices, "simulation", None)
        self.arm = Arm(devices, self.calibration, known, None if drawn else self.reference, self.clock)

    def _prepare(self):
        try:
            import pyarrow.parquet

            from . import recording
        except Exception:
            logging.exception("episodes cannot be recorded")
        try:
            from .planning import Planner
            self.planner = Planner(self.geometry, self.place, self.scene)
        except Exception:
            logging.exception("the search for a way does not work")

    def _virtual(self):
        simulation = painter = None
        if self.options.get("simulation"):
            try:
                from .simulation import Painter, Simulation
                simulation = Simulation(self.geometry, self.place, self.scene, self.training["rest"])
                painter = Painter(simulation, self.clock)
                painter.start()
            except Exception:
                logging.exception("the simulation does not work")
                simulation = None
        world = VirtualDevices(self.calibration, self.training["rest"], clock=self.clock, simulation=simulation, painter=painter)
        if self.options.get("dataset"):
            world.loading = threading.Thread(target=self._load, args=(world,), daemon=True)
            world.loading.start()
        else:
            world.shows = self._show
        return world

    def _show(self):
        """The invisible hand does the task with the things of the scene."""
        from .hand import shown
        return shown(self.geometry, self.place, self.scene, self.training["rest"])

    def _load(self, world):
        try:
            world.episodes = Episodes(self.options["dataset"])
        except Exception:
            logging.exception("episodes were not loaded")

    # Commands

    def handle(self, command, now):
        name = command["cmd"]
        if name == "beat":
            self.window, self.beat_at = command["window"], now
            return
        try:
            answer = getattr(self, f"_do_{name}")(command, now)
        except Refused as error:
            answer = error.answer
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            logging.warning("command %s: %r", name, error)
            answer = {"refused": "bad_command"}
        except Exception:                      # a mistake in one command must not leave the arm without a master
            logging.exception("command %s", name)
            answer = {"refused": "bad_command"}
        if "id" in command and answer is not LATER:
            self.outbox.send("answer", (command["id"], answer))

    def _calculate(self, command, work, then):
        """Calculates beside the loop. then(result) runs in the loop and gives the answer."""
        def finished(future):
            self._done.append((command, future, then))
        self.desk.submit(work).add_done_callback(finished)
        return LATER

    def _finish_calculations(self, now):
        while self._done:
            command, future, then = self._done.popleft()
            self.handle_result(command, future, then, now)

    def handle_result(self, command, future, then, now):
        try:
            answer = then(future.result(), now)
        except Refused as error:
            answer = error.answer
        except Exception:
            logging.exception("command %s", command["cmd"])
            answer = {"refused": "bad_command"}
        if "id" in command:
            self.outbox.send("answer", (command["id"], answer))

    def _do_stop(self, command, now):
        stopped, at = self._stop(Reason("you_voice" if command.get("by") == "voice" else "you_button")), command.get("at")
        if stopped and self._watch and isinstance(at, (int, float)) and 0 <= (late := time.time() - at / 1000) < 1:
            self._watch.pressed_at = now - late          # the window knows when the button went down

    def _do_resume(self, command, now):
        if self.arm.follower.position is None:
            raise Refused("no_position", device="follower")
        self.safety.resume(self.arm.follower.position)
        self._event("resumed")

    def _nobody_calibrates(self):
        if any(link.calibrating for link in self.arm.links.values()):
            raise Refused("calibrating")

    def _do_power(self, command, now):
        link = self.arm.follower
        self._nobody_calibrates()
        if link.position is None:
            raise Refused("no_position", device="follower")
        if not command["on"]:
            self.safety.finish()
            self._end_movement()
            self._motors(link.release)
            self.safety.switch_off()
            return self._event("motors_off")
        if self.safety.power:
            return
        if link.differs:
            raise Refused("calibration_differs")
        if self.arm.devices.kind == "real" and command.get("ready") is not True:
            raise Refused("remind")                      # once a day the window asks to clear the table and to keep the plug at hand
        self._motors(link.hold)
        self.safety.switch_on(link.position)
        self._event("motors_on")

    @staticmethod
    def _motors(work, *arguments):
        """An order that the motors confirm. When one of them does not, the person is told."""
        try:
            work(*arguments)
        except Outside as error:
            raise Refused("outside", joints=error.joints) from error
        except (ConnectionError, RuntimeError) as error:
            logging.warning("%s: %s", work.__name__, error)
            raise Refused("motors_failed") from error

    def _do_slide(self, command, now):
        goal = [float(v) for v in command["goal"]]
        if len(goal) != len(JOINTS) or not all(math.isfinite(v) for v in goal):
            raise Refused("bad_command")
        if self.safety.source != "sliders":
            self._begin("sliders", self.speed, now)
        self.safety.want("sliders", goal, now)

    def _do_speed(self, command, now):
        self.speed = max(SPEEDS[0], min(SPEEDS[1], float(command["value"])))

    def _do_limits(self, command, now):
        self.safety.narrow(command["value"])
        self._arrange()

    def _do_stop_key(self, command, now):
        if self.safety.source:
            raise Refused("moving")
        self.key.choose(command["value"])

    def _do_play(self, command, now):
        world = self.arm.devices
        if world.kind != "virtual":
            raise Refused("only_virtual")
        if world.episodes is None:
            raise Refused("not_ready")
        self._play(Player(world.episodes, int(command["episode"]) % len(world.episodes), self.speed, max(self.top_speed), world=world), now)

    def _play(self, player, now):
        self._lead_by(player, now)
        if player.world and player.world.simulation:
            self.recorded = Recorded(player.world, player)
        self._event("episode_started", episode=player.name)

    def _do_repeat(self, command, now):
        """Repeats an episode of any recording. The program has compared its calibration and says how fast."""
        if not self.safety.power:
            raise Refused("motors_off")
        if self.safety.stopped:
            raise Refused("stopped")
        world, rate = self.arm.devices if self.arm.devices.kind == "virtual" else None, max(0.1, min(1.0, float(command["rate"])))

        def begin(recording, now):
            if not self.safety.power:
                raise Refused("motors_off")
            self._play(Player(recording, int(command["episode"]), self.speed, max(self.top_speed), command["cut"], rate, world, command["key"], command["name"]), now)
        return self._calculate(command, lambda: open_recording(command["folder"]), begin)

    # Recording

    def _do_record(self, command, now):
        """Begins an episode. The follower must already repeat the leader."""
        if self.recorder:
            raise Refused("recording")
        if not isinstance(self.guide, Follow) or self.guide.joined_at is None:
            raise Refused("not_following")
        for role in CAMERAS:
            if self.arm.camera_state(role) != "ok":
                raise Refused("no_picture", device=role)
        from .recording import Recorder
        virtual = self.arm.devices.kind == "virtual"
        try:
            self.recorder = Recorder(command["folder"], command["info"] | {"virtual": virtual}, float(command["longest"]), now, seen=command.get("look"))
        except OSError as error:
            logging.warning("recording: %s", error)
            raise Refused("not_saved") from error
        if virtual:
            self.arm.devices.begin_episode()
            self.recorder.started += SETTLE if self.arm.devices.simulation else 0
        self._event("recording_started")

    def _do_record_end(self, command, now):
        if self.recorder and not self.recorder.guide:          # the record of a launch ends with the launch
            self._end_recording("you")

    # A model

    def _do_drive(self, command, now):
        """A model leads the arm. Everything is recorded, a correction of a person becomes an episode of its own."""
        def may():
            if self.recorder:
                raise Refused("recording")
            if not self.safety.power:
                raise Refused("motors_off")
            if self.safety.stopped:
                raise Refused("stopped")
            for role in CAMERAS:
                if self.arm.camera_state(role) != "ok":
                    raise Refused("no_picture", device=role)

        def begin(brain, now):
            from .recording import Recorder
            virtual, link = self.arm.devices.kind == "virtual", self.arm.follower
            see = lambda: (list(link.position), {role: self.arm.camera(role).feed.picture for role in CAMERAS})
            try:
                may()
                guide = Drive(brain, see, self.safety.command, self.arm.leader, self.safety, max(self.top_speed), max(0.1, min(1.0, float(command["rate"]))),
                              max(1, min(1000, int(command["every"]))), max(1.0, min(1200.0, float(command["longest"]))), command["model"], command.get("key"), command.get("trial"), float(command["slowest"]))
                self._lead_by(guide, now)
                self.recorder = Recorder(command["folder"], command["info"] | {"virtual": virtual}, guide.longest + 1, now, guide.source, command.get("look"))
                self.recorder.guide, self.recorder.corrected = guide, command["corrected"]
            except OSError as error:
                logging.warning("recording: %s", error)
                self.safety.finish()
                self._leave_guide()
                raise Refused("not_saved") from error
            except Refused:
                brain.close()
                raise
            if virtual:
                self.arm.devices.begin_episode()
            code, params = guide.began()
            self._event(code, **params)
        may()
        return self._calculate(command, lambda: Brain(command["address"], command["secret"], command["model"]), begin)

    def _do_take_over(self, command, now):
        """The person takes the arm from the model with the leader."""
        if not isinstance(self.guide, Drive) or self.safety.source != Drive.source:
            raise Refused("no_model_leads")
        leader = self.arm.leader
        if leader.position is None:
            raise Refused("no_leader")
        if leader.differs:
            raise Refused("calibration_differs")
        if leader.held:
            self._motors(leader.release)
        self.guide.take_over()
        if self.arm.devices.kind == "virtual":
            self.arm.devices.hand = "meet"
        self._event("taken_over")

    def _do_give_back(self, command, now):
        if not isinstance(self.guide, Drive) or self.safety.source != Drive.source:
            raise Refused("no_model_leads")
        self.guide.give_back()
        if self.arm.devices.kind == "virtual":
            self.arm.devices.hand = False
        self._event("given_back")

    def _record(self, now, goal):
        """One row of the episode, after the goal of this cycle went to the motors."""
        recorder, link = self.recorder, self.arm.follower
        if recorder is None:
            return
        if recorder.error:
            return self._end_recording("not_saved")
        if self.safety.source != recorder.source:
            return self._end_recording(*((self.safety.stopped.code, self.safety.stopped.params) if self.safety.stopped else (recorder.guide.why if recorder.guide else "leader_let_go",)))
        if now < recorder.started:
            return
        if now - recorder.started >= recorder.longest:
            return self._end_recording("longest")
        feeds = {role: self.arm.camera(role).feed for role in CAMERAS}
        recorder.add(now, goal if goal is not None else self.safety.command, link.position, self.arm.leader.position, link.read_at == now, {role: (feed.number, feed.picture) for role, feed in feeds.items()}, recorder.guide.mode if recorder.guide else None)

    def _end_recording(self, why, params=None):
        recorder, self.recorder = self.recorder, None
        recorder.ended, recorder.why = why, params or {}
        guide = recorder.guide
        if guide:
            from .recording import corrections, cut
            recorder.answers, recorder.about = guide.answers, guide.facts()

        def close():
            content = {"folder": str(recorder.folder), "ended": why, "virtual": recorder.info["virtual"], "takes": []}
            try:
                content["saved"] = recorder.finish()
                if guide and content["saved"]:
                    for number, (first, last) in enumerate(corrections(recorder.rows.get("who", [])), 1):
                        take = {key: f"{value}-{number}" if key in ("folder", "id") else value for key, value in recorder.corrected.items()}
                        folder = take.pop("folder")
                        cut(recorder.folder, folder, first, last, take | {"virtual": recorder.info["virtual"], "part": [first, last]}, recorder.seen)
                        content["takes"].append(folder)
            except Exception as error:
                logging.exception("the episode was not saved")
                content |= {"saved": False, "error": f"{type(error).__name__}: {error}"}
            self.outbox.send("launch" if guide else "take", content)
        self._closing = threading.Thread(target=close, daemon=True, name="end of the recording")
        self._closing.start()

    def _do_follow(self, command, now):
        leader = self.arm.leader
        if not self.safety.power:
            raise Refused("motors_off")
        if leader.position is None:
            raise Refused("no_leader")
        if leader.differs:
            raise Refused("calibration_differs")
        if leader.held:
            self._motors(leader.release)                 # otherwise it could not be moved by hand
        self._lead_by(Follow(leader, self.speed, max(self.top_speed), self.safety), now)
        self._mistakes = self._count_mistakes()

    def _do_move(self, command, now):
        """A movement of poses. The program has already looked them up. guarded: some of them are points, so its way is looked at first."""
        if not self.safety.power:
            raise Refused("motors_off")
        if self.safety.stopped:
            raise Refused("stopped")
        start = list(self.safety.command)

        def begin(refusal, now):
            if refusal:
                raise Refused("way_not_free", why=refusal)
            if not self.safety.power or far(self.safety.command, start)[0] > SAME_PLACE:
                raise Refused("plan_old")
            guide = Steps(command["steps"], self.safety.command, self.safety.allowed, self.top_speed, command["name"], command.get("key"))
            self._lead_by(guide, now, bool(command.get("guarded")))
            self._event("movement_started", name=guide.name)
        if not command.get("guarded"):
            return begin(None, now)
        poses = [start, *([float(v) for v in step["angles"]] for step in command["steps"])]
        return self._calculate(command, lambda: self._plan(lambda planner: planner.look_along(poses))[1], begin)

    # Points on the table

    def _plan(self, work):
        """Returns the result of the planner and None, or None and the reason why not."""
        if self.planner is None:
            self._prepare()
        if self.planner is None:
            return None, {"code": "no_planner", "params": {}}
        from .planning import No
        try:
            return work(self.planner), None
        except No as reason:
            return None, {"code": reason.code, "params": reason.params}

    def _where(self):
        """The angles a movement would begin with. The ordered ones when the motors hold: a held arm sags a little."""
        if self.arm.follower.position is None:
            raise Refused("no_position", device="follower")
        return list(self.safety.command or self.arm.follower.position)

    def _do_plan(self, command, now):
        """Looks for a way to a point. Nothing moves. The window draws the way."""
        if self.safety.source:
            raise Refused("moving")
        point, start = {key: float(command["point"][key]) for key in ("x", "y", "z", "tilt", "turn")}, self._where()
        if not all(map(math.isfinite, point.values())):
            raise Refused("bad_command")
        self.planned = None

        def work():
            from .planning import drawn, sampled
            route, reason = self._plan(lambda planner: planner.plan(start, point))
            ring = self.geometry.ring(point["z"], point["tilt"], point["turn"])
            return {"ring": ring, "no": reason} if reason else {"ring": ring, "route": route, "line": drawn(self.geometry, route), "poses": sampled(route), "end": [round(v, 2) for v in route[-1]]}

        def answer(found, now):
            if route := found.pop("route", None):
                self._plans += 1
                self.planned = {"id": self._plans, "route": route, "point": point}
                found["plan"] = self._plans
            return found
        return self._calculate(command, work, answer)

    def _do_point(self, command, now):
        """Goes along a way that was planned and shown before."""
        plan = self.planned
        if not self.safety.power:
            raise Refused("motors_off")
        if not plan or plan["id"] != command["plan"] or far(self.safety.command, plan["route"][0])[0] > SAME_PLACE:
            raise Refused("plan_old")
        steps = [{"route": plan["route"][1:], "speed": max(SPEEDS[0], min(SPEEDS[1], float(command["speed"]))), "pause": 0}]
        self._lead_by(Steps(steps, self.safety.command, self.safety.allowed, self.top_speed, key=command.get("key"), point=plan["point"]), now, True)
        self._event("point_started", **self._for_person(plan["point"]))

    def _for_person(self, point):
        """A place as the person counts it: from the zero on the table."""
        return {key: round(point[key] - zero, 1) for key, zero in zip("xyz", self.place["origin"])}

    def _arrange(self, put=()):
        """The zero, the limits, the table or the places of things on it were changed. put: ids of the loose things that go to their places."""
        self.geometry = geometry = Geometry(self.safety.allowed, self.geometry.zero, self.geometry.jaw)
        self.planned, place, scene = None, self.place, self.scene
        self.desk.submit(lambda: self.planner and self.planner.arrange(geometry, place, scene))
        simulation = getattr(self.arm and self.arm.devices, "simulation", None)
        if simulation:
            simulation.arrange(geometry, place, simulation.scene if self._other_things(simulation) else scene, put)

    def _other_things(self, simulation):
        from .scene import shape_of
        return shape_of(simulation.scene) != shape_of(self.scene)

    def _do_place(self, command, now):
        """The table, the work zone or the zero of the arm was changed."""
        if self.safety.source:
            raise Refused("moving")
        self.place, self.geometry.zero = table.clean_place(command["place"]), [float(v) for v in command["zero"]]
        self._arrange()

    def _do_scene(self, command, now):
        """A thing was moved or changed. A moved one goes to its new place, the others stay where the arm has left them. Other things need another model, it is built beside the loop."""
        before, self.scene = {one["id"]: one for one in self.scene["things"]}, table.clean_scene(command["scene"])
        moved = [one["id"] for one in self.scene["things"] if one["id"] in before and any(one[key] != before[one["id"]][key] for key in ("x", "y", "turn"))]
        self._arrange(moved)
        simulation = getattr(self.arm.devices, "simulation", None)
        if not simulation or not self._other_things(simulation):
            return None
        scene, geometry = self.scene, self.geometry

        def work():
            from .scene import build
            return build(geometry, scene) if self.scene is scene else None       # meanwhile the person has gone on

        def then(model, now):
            if model is not None and self.scene is scene and getattr(self.arm.devices, "simulation", None) is simulation:
                simulation.replace(model, self.geometry, self.place, scene)
        return self._calculate(command, work, then)

    def _simulation(self):
        simulation = getattr(self.arm.devices, "simulation", None)
        if not simulation:
            raise Refused("only_virtual")
        return simulation

    def _do_put_back(self, command, now):
        self._simulation().put_back()

    def _do_view(self, command, now):
        """The free view of the simulation. The window asks again and again while it shows it."""
        self._simulation()
        self.arm.devices.painter.look(command["turn"], command["lift"], command["away"], now)

    def _do_own_leader(self, command, now):
        """The real leader leads the virtual follower."""
        if self.arm.devices.kind != "virtual":
            raise Refused("only_virtual")
        self._nobody_calibrates()
        if self.safety.source:
            raise Refused("moving")
        if bool(command["on"]) == bool(self.arm.devices.lent):
            return
        serial = self.options["known"].get("leader")
        if command["on"] and not serial:
            raise Refused("no_leader")
        world = self._virtual()
        if command["on"]:
            world.lent = (RealDevices(), serial)
        self.use("virtual", world)

    def _do_finish(self, command, now):
        self.safety.finish()

    def _do_calibrate(self, command, now):
        """The steps of a calibration. At the end the motors have their old one again."""
        link, step = self.arm.links[command["role"]], command["step"]
        if link.state != "ok":
            raise Refused("no_position", device=link.role)
        if step == "begin":
            self._nobody_calibrates()
            if self.safety.power or link.held:
                raise Refused("motors_on")
            if link.differs:
                raise Refused("calibration_differs")     # otherwise the motors would get back something that is in no file
            return self._motors(link.begin_calibration)
        work = link.calibrating
        if not work:
            raise Refused("bad_command")
        if step == "middle" and work.step == "middle":
            self._motors(link.set_middle)
        elif step == "compare" and work.step == "ranges":
            if work.jumped:
                raise Refused("calibration_jumped", joints=sorted(work.jumped, key=JOINTS.index))
            if work.short:
                raise Refused("calibration_short", joints=work.short)
            work.step = "compare"
        elif step == "save" and work.step == "compare":
            result = work.result()
            self._motors(link.apply, work.before)
            self.outbox.send("calibrated", {"role": link.role, "calibration": result, "virtual": self.arm.devices.kind == "virtual"})
        elif step == "cancel":
            self._motors(link.apply, work.before)
        else:
            raise Refused("bad_command")

    def _do_calibration_write(self, command, now):
        link = self.arm.links[command["role"]]
        self._nobody_calibrates()
        if link.state != "ok":
            raise Refused("no_position", device=link.role)
        if self.safety.power or link.held:
            raise Refused("motors_on")
        self._motors(link.apply)
        self._event("calibration_written", device=link.role)

    def _do_use(self, command, now):
        if command["arm"] not in ("real", "virtual"):
            raise Refused("bad_command")
        self._nobody_calibrates()
        if self.arm.follower.held and self.arm.devices.kind == "real" and command["arm"] == "virtual":
            raise Refused("motors_on")
        if command["arm"] != self.arm.devices.kind:
            self.use(command["arm"])
            self._event("arm_chosen", kind=command["arm"])

    def _do_fault(self, command, now):
        world = self.arm.devices
        if world.kind != "virtual" or command["name"] not in FAULTS:
            raise Refused("bad_command")
        world.faults = {command["name"]} if command["on"] else set()
        self.arm.presence.look()

    def _do_swap_cameras(self, command, now):
        self.arm.swap_cameras()

    def _do_check(self, command, now):
        """Measures now, calculates in a thread so that the loop keeps its pace."""
        for link in self.arm.links.values():
            link.compare_calibration()
        arms = {role: {"state": link.state, "port": link.port, "differs": link.differs, "volts_ok": USUAL[role],
                       **(link.health or {}), "heat_limits": link.heat_limits} for role, link in self.arm.links.items()}
        cameras = {role: self._camera_now(role, now) for role in CAMERAS}
        kind, drawn = self.arm.devices.kind, bool(getattr(self.arm.devices, "simulation", None))
        seen = None if drawn else command["seen"]

        def work():
            try:
                self.outbox.send("checked", {"arm": kind, "results": checks.run(arms, cameras, seen and checks.seen_pictures(seen), drawn)})
            except Exception:
                logging.exception("check")
                self.outbox.send("checked", {"arm": kind, "results": None})
        threading.Thread(target=work, daemon=True, name="check").start()

    def _do_snapshot(self, command, now):
        """Saves the pictures of this moment. files: {camera: file}. Returns their light and sharpness, and where the object is seen from above."""
        pictures = {}
        for role in command["files"]:
            link = self.arm.camera(role)
            if self.arm.camera_state(role) != "ok" or link.feed.picture is None:
                raise Refused("no_picture", device=role)
            pictures[role] = link.feed.picture.copy()
        virtual = self.arm.devices.kind == "virtual"

        def work():
            from .examine import find
            for role, picture in pictures.items():
                if not cv2.imwrite(command["files"][role], cv2.cvtColor(picture, cv2.COLOR_RGB2BGR)):
                    return {"refused": "not_saved"}
            exact = {role: (round(checks.brightness(picture), 1), round(checks.sharpness(picture), 1)) for role, picture in pictures.items()}
            return {"virtual": virtual, "at": find(pictures.get("front"), command.get("look")), "ranges": {role: {"brightness": [light, light], "sharpness": [sharp, sharp]} for role, (light, sharp) in exact.items()}}
        return self._calculate(command, work, lambda found, now: found)

    def _camera_now(self, role, now):
        link = self.arm.camera(role)
        return {"state": self.arm.camera_state(role), "picture": link.feed.picture if link else None, "rate": link.feed.rate(now) if link else None}

    # Movement

    def _begin(self, source, speed, now, streams=False, guarded=False):
        self._leave_guide()
        self.safety.lead(source, speed, now, streams, guarded)
        # A camera that is already out does not forbid to bring the arm home: the card about it is on the screen. One that fails on the way stops the arm.
        self._blind = {role for role in CAMERAS if self.arm.camera_state(role) != "ok"}
        if not self.key.watch(True):
            self.safety.finish()
            raise Refused("stop_key_taken")

    def _lead_by(self, guide, now, guarded=False):
        self._begin(guide.source, guide.speed, now, streams=True, guarded=guarded)
        self.guide = guide
        if isinstance(guide, Follow) and self.arm.devices.kind == "virtual":
            self.arm.devices.hand = True

    def _count_mistakes(self):
        return sum(link.glitches for link in self.arm.links.values()), self.late

    def _session(self, now):
        """How long the follower has repeated the leader, and what went wrong meanwhile."""
        if not isinstance(self.guide, Follow):
            return None
        errors, late = (a - b for a, b in zip(self._count_mistakes(), self._mistakes))
        return {"seconds": round(now - self.guide.joined_at) if self.guide.joined_at is not None else None, "errors": errors, "late": late}

    def _leave_guide(self):
        guide, session = self.guide, self._session(self.clock())
        self.guide = None
        if self.recorded:
            self.recorded.over, self.recorded = True, None
        if isinstance(guide, (Follow, Drive)) and self.arm.devices.kind == "virtual":
            self.arm.devices.hand = False
        if isinstance(guide, Drive):
            guide.brain.close()
            if not self.safety.stopped:
                code, params = guide.ended()
                self._event(code, **params)
        if session and session["seconds"]:
            self._event("leader_finished", **session)

    def _end_movement(self):
        self._leave_guide()
        self.key.watch(False)

    def _stop(self, reason):
        """Returns False when there was nothing to stop."""
        moving, position, now = self.safety.source, self.arm.follower.position, self.clock()
        if not self.safety.stop(reason, position):
            return False
        self._event("stopped", reason=reason.code, moving=moving, **reason.params)
        self._watch = None
        if moving and position and len(self._places) > 1:
            (began, before), (ended, after) = self._places[0], self._places[-1]
            self._watch = StopWatch(moving, now, before, after, ended - began)
        return True

    def _lead(self, now, position):
        guide = self.guide
        if guide is None or self.safety.source != guide.source or position is None or "late" in getattr(self.arm.devices, "faults", ()):
            return
        speed = guide.speed
        try:
            goal = guide.goal(now, position)
        except Halt as halt:
            return self._stop(halt.reason)
        if goal is None and isinstance(guide, Drive):
            return self.safety.finish()               # its end is told when the guide is left
        if goal is None:
            code, params = guide.ended()
            if guide.source == "point":
                there = self.geometry.forward(position)
                code, params = "point_reached", self._for_person(there) | {"mm": round(math.dist([there[k] for k in "xyz"], [guide.point[k] for k in "xyz"]), 1), "key": guide.key}
            self._event(code, **params)
            return self.safety.finish()
        if guide.speed != speed:
            self.safety.lead(guide.source, guide.speed, now, streams=True)
        self.safety.want(guide.source, goal, now)

    def _look_after_motors(self, now):
        """Motors that lost their power are off, although nobody released them."""
        link = self.arm.follower
        if self.safety.power and link.state == "ok" and link.health and not all(link.health["torque"]):
            self._end_movement()
            self.safety.switch_off()
            self._event("motors_lost")
        for role in list(self._to_apply):
            link = self.arm.links[role]
            if link.state == "ok" and link.health and not link.held:
                self._to_apply.discard(role)
                if link.differs:
                    try:
                        link.apply()
                        self._event("calibration_written", device=role)
                    except (ConnectionError, RuntimeError) as error:
                        logging.warning("calibration of %s: %s", role, error)

    def _measure_stop(self, now, position):
        if self._watch and position:
            result = self._watch.look(now, position)
            if result:
                self._watch = None
                if result["speed"] >= 5:       # a stop of an arm that hardly moved says nothing
                    self._event("stop_measured", **result)
        if position:
            self._places.append((now, list(position)))
        else:
            self._places.clear()

    def cycle(self, now):
        self._starts.append(now)
        self.arm.tick(now)
        self._finish_calculations(now)
        follower = self.arm.follower
        self._look_after_motors(now)
        if self.key.pressed.is_set():
            self.key.pressed.clear()
            if self._stop(Reason("you_key")) and self._watch and 0 <= now - self.key.pressed_at < 1:
                self._watch.pressed_at = self.key.pressed_at
        self._lead(now, follower.position)
        broken = self.safety.watch(now, self._facts(now))
        if broken:
            self._stop(broken)
        goal = self.safety.step(now, follower.position)
        if goal is not None:
            try:
                self.arm.write(goal)
            except (ConnectionError, RuntimeError) as error:
                logging.warning("goal was not sent: %s", error)
        self._record(now, goal)
        if self.key.watching and not self.safety.source:
            self._end_movement()
        self._measure_stop(now, follower.position)
        self._tell_dip(now)
        awake = self.safety.power and self.arm.devices.kind == "real"
        if awake != self._awake:
            self._awake = awake
            stay_awake(awake)
        self._report(now)

    def _facts(self, now):
        link = self.arm.follower
        health = link.health or {}
        self._blind -= {role for role in CAMERAS if self.arm.camera_state(role) == "ok"}
        ages = {role: now - self.arm.camera(role).feed.at for role in CAMERAS if role not in self._blind and self.arm.camera(role) and self.arm.camera(role).feed.at is not None}
        return Facts(window=self.window, program_age=now - self.beat_at, arm_age=now - (link.read_at or 0.0), camera_ages=ages,
                     volts=health.get("volts", []), volt_limits=VOLTS["follower"], heat=health.get("heat", []), heat_limits=link.heat_limits,
                     alarms=health.get("alarms", []), odd=link.odd)

    def _tell_dip(self, now):
        """The voltage of the follower was strange for a moment: which motor, and how the others were then. At most once a minute, the file arm.log has them all."""
        dip, self.arm.follower.dip = self.arm.follower.dip, None
        low, high = USUAL["follower"]
        readings = [one["volts"] for one in dip or [] if any(not low <= v <= high for v in one["volts"])]
        if readings and now - self._dip_at > 60:
            self._dip_at = now
            far = lambda v: abs(v - (low + high) / 2)
            worst = max(readings, key=lambda volts: max(map(far, volts)))
            volts = max(worst, key=far)
            self._event("voltage_dip", volts=volts, joint=JOINTS[worst.index(volts)], best=min(worst, key=far), count=len(readings))

    # Reports

    def _event(self, code, **params):
        self.outbox.send("event", {"code": code, "params": params, "virtual": self.arm.devices.kind == "virtual"})

    def _report(self, now):
        self._cycle += 1
        self._follow_problems(now)
        changed = (self.safety.source, self.safety.stopped, self.safety.power, tuple(self._problems))
        if self._cycle % 3 == 0 or changed != self._shown:
            self._shown = changed
            feeds = {role: link.feed for role in CAMERAS if (link := self.arm.camera(role))}
            painter = getattr(self.arm.devices, "painter", None)
            if painter and now < painter.view_until:
                feeds["view"] = painter.feeds["view"]
                if self.recorded:
                    feeds["recorded"] = self.recorded.feed
            self.outbox.live(self.state(now), feeds)
        if self.arm.learned and self.arm.devices.kind == "real":
            self.outbox.send("learned", dict(self.arm.learned))
            self.options["known"].update(self.arm.learned)
            self.arm.learned.clear()

    def _follow_problems(self, now):
        found = {p.id: p for p in self.arm.problems(now, self.busy.name)}
        if any(p.code.startswith("port_busy") for p in found.values()):
            self.busy.look(now)
        if self._crash:
            found["crash"] = self._crash
        away = {device for p in found.values() if p.code not in HEALTH for device in p.devices}
        self._noticed = {key: self._noticed.get(key, now) for key in found}
        self._gone = {key: self._gone.get(key, now) for key in self._problems.keys() - found.keys()}
        for key in [key for key, at in self._gone.items() if now - at >= SURE]:
            problem, since, named = self._problems.pop(key)
            back = [device for device in named if device not in away]
            if back or not named:                  # otherwise its device has another problem now, for example first no power and then no cable
                self.outbox.send("solved", {"code": problem.code, "params": problem.params | ({"devices": back} if "devices" in problem.params else {}), "seconds": round(now - since, 1), "virtual": self.arm.devices.kind == "virtual"})
        for key, problem in found.items():
            if key in self._problems:
                _, since, named = self._problems[key]
                self._problems[key] = (problem, since, named + [device for device in problem.devices if device not in named])      # the devices of a hub return one by one
            elif now - self._noticed[key] >= SURE:
                self._problems[key] = (problem, now, problem.devices)
                self.outbox.send("problem", {"code": problem.code, "params": problem.params, "details": problem.details, "virtual": self.arm.devices.kind == "virtual"})

    def state(self, now):
        arm, safety, guide = self.arm, self.safety, self.guide
        first, last = self._starts[0], self._starts[-1]
        tidy = lambda values: None if values is None else [round(float(v), 1) for v in values]
        return {
            "arm": arm.devices.kind,
            "arms": {role: {"state": link.state, "port": link.port, "position": tidy(link.position), "glitches": link.glitches, "differs": link.differs, "heat_limit": min(link.heat_limits, default=None),
                            **{key: link.health[key] for key in ("volts", "heat", "torque") if link.health}} for role, link in arm.links.items()},
            "cameras": {role: {"state": arm.camera_state(role), "rate": round(self._camera_now(role, now)["rate"] or 0.0, 1)} for role in CAMERAS},
            "goal": tidy(safety.goal), "power": safety.power, "source": safety.source, "speed": self.speed,
            "stopped": safety.stopped and {"code": safety.stopped.code, "params": safety.stopped.params},
            "limits": [tidy(limit) for limit in safety.allowed], "calibration_limits": [tidy(limit) for limit in safety.angles],
            "rate": round((len(self._starts) - 1) / (last - first)) if last > first else 0, "late": self.late,
            "episode": {"number": guide.episode, "second": round(guide.second, 1), "seconds": round(len(guide.action) / RATE, 1)} if isinstance(guide, Player) else None,
            "leader": self._session(now), "recording": self._recorded(now), "movement": {"name": guide.name, "step": guide.number + 1, "steps": len(guide.steps)} if isinstance(guide, Steps) else None,
            "drive": guide.state() if isinstance(guide, Drive) else None,
            "calibrating": next(({"role": role} | link.calibrating.state() for role, link in arm.links.items() if link.calibrating), None),
            "episodes": len(arm.devices.episodes) if getattr(arm.devices, "episodes", None) else 0,
            "faults": sorted(getattr(arm.devices, "faults", ())), "gripper": self._gripper(), "simulation": self._simulated(),
            "problems": [{"id": p.id, "code": p.code, "params": p.params, "details": p.details, "seconds": round(now - since)} for p, since, _ in self._problems.values()],
        }

    def _recorded(self, now):
        recorder = self.recorder
        return {"second": max(0.0, round(now - recorder.started, 1)), "longest": recorder.longest, "frames": len(recorder.rows["time"]), "lost": sum(film.lost for film in recorder.films.values())} if recorder else None

    def _gripper(self):
        """Place of the gripper in the frame of the arm, calculated from the measured angles."""
        position = self.arm.follower.position
        return {key: round(value, 1) for key, value in self.geometry.forward(position).items() if key != "jaw"} if position else None

    def _simulated(self):
        """What the window has to know about the simulation, None without it."""
        world = self.arm.devices
        if not getattr(world, "simulation", None):
            return None
        return {**world.simulation.things(), "own_leader": bool(world.lent), "draws": not world.painter.failed}

    def run(self, commands):
        planned = self.clock()
        while not self.outbox.closed:
            now = self.clock()
            try:
                while commands.poll():
                    self.handle(commands.recv(), now)
            except (EOFError, OSError):
                break                          # the program is gone
            try:
                self.cycle(now)
                self._crash = None
            except Exception as error:         # a mistake in the program must not leave the arm without a master
                from .arm import Problem
                logging.exception("cycle")
                self._crash = Problem("crash", "program_error", {}, f"{type(error).__name__}: {error}")
                self._stop(Reason("program_error"))
            planned += 1 / RATE
            wait = planned - self.clock()
            if wait > 0:
                time.sleep(wait)
            else:
                self.late += 1
                planned = self.clock()
        self._stop(Reason("program_closed"))
        self.cycle(self.clock())

    def close(self):
        self.key.watch(False)
        if self.recorder:
            self._end_recording("program_closed")
        if self._closing:
            self._closing.join(3.0)            # the next start finds the finished episode
        for link in self.arm.links.values():
            if link.calibrating:
                try:
                    link.apply(link.calibrating.before)
                except (ConnectionError, RuntimeError) as error:
                    logging.warning("the old calibration was not returned: %s", error)
        self.arm.close()
        self.arm.wait_closed()
        if getattr(self.arm.devices, "painter", None):
            self.arm.devices.painter.close()
            if self.arm.devices.painter.is_alive():
                self.arm.devices.painter.join(2.0)
        self.desk.shutdown(wait=False, cancel_futures=True)


class BusyProgram:
    """Finds a running program that is known to hold the ports. In the background: a list of all programs takes longer than one cycle."""

    def __init__(self, names=lambda: [p.info["name"] or "" for p in psutil.process_iter(["name"])]):
        self.name, self._names, self._at = None, names, -9.0

    def look(self, now):
        if now - self._at > 3.0:
            self._at = now
            threading.Thread(target=self._look, daemon=True, name="busy program").start()

    def _look(self):
        self.name = next(("SenseCraft Robotics" for name in self._names() if "sensecraft" in name.lower()), None)


def main(commands, reports, options):
    handler = logging.handlers.RotatingFileHandler(options["log"], maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(threadName)s %(message)s")
    faulthandler.enable(open(Path(options["log"]).with_name("arm-crash.log"), "a"))     # a crash inside a driver leaves no trace in the log
    psutil.Process().nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
    cv2.setNumThreads(1)          # the pictures are small, more threads only cost time
    loop = Loop(options, Outbox(reports))
    try:
        loop.run(commands)
    except Exception:
        logging.exception("arm process")
        raise
    finally:
        loop.close()
