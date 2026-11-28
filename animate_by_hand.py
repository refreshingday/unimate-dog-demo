"""Hand-keyed (procedural) versions of the five UniMate dog motions.

Written by Claude to compare with UniMate's output. It works on the exact rig that
UniMate exported: it imports a UniMate dog GLB, clears its animation, then keys a
new motion and exports a GLB with the same timing (60 frames at 30 fps).

Armature space of that rig: +Y is up, +Z is forward (nose), +X is the dog's left.
Feet are driven by IK targets so they stay planted. The result is baked to plain
FK rotation keys and the constraints are removed before export.

Usage (bpy 4.0 module):  python -I animate_by_hand.py <unimate_dog.glb> <out_dir>
"""
import sys, os, math
import bpy
from mathutils import Vector, Quaternion

SRC, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
FPS, N = 30, 60
X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))  # left, up, forward
D = math.radians


def smooth(track, f):
    """Interpolate a keyed track [(frame, value), ...] with smoothstep easing."""
    if f <= track[0][0]:
        return track[0][1]
    for (f0, a), (f1, b) in zip(track, track[1:]):
        if f <= f1:
            s = (f - f0) / (f1 - f0)
            s = s * s * (3 - 2 * s)
            if isinstance(a, (int, float)):
                return a + (b - a) * s
            return tuple(x + (y - x) * s for x, y in zip(a, b))
    return track[-1][1]


def gait(phase, L, duty, lift):
    """Foot offset relative to the body: stance slides back, swing arcs forward."""
    p = phase % 1.0
    if p < duty:
        return L / 2 - L * (p / duty), 0.0
    s = (p - duty) / (1 - duty)
    return -L / 2 + L * (0.5 - 0.5 * math.cos(math.pi * s)), lift * math.sin(math.pi * s)


class Rig:
    def __init__(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=SRC)
        sc = bpy.context.scene
        for o in list(sc.objects):
            if o.name.startswith("Icosphere"):
                bpy.data.objects.remove(o)
        self.arm = next(o for o in sc.objects if o.type == "ARMATURE")
        self.arm.animation_data_clear()
        self.arm0, self.travel = self.arm.location.copy(), 0.0
        for pb in self.arm.pose.bones:
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.location = (0, 0, 0)
        sc.render.fps, sc.frame_start, sc.frame_end = FPS, 0, N - 1
        self.sc = sc
        B = self.arm.data.bones
        # IK end points: hock for the hind legs, wrist for the front legs
        self.feet = {}
        for s in "LR":
            for bone, leg in ((f"{s}_Calf", f"{s}H"), (f"{s}_Forearm", f"{s}F")):
                e = bpy.data.objects.new(f"IK_{leg}", None)
                sc.collection.objects.link(e)
                e.parent = self.arm
                rest = Vector(B[bone].tail_local)
                e.location = rest
                c = self.arm.pose.bones[bone].constraints.new("IK")
                c.target, c.chain_count = e, 2
                self.feet[leg] = (e, rest)

    def rot(self, bone, axis, angle):
        """Rotation about an armature-space axis, expressed in the bone's rest frame."""
        local = self.arm.data.bones[bone].matrix_local.to_3x3().inverted() @ axis
        return Quaternion(local.normalized(), angle)

    def pose(self, bone, *rots):
        q = Quaternion()
        for axis, ang in rots:
            q = q @ self.rot(bone, axis, ang)
        pb = self.arm.pose.bones[bone]
        pb.rotation_quaternion = q

    def hips(self, up=0.0, fwd=0.0, pitch=0.0, yaw=0.0, roll=0.0):
        """Root offset in armature space; pitch > 0 lifts the nose.

        Forward travel goes on the armature object, not the Hips bone, so the mesh
        node moves with the dog (viewers that frustum-cull skinned meshes by their
        node position would otherwise hide a dog that has walked away).
        """
        self.travel = fwd
        self.arm.location = self.arm0 + self.arm.matrix_world.to_3x3().normalized() @ Vector((0, 0, fwd))
        pb = self.arm.pose.bones["Hips"]
        pb.location = self.arm.data.bones["Hips"].matrix_local.to_3x3().inverted() @ Vector((0, up, 0))
        self.pose("Hips", (X, -pitch), (Y, yaw), (Z, roll))

    def foot(self, leg, up=0.0, fwd=0.0, side=0.0):
        """Foot target in the world frame (minus the object's travel, as targets ride on it)."""
        e, rest = self.feet[leg]
        e.location = rest + Vector((side, up, fwd - self.travel))

    def key(self, f):
        self.arm.keyframe_insert("location", frame=f)
        for pb in self.arm.pose.bones:
            pb.keyframe_insert("rotation_quaternion", frame=f)
            if pb.name == "Hips":
                pb.keyframe_insert("location", frame=f)
        for e, _ in self.feet.values():
            e.keyframe_insert("location", frame=f)

    def reset(self):
        self.travel = 0.0
        self.arm.location = self.arm0
        for pb in self.arm.pose.bones:
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.location = (0, 0, 0)
        for leg in self.feet:
            self.foot(leg)

    def bake_export(self, name):
        bpy.context.view_layer.objects.active = self.arm
        self.arm.select_set(True)
        bpy.ops.object.mode_set(mode="POSE")
        bpy.ops.nla.bake(frame_start=0, frame_end=N - 1, only_selected=False, visual_keying=True,
                         clear_constraints=True, use_current_action=True, bake_types={"POSE"})
        bpy.ops.object.mode_set(mode="OBJECT")
        for e, _ in self.feet.values():
            bpy.data.objects.remove(e)
        keep = self.arm.animation_data.action
        for act in list(bpy.data.actions):      # drop UniMate's imported clip
            if act != keep:
                bpy.data.actions.remove(act)
        path = os.path.join(OUT, f"dog_hand_{name}.glb")
        bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_animations=True,
                                  export_frame_range=True, export_force_sampling=True)
        print("[hand] wrote", path)


