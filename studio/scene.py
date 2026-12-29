"""The arm, the table, the things on it and both cameras as one MuJoCo model.

The cameras stand where the pictures of 23 December 2026 show them: the drawn arm was moved over the recorded one until both had the same outline.
These places are estimates.
"""
import functools
import math
from pathlib import Path

import mujoco
import numpy as np

from .kinematics import FOOT
from .safety import JOINTS
from .table import PICTURE as SIZE, SCENE, WALL

ARM = Path(__file__).with_name("so101") / "so101_new_calib_camera.xml"
CAP, POINT = 14, 18              # mm of a tube: its cap and the end that gets narrower
TOP_CAMERA = {"place": (250.4, 159.7), "quat": (0.99906, 0.03201, 0.02466, -0.01562), "fovy": 47.8}
GRIPPER_CAMERA = {"place": (-8.5, 72.6, 4.3), "quat": (-0.05886, -0.03991, 0.21265, 0.97454), "fovy": 46.0}
# The jaws as blocks, because MuJoCo fills the hollow between them: slices along the jaw, from and to in mm.
FIXED_JAW = [((-16.3, -6, -104.5), (-7.9, 5.6, -95)), ((-20, -7.3, -95), (-7.9, 6.9, -85)), ((-23.6, -8.1, -85), (-9.9, 7.7, -75)), ((-30.9, -9.5, -75), (-11.6, 9.5, -55)), ((-35.2, -22, -55), (-13.3, 22, -20))]
MOVING_JAW = [((-12.3, -82, 13.7), (-3.9, -75, 24.1)), ((-12.3, -75, 12.1), (1, -65, 25.7)), ((-10.3, -65, 11.3), (4.2, -55, 26.5)), ((-8.3, -55, 9.6), (6.3, -35, 28.1)), ((-8.3, -35, 8), (7.4, -25, 29.8))]
ARM_TOUCH, THING, JAWS, HAND = 1, 2, 4, 8       # bits of what can touch what
BODIES = ("base", "shoulder", "upper_arm")      # what the hand could run into
OWN_BODY = 1                    # group of the parts that the gripper camera must not see: itself