LEGS = ("LH", "LF", "RH", "RF")


def locomotion(r, speed, period, duty, lift, phases, bob, spine_flex, head_nod, tail_amp):
    L = speed * duty * period            # stride that keeps stance feet still
    for f in range(N):
        t = f / FPS
        w = 2 * math.pi * t / period
        r.reset()
        travel = speed * t
        r.hips(up=bob(w), fwd=travel, pitch=D(spine_flex * 0.4) * math.sin(w + 1.0))
        r.pose("Spine", (X, -D(spine_flex) * math.sin(w)))
        r.pose("Spine1", (X, D(spine_flex) * math.sin(w)))
        r.pose("Neck", (X, D(head_nod) * math.sin(2 * w)))
        r.pose("Head", (X, -D(head_nod) * 0.6 * math.sin(2 * w)))
        for i, b in enumerate(("Tail", "Tail1", "Tail2")):
            r.pose(b, (X, D(15)), (Y, D(tail_amp * (1 + 0.4 * i)) * math.sin(w - 0.7 * i)))
        for leg in LEGS:
            dz, dy = gait(t / period + phases[leg], L, duty, lift)
            r.foot(leg, up=dy, fwd=travel + dz)
        r.key(f)


def walk(r):
    locomotion(r, speed=0.5, period=1.0, duty=0.65, lift=0.07,
               phases={"LH": 0.0, "LF": 0.25, "RH": 0.5, "RF": 0.75},
               bob=lambda w: -0.012 * math.cos(2 * w), spine_flex=2, head_nod=3, tail_amp=8)


def run(r):
    locomotion(r, speed=1.6, period=0.4, duty=0.35, lift=0.13,
               phases={"LH": 0.0, "RH": 0.08, "LF": 0.5, "RF": 0.58},
               bob=lambda w: 0.035 * math.sin(w), spine_flex=10, head_nod=4, tail_amp=6)


def jump(r):
    body = [(0, (0, 0, 0)), (10, (0, 0, 0)), (20, (-0.15, -0.03, -6)), (26, (0.06, 0.25, 22)),
            (34, (0.38, 0.65, 0)), (42, (0.10, 1.05, -14)), (46, (-0.07, 1.20, -4)),
            (52, (-0.10, 1.25, 0)), (59, (0, 1.25, 0))]
    LAND = 1.25
    hind = [(0, (0, 0)), (27, (0, 0)), (32, (0.30, 0.45)), (38, (0.40, 0.80)), (44, (0.08, LAND)), (46, (0, LAND)), (59, (0, LAND))]
    front = [(0, (0, 0)), (21, (0, 0)), (27, (0.30, 0.40)), (34, (0.40, 0.85)), (40, (0.05, LAND)), (42, (0, LAND)), (59, (0, LAND))]
    for f in range(N):
        r.reset()
        up, fwd, pitch = smooth(body, f)
        r.hips(up=up, fwd=fwd, pitch=D(pitch))
        r.pose("Neck", (X, D(-pitch * 0.5)))
        tail = smooth([(0, 0), (20, -10), (30, 25), (44, 5), (59, 0)], f)
        for b in ("Tail", "Tail1", "Tail2"):
            r.pose(b, (X, D(tail)))
        hy, hz = smooth(hind, f)
        fy, fz = smooth(front, f)
        for s in "LR":
            r.foot(f"{s}H", up=hy, fwd=hz)
            r.foot(f"{s}F", up=fy, fwd=fz)
        r.key(f)


def wag(r):
    for f in range(N):
        t = f / FPS
        w = 2 * math.pi * 3.0 * t                  # 3 wags per second
        r.reset()
        r.hips(up=0.01 * math.sin(2 * w), yaw=D(4) * math.sin(w + math.pi), roll=D(2) * math.sin(w))
        for i, b in enumerate(("Tail", "Tail1", "Tail2")):
            r.pose(b, (X, D(30 if i == 0 else 5)), (Y, D(22 + 10 * i) * math.sin(w - 0.8 * i)))
        r.pose("Neck", (X, D(-8)))
        r.pose("Head", (Z, D(8) * math.sin(2 * math.pi * 0.5 * t)), (X, D(4) * math.sin(2 * w)))
        for s in "LR":
            r.pose(f"Ear_{s}", (X, D(10) * math.sin(w * 0.5 + (0 if s == "L" else 1))))
        r.key(f)


def sit(r):
    # nose-up pitch about the hip joint, rump lowered; front paws stay planted
    body = [(0, (0, 0, 0)), (8, (0, 0, 0)), (24, (-0.22, 0.02, 18)), (38, (-0.40, 0.03, 33)), (59, (-0.40, 0.03, 33))]
    hock = [(0, (0, 0)), (8, (0, 0)), (38, (-0.05, -0.12)), (59, (-0.05, -0.12))]
    for f in range(N):
        t = f / FPS
        r.reset()
        up, fwd, pitch = smooth(body, f)
        breathe = 0.006 * math.sin(2 * math.pi * 0.8 * t) * (f > 38)
        r.hips(up=up + breathe, fwd=fwd, pitch=D(pitch))
        r.pose("Spine", (X, D(-pitch * 0.15)))
        r.pose("Neck", (X, D(pitch * 0.55)))
        r.pose("Head", (Z, D(10) * smooth([(0, 0), (40, 0), (50, 1), (59, 1)], f)))
        tail = smooth([(0, 0), (38, -25), (59, -25)], f)
        r.pose("Tail", (X, D(tail)))
        hy, hz = smooth(hock, f)
        for s in "LR":
            r.foot(f"{s}H", up=hy, fwd=hz)
        r.key(f)


for name, fn in (("walks_forward", walk), ("runs_forward", run), ("jumps_forward", jump),
                 ("wags_its_tail", wag), ("sits_down", sit)):
    rig = Rig()
    fn(rig)
    rig.bake_export(name)