@functools.cache
def _lighter(file, scale):
    """Corners and faces of a mesh after all corners in one cube of a millimetre became one. The files make 400,000 faces for a picture, for that an Intel graphics card needed 0.1 s. In 640 x 480 pixels the difference is not seen."""
    corners = np.fromfile(ARM.parent / "assets" / file, np.dtype([("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("rest", "<u2")]), offset=84)["corners"].reshape(-1, 3) * scale
    cubes = np.floor(corners / 0.001).astype(np.int64) @ [1, 1 << 20, 1 << 40]
    number = np.unique(cubes, return_inverse=True)[1]
    points = np.stack([np.bincount(number, corners[:, i]) for i in range(3)], 1) / np.bincount(number)[:, None]
    faces = number.reshape(-1, 3)
    faces = faces[(faces != np.roll(faces, 1, 1)).all(1)]
    return points, faces[np.unique(np.sort(faces, 1) @ [1, 1 << 20, 1 << 40], return_index=True)[1]]


def shape_of(scene):
    """What a model is built for. When only places, light or masses change, the same model goes on."""
    return [[one[key] for key in ("id", "shape", "size", "colour", "fixed")] for one in scene["things"]] + [[scene["mat"]["there"], scene["mat"]["size"], scene["mat"]["colour"]]]


def ends(geometry):
    """How far each joint of the model turns, in radians, a little more than its limits."""
    low, high = (geometry.model([limit[side] for limit in geometry.limits]) for side in (0, 1))
    return [[math.radians(a - 0.3), math.radians(b + 0.3)] for a, b in zip(low, high)]


def build(geometry, scene=SCENE, detailed=True):
    """detailed: with everything that is only looked at. Without it the arm can also touch itself, which is needed to look for a way and too much for the physics."""
    spec = mujoco.MjSpec.from_file(str(ARM))
    spec.option.timestep, spec.option.integrator = 0.002, mujoco.mjtIntegrator.mjINT_IMPLICITFAST
    spec.option.cone, spec.option.impratio = mujoco.mjtCone.mjCONE_ELLIPTIC, 10
    spec.visual.global_.offwidth, spec.visual.global_.offheight = SIZE
    spec.visual.map.znear, spec.visual.quality.shadowsize = 0.01, 2048
    spec.visual.headlight.ambient[:], spec.visual.headlight.diffuse[:], spec.visual.headlight.specular[:] = [0.38] * 3, [0.22] * 3, [0] * 3
    for material in spec.materials:
        material.rgba = (0.08, 0.08, 0.09, 1) if "sts3215" in material.name or "wrist_camera_so101" in material.name else (0.93, 0.93, 0.91, 1)
    spec.add_texture(name="sky", type=mujoco.mjtTexture.mjTEXTURE_SKYBOX, builtin=mujoco.mjtBuiltin.mjBUILTIN_GRADIENT, rgb1=(0.80, 0.82, 0.83), rgb2=(0.62, 0.65, 0.67), width=64, height=384)
    if detailed:
        for mesh in list(spec.meshes):
            points, faces = _lighter(mesh.file, tuple(mesh.scale))
            spec.add_mesh(name=f"{mesh.name} light", uservert=points.ravel(), userface=faces.ravel(), inertia=mujoco.mjtMeshInertia.mjMESH_INERTIA_SHELL)
    for geom in list(spec.geoms):
        if geom.meshname == "wrist_camera_so101_v1" and geom.group == 2:
            geom.group = OWN_BODY
        if detailed and geom.group in (OWN_BODY, 2):
            geom.meshname += " light"
        if geom.group == 3:
            if geom.meshname in ("wrist_roll_follower_so101_v1", "moving_jaw_so101_v1"):
                spec.delete(geom)
            else:
                geom.contype, geom.conaffinity = ARM_TOUCH, THING
                if not detailed and geom.parent.name in BODIES:
                    geom.conaffinity |= HAND
                elif not detailed and geom.parent.name != "lower_arm":
                    geom.contype |= HAND
        elif not detailed and geom.parent.name == "base":
            geom.contype, geom.conaffinity = 0, HAND
        elif not detailed:
            spec.delete(geom)
    for i, name in enumerate(JOINTS):
        spec.joint(name).range = spec.actuator(name).ctrlrange = ends(geometry)[i]
    for body, blocks in (("gripper", FIXED_JAW), ("moving_jaw_so101_v1", MOVING_JAW)):
        for number, (a, b) in enumerate(blocks):
            a, b = np.array(a) / 1000, np.array(b) / 1000
            spec.body(body).add_geom(name=f"{body} {number}", type=mujoco.mjtGeom.mjGEOM_BOX, pos=(a + b) / 2, size=(b - a) / 2, group=3, mass=0,
                                     contype=JAWS | (0 if detailed else HAND), conaffinity=THING, condim=4, friction=[1, 0.005, 0.0001], rgba=(0, 1, 0, 0.3))
    _add_things(spec, scene, detailed)
    return spec.compile()


def _paint(colour, alpha=1.0):
    return (*(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)), alpha)


def _add_things(spec, scene, detailed):
    block, world, mm = mujoco.mjtGeom.mjGEOM_BOX, spec.worldbody, 0.001
    solid = {"contype": THING, "conaffinity": THING | ARM_TOUCH | JAWS, "group": 0}
    seen = {"contype": 0, "conaffinity": 0, "group": 0, "mass": 0}
    world.add_geom(name="table", type=mujoco.mjtGeom.mjGEOM_PLANE, pos=[0.2, 0.1, FOOT * mm], size=[0.6, 0.6, 0.01], rgba=(0.78, 0.70, 0.63, 1), **solid)
    for thing in scene["things"]:
        body = world.add_body(name=f"thing {thing['id']}")
        if thing["shape"] == "spot":
            if detailed:
                (long, wide, _), paint = thing["size"], _paint(thing["colour"])
                body.add_geom(type=block, size=(long / 2 * mm, wide / 2 * mm, 0.4 * mm), rgba=paint, **seen)
            continue
        if not thing["fixed"]:
            body.add_freejoint(name=f"thing {thing['id']}")
        _add_shape(spec, body, thing, solid | ({} if thing["fixed"] else {"condim": 6, "friction": [scene["friction"], 0.005, 0.0005]}), seen, detailed)
    world.add_camera(name="front", fovy=TOP_CAMERA["fovy"], quat=TOP_CAMERA["quat"], pos=np.array([*TOP_CAMERA["place"], SCENE["camera"]]) * mm)
    spec.body("gripper").add_camera(name="gripper", fovy=GRIPPER_CAMERA["fovy"], quat=GRIPPER_CAMERA["quat"], pos=np.array(GRIPPER_CAMERA["place"]) * mm)
    if detailed:
        world.add_light(name="lamp", pos=(0.1, -0.1, 1.5), dir=(0.05, 0.1, -1), diffuse=[0.55] * 3, specular=[0.1] * 3, castshadow=True)
        mat = scene["mat"]
        if mat["there"]:
            world.add_geom(name="mat", type=block, size=(mat["size"][0] / 2 * mm, mat["size"][1] / 2 * mm, 0.6 * mm), rgba=_paint(mat["colour"]), **seen)


def _add_shape(spec, body, thing, solid, seen, detailed):
    """The middle of a body is the middle of the thing, the one of a tray lies on the table."""
    cylinder, block, mm, (length, width, height), paint = mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_BOX, 0.001, thing["size"], _paint(thing["colour"])
    shape = thing["shape"]
    if shape == "box":
        body.add_geom(type=block, size=np.array(thing["size"]) / 2 * mm, rgba=paint, mass=0.001, **solid)
    elif shape == "cylinder":
        body.add_geom(type=cylinder, size=[width / 2 * mm, height / 2 * mm, 0], rgba=paint, mass=0.001, **solid)
    elif shape == "ball":
        body.add_geom(type=mujoco.mjtGeom.mjGEOM_SPHERE, size=[width / 2 * mm, 0, 0], rgba=paint, mass=0.001, **solid)
    elif shape == "tray":
        for name, place, half in (("floor", (0, 0, WALL / 2), (length / 2, width / 2, WALL / 2)),
                                  ("left", (0, (width - WALL) / 2, height / 2), (length / 2, WALL / 2, height / 2)), ("right", (0, (WALL - width) / 2, height / 2), (length / 2, WALL / 2, height / 2)),
                                  ("far", ((length - WALL) / 2, 0, height / 2), (WALL / 2, width / 2, height / 2)), ("near", ((WALL - length) / 2, 0, height / 2), (WALL / 2, width / 2, height / 2))):
            body.add_geom(name=f"{thing['id']} {name}", type=block, pos=np.array(place) * mm, size=np.array(half) * mm, rgba=paint, **solid)
    elif shape == "tube":
        radius, half, along, glass = width / 2, length / 2, (math.sqrt(0.5), 0, math.sqrt(0.5), 0), (0.86, 0.90, 0.92, 0.55)
        straight = length - CAP - POINT
        for x, thick, long, colour in ((CAP / 2 - half, height / 2, CAP, paint), (CAP - half + straight / 2, radius, straight, glass)):
            body.add_geom(type=cylinder, pos=(x * mm, 0, 0), quat=along, size=[thick * mm, long / 2 * mm, 0], rgba=colour, mass=0.001, **solid)
        ring, name = [(math.cos(a), math.sin(a)) for a in np.arange(24) * math.pi / 12], f"{thing['id']} point"
        spec.add_mesh(name=name, uservert=[v * mm for x, thick in ((0, radius), (POINT, 3)) for y, z in ring for v in (x, y * thick, z * thick)])
        body.add_geom(name=name, type=mujoco.mjtGeom.mjGEOM_MESH, meshname=name, pos=((half - POINT) * mm, 0, 0), rgba=glass, mass=0.001, **solid)
        if detailed:
            body.add_geom(type=cylinder, pos=(0.004, 0, 0), quat=along, size=[(radius + 0.3) * mm, straight * 0.265 * mm, 0], rgba=(0.96, 0.96, 0.96, 0.9), **seen)


def turned(degrees):
    return [math.cos(math.radians(degrees) / 2), 0, 0, math.sin(math.radians(degrees) / 2)]


def arrange(model, data, scene, table=FOOT, put=None):
    """Puts the things where the scene says. put: ids of the loose ones that go back to their places, None: all of them."""
    mm = 0.001
    model.geom_pos[model.geom("table").id][2] = table * mm
    model.cam_pos[model.camera("front").id][2] = scene["camera"] * mm
    if model.nlight:
        model.light_diffuse[:], model.vis.headlight.ambient[:], model.vis.headlight.diffuse[:] = 0.55 * scene["light"], 0.38 * scene["light"], 0.22 * scene["light"]
        if scene["mat"]["there"]:
            mat = model.geom("mat").id
            model.geom_pos[mat], model.geom_quat[mat] = (scene["mat"]["x"] * mm, scene["mat"]["y"] * mm, (table + 0.5) * mm), turned(scene["mat"]["turn"])
    loose = set()
    for thing in scene["things"]:
        body, place = model.body(f"thing {thing['id']}").id, (thing["x"] * mm, thing["y"] * mm)
        high = 1.2 if thing["shape"] == "spot" else 0 if thing["shape"] == "tray" else thing["size"][2] / 2
        if thing["fixed"]:
            model.body_pos[body], model.body_quat[body] = (*place, (table + high) * mm), turned(thing["turn"])
            continue
        loose.add(body)
        model.body_inertia[body] *= thing["mass"] / 1000 / model.body_mass[body]
        model.body_mass[body] = thing["mass"] / 1000
        if put is None or thing["id"] in put:
            joint = model.joint(f"thing {thing['id']}")
            at, to = joint.qposadr[0], joint.dofadr[0]
            data.qpos[at:at + 7] = [*place, (table + high + 0.5) * mm, *turned(thing["turn"])]
            data.qvel[to:to + 6] = 0
    for geom in range(model.ngeom):
        if model.geom_bodyid[geom] in loose or model.geom_contype[geom] & JAWS:
            model.geom_friction[geom, 0] = scene["friction"]
    mujoco.mj_setConst(model, mujoco.MjData(model))


def pose(model, data, geometry, angles):
    """Puts the arm at these angles at once, without moving there."""
    data.qpos[:6] = [math.radians(a) for a in geometry.model(angles)]
