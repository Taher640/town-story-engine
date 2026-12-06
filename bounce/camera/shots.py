"""Camera helpers (round 2): say what the reference camera does; get keyed `anim.Camera` channels + one layer.

Measured source: bounce/analysis/camera_look.md, curves.md section 5, critique_camera_r1.md. Timings in the
docstrings are 30 fps reference frames (fr); the API takes seconds like the rest of the engine.

    import shots as C
    cam = C.shot(S, t, red, size="medium", height="chest", move="push", amount=0.4, drift=0.35)  # -> Camera
    t1 = C.punch(cam, t + 0.5)            # every beat helper returns its END TIME (seconds)
    C.on(S, "land", C.kick)               # hook beats to move events (actor.event / S.events)
    cam = C.ots(S, t, red, over=ben)      # over-the-shoulder, ben's head/shoulder as foreground
    cam = C.shot(S, t, [red, ben], size="group", fov=32)   # two-shot / flat group wide
    cam = C.whip(S, t, ben, size="medium")                 # direction auto; never tilts up into sky
    cam = C.fly(S, t, red, ben, size="medium", height="ground")   # approach -> wrap -> release, 11 fr
    C.check(S)                            # prints caption-band heads, empty frames, >40 deg/fr turns, sky

Framing model
- The camera TARGET is the subject's posed head centre (`actor.bounds`, so sitting / lying / jumping bodies
  frame right). The head is placed on screen with the LENS SHIFT (head top at 34-35 % from the top at settle),
  so every zoom (FOV and dolly) scales about the face: heads stay at 30-35 % from the top through drifts,
  punches and shouts (the reference zoom fixed points sit on the subject's head).
- Size = projected body span (head top incl. hair -> lowest point, along the camera's up axis) as a fraction
  of frame height. Wides (< 0.4) put the body centre at 60 % from the top. Groups (list of actors / box props)
  span `width` (default 0.9) of the frame width.
- "zoom %" = image scale change of the subject, split between dolly (dist) and lens (FOV) by `dolly` (0..1).
  Reference near/far check: punches are pure lens (0), shot moves mostly lens (0.15), kicks partly physical (0.6).

Units: amounts are FRACTIONS (0.25 = +25 %), drifts are PERCENT PER FRAME (0.35 = 0.35 %/fr, as in the
analysis tables), angles degrees, rates per 30 fps frame, times seconds. Bad units raise ValueError.
Sign conventions (verified on renders): zoom + = push in; pan + = camera turns left (content moves right);
tilt + = camera looks up (content moves down); roll + = tracker roll +; lens shift: Blender units (1.0 = frame
height in portrait), content moves opposite to the shift.
`shot`, `ots`, `whip`, `fly` cut to a new camera and return it (with cam.rig, cam.info); all others return a time.
"""
import math
import os
import random
import sys

_B = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(_B, "core"), os.path.join(_B, "analysis")]
import anim  # noqa: E402

try:
    import bounce_ease as _BE  # curve-fit presets (cam_punch / cam_counter), optional
except Exception:  # pragma: no cover
    _BE = None

F = 1 / 30.0
ASPECT = 9 / 16.0           # frame width / height (portrait)

P = dict(
    # ---- framing (camera_look.md 8; critique r1 #1/#3: ref head tops 30-41 % from the top, median 34 %)
    size=dict(wide=0.25, medium=0.52, close=0.85, xclose=1.45),   # projected body span / frame height
    top_y=dict(medium=0.34, close=0.35, xclose=0.33),             # HEAD TOP (incl. hair) from the top at settle;
    # the face (zoom fixed point) sits below it by the real projected head size (medium ~0.45, close ~0.53)
    wide_centre=0.60,            # wides (< 0.4): body centre 60 % from the top (ref V3 f108 62 %, V1 f10 59 %)
    group_width=0.90,            # groups span 85-95 % of the frame width
    height=dict(chest=2.5, ground=0.6, high=None, shoulder=4.0),  # camera height (studs)
    high_el=30.0,                # high: look down 25-35 deg
    top_el=78.0,                 # top-down 70-85 deg (sized on body length)
    level_el=dict(chest=(-8.0, 5.0), shoulder=(-6.0, 6.0)),   # pitch limits that keep chest shots level
    ground_el=(8.0, 22.0),       # ground: look up between these (no skybox in our sets: keep sky < 50 %)
    ground_el_sky=(15.0, 35.0),  # ... when the set has a skybox/backdrop (S.skybox = True)
    fov=50.0, fov_ground=72.0,   # lens: default 50, low hero 70-80; flat group wides fov=32
    backing_az=60.0, backing_range=(5.0, 25.0),  # backing=True: search az +-60 for a prop 5-25 studs behind
    # ---- shot opening ease-out + drift (section 0.1/0.2)
    decay=0.85,                  # velocity x0.85 per 30 fps frame (0.80-0.89) == lerp alpha 0.15
    amount=dict(push=0.30, pull=0.15, orbit=0.0, hold=0.0),
    drift=dict(push=0.35, pull=0.30, orbit=0.22, hold=0.0),   # %/fr; sign from move (orbit drifts out)
    orbit=dict(orbit=20.0), orbit_drift=dict(orbit=0.45),      # deg of az ease-out / deg per fr after
    shot_dolly=0.15,             # share of shot zoom done by dolly (V2 S1 near/far ratio ~0.85: mostly lens)
    # ---- damped follow (critique #7): c += 0.15 (subject - c) per fr; z weight 0.35, +-0.5 dead zone
    follow_alpha=0.15, follow_z=0.35, follow_dead=0.5, follow_lead=0.12,
    # ---- beat punch (bell) [0.03,0.08,0.16,0.21,0.17,0.14,0.11,0.08,0.04,0.01] x total over 10 fr
    bell=(0.03, 0.08, 0.16, 0.21, 0.17, 0.14, 0.11, 0.08, 0.04, 0.01),
    punch_amount=0.12,
    # ---- shout: anticipation -15 % over 4 fr (measured -5.4 -2.6 -3.8 -3.1: starts at speed), 1 fr hold,
    # +25 % in 3 fr (0.45 0.40 0.15)
    shout=(0.45, 0.40, 0.15), shout_antic_vel=(0.32, 0.22, 0.25, 0.21), shout_amount=0.25, shout_antic=0.15,
    shout_antic_fr=4, shout_hold_fr=1,
    # ---- impact kick: back 20 % in 2 fr, camera drops 7 % of frame height (pivoting on the face), 4 deg roll;
    # return x0.82/fr to 75 % (= 65 % by fr 11); drop and roll held
    kick_back=0.20, kick_fr=2, kick_down=0.07, kick_roll=4.0, kick_decay=0.82, kick_recover=0.75,
    kick_dolly=0.6, kick_tilt_recover=0.0,
    # ---- slap: +14 % in 3 fr, back out to the previous framing over ~8 fr (camera_look 0.4, V3 S1 f11-23)
    slap_in=(0.45, 0.40, 0.15), slap_out=(0.26, 0.31, 0.20, 0.10, 0.06, 0.04, 0.02, 0.01), slap_amount=0.14,
    # ---- spin jolt: -3.9 % in 2 fr then 30 % back over 4 fr (V1 S4 f164-169)
    jolt_amount=-0.039, jolt_back=0.3,
    # ---- whip: old shot ramps 0.25/0.70/1.0 x peak on its last 3 fr, cut, 1 landing step 0.33 (V2 60 fps)
    whip_peak=0.38, whip_ramp=(0.25, 0.70, 1.0), whip_land=(0.33,),
    # ---- fly-through (critique #2, V2 f158-169): approach 4 fr at head height (arc-length), wrap 5 fr around
    # the arrival head (r 1.7, aim locked), release 2 fr + geometric settle (x0.5/fr)
    fly_approach=(0.10, 0.30, 0.35, 0.25), fly_wrap_fr=5, fly_r=2.0, fly_wrap_deg=135.0, fly_wrap_el=(0.0, 10.0),
    fly_release=0.5, fly_settle_fr=6, fly_fov=60.0, fly_max_len=14.0, fly_lift=0.3,
    # ---- shake (scream): new offset every 1-2 fr, wide spread, jitter on holds, no roll, no decay
    shake_x=(0.002, 0.024), shake_y=0.011, shake_flip=0.6, shake_jitter=0.15,
    # ---- dutch: snap in 2 fr and hold, or creep 0.2 deg/fr
    dutch_fr=2, dutch_rate=0.2,
    # ---- crash zoom: accelerating push 8-10 fr, +100-120 %
    crash_fr=9, crash_amount=1.1,
    # ---- check(): caption band, limits
    caption_band=(0.15, 0.28), max_turn=40.0, max_sky=0.5,
)


# ====================================================================================== small maths

def _u(az, el):
    """Unit vector from target to camera for orbit angles (deg), matching anim.Camera.sample."""
    a, e = math.radians(az), math.radians(el)
    return (-math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e))


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _norm(a):
    n = math.sqrt(_dot(a, a)) or 1e-9
    return (a[0] / n, a[1] / n, a[2] / n)


def _basis(pos, target, roll=0.0):
    """Camera basis like Blender's to_track_quat('-Z', 'Y') + roll: forward, right, up."""
    f = _norm(_sub(target, pos))
    r = _cross(f, (0, 0, 1))
    if _dot(r, r) < 1e-9:
        r = (1, 0, 0)
    r = _norm(r)
    up = _cross(r, f)
    if roll:
        c, s = math.cos(math.radians(roll)), math.sin(math.radians(roll))
        r, up = (tuple(c * r[i] + s * up[i] for i in range(3)), tuple(-s * r[i] + c * up[i] for i in range(3)))
    return f, r, up


def project(c, p):
    """Camera sample dict (pos, target, roll, fov, sx, sy) + world point -> (u, v, depth): u 0..1 left->right,
    v 0..1 TOP->bottom of the frame (portrait). depth <= 0 = behind the camera."""
    f, r, up = _basis(c["pos"], c["target"], c["roll"])
    d = _sub(p, c["pos"])
    z = _dot(d, f)
    if z <= 1e-6:
        return (0.5, 0.5, z)
    k = 1.0 / (2 * math.tan(math.radians(c["fov"]) / 2) * z)
    xh = _dot(d, r) * k - c["sx"]          # frame heights from the centre (lens shift moves content back)
    yh = _dot(d, up) * k - c["sy"]
    return (0.5 + xh / ASPECT, 0.5 - yh, z)


def _profile(vel):
    """Per-frame velocity table -> cumulative progress function of frames (piecewise-linear, = 1 at the end)."""
    tot = float(sum(vel))
    cum = [0.0]
    for v in vel:
        cum.append(cum[-1] + v / tot)

    def f(n):
        if n <= 0:
            return 0.0
        if n >= len(vel):
            return 1.0
        i = int(n)
        return cum[i] + (cum[i + 1] - cum[i]) * (n - i)
    return f


def _ls(amount):
    """Signed image scale change (0.25 = +25 %, -0.15 = -15 %) -> log scale."""
    return math.log(1 + amount)


def _fr(t, t0):
    return (t - t0) / F


def _check_amount(name, v, lo=-0.9, hi=3.0):
    if v is not None and not (lo < v < hi):
        raise ValueError("%s=%r: amounts are fractions (0.25 = +25 %%), expected %g..%g" % (name, v, lo, hi))


def _check_drift(name, v):
    if v is None or v == 0:
        return
    if abs(v) > 3.0 or abs(v) < 0.02:
        raise ValueError("%s=%r: drifts are PERCENT per frame (0.35 = 0.35 %%/fr), expected 0.02..3" % (name, v))


# ====================================================================================== posed bodies

def _sig(S):
    return tuple((len(a.layers), sum(len(c.keys) for c in a.ch.values()), repr(sorted(a.spring.items()))[:200],
                  len(getattr(a, "spring_switch", []) or [])) for a in S.actors)


def prepare(S):
    """S.prepare() only when the actors' keys/layers/springs changed since the last call (bounds need it)."""
    sig = _sig(S)
    if getattr(S, "_shots_sig", None) != sig or any(not a._sim and any(c.keys for c in a.ch.values())
                                                   for a in S.actors):
        S.prepare()
        S._shots_sig = sig


def _is_actor(x):
    return hasattr(x, "bounds")


def points(subject, t):
    """World points that bound a subject at t: actor (posed box corners + head top) or box prop dict."""
    if _is_actor(subject):
        b = subject.bounds(t)
        (x0, y0, z0), (x1, y1, z1) = b["min"], b["max"]
        # sunk below the floor: frame the visible part, but never tighter than a 3.2-stud span (a head alone
        # framed "close" would fill the lens with hair), so a buried kid keeps some floor around him
        z1 = max(z1, 0.1)
        z0 = min(max(z0, 0.0), z1 - 3.2)
        pts = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
        hx, hy, _ = b["head"]
        pts.append((hx, hy, b["top"]))
        return pts, b["head"]
    (x, y, z), (sx, sy, sz) = subject["pos"], subject["size"]
    pts = [(x + i * sx / 2, y + j * sy / 2, z + k * sz) for i in (-1, 1) for j in (-1, 1) for k in (0, 1)]
    return pts, (x, y, z + sz * 0.8)


def _yaw(subject, t):
    if _is_actor(subject):
        return math.degrees(subject.world(t)["yaw"])
    return subject.get("yaw", 0.0)


# ====================================================================================== the rig layer

class Rig:
    """All camera events of one Camera, evaluated together as ONE additive layer.

    zooms: (fn(t) -> log scale (+ = push in), dolly share 0..1)
    offs:  fn(t) -> dict of: roll, az, el (orbit about the target, deg), pan, tilt (rotate about the camera
           position, deg), dx, dy, dz (world translation of camera AND target), sx, sy (shake, fraction of
           frame width / height), shx, shy (lens shift, Blender units)."""

    def __init__(self, cam):
        self.cam = cam
        self.zooms = []
        self.offs = []
        cam.layer(self.layer)
        cam.rig = self

    def zoom(self, fn, dolly=0.0):
        self.zooms.append((fn, dolly))

    def off(self, fn):
        self.offs.append(fn)

    def base(self, t):
        cam = self.cam
        v = {n: cam.ch[n].sample(t) for n in cam.NAMES}
        for f in cam.follows:
            if f["start"] <= t <= f["end"]:
                a, tt = f["actor"], t - f["lag"]
                for ax in "xyz":
                    if ax in f["axes"]:
                        v["t" + ax] += f["weight"] * a.value("root." + ax, tt)
        return v

    def layer(self, t):
        if not self.zooms and not self.offs:
            return {}
        b = self.base(t)
        zd = zf = 0.0
        for fn, k in self.zooms:
            z = fn(t)
            zd += k * z
            zf += (1 - k) * z
        o = dict(roll=0.0, az=0.0, el=0.0, pan=0.0, tilt=0.0, dx=0.0, dy=0.0, dz=0.0, sx=0.0, sy=0.0, shx=0.0,
                 shy=0.0)
        for fn in self.offs:
            for k, v in (fn(t) or {}).items():
                o[k] += v
        dist = b["dist"] * math.exp(-zd)
        fov = math.degrees(2 * math.atan(math.tan(math.radians(b["fov"]) / 2) * math.exp(-zf)))
        az, el = b["az"] + o["az"], b["el"] + o["el"]
        T = (b["tx"] + o["dx"], b["ty"] + o["dy"], b["tz"] + o["dz"])
        if o["pan"] or o["tilt"]:
            u = _u(az, el)
            pos = tuple(T[i] + dist * u[i] for i in range(3))
            az, el = az + o["pan"], el - o["tilt"]
            u = _u(az, el)
            T = tuple(pos[i] - dist * u[i] for i in range(3))
        return dict(tx=T[0] - b["tx"], ty=T[1] - b["ty"], tz=T[2] - b["tz"], dist=dist - b["dist"],
                    az=az - b["az"], el=el - b["el"], fov=fov - b["fov"], roll=o["roll"],
                    sx=o["sx"] * ASPECT + o["shx"], sy=o["sy"] + o["shy"])


def rig(cam):
    return getattr(cam, "rig", None) or Rig(cam)


# ====================================================================================== framing

def _top_y(frac, size):
    T = P["top_y"]
    if isinstance(size, str) and size in T:
        return T[size]
    if frac <= 0.6:
        return T["medium"]
    if frac <= 1.0:
        return T["medium"] + (T["close"] - T["medium"]) * (frac - 0.6) / 0.4
    return T["xclose"]


def _extent(pts, az, el):
    """Projected spans (studs) of world points on a camera's up and right axes (orthographic approx)."""
    f = tuple(-x for x in _u(az, el))
    _, r, up = _basis((0, 0, 0), f)
    us = [_dot(p, up) for p in pts]
    rs = [_dot(p, r) for p in pts]
    return max(us) - min(us), max(rs) - min(rs), (max(us) + min(us)) / 2, (max(rs) + min(rs)) / 2


def _backing_az(S, centre, caz, fov):
    """Az within +-backing_az of caz that puts the nearest box prop 5-25 studs BEHIND the subject in view."""
    lo, hi = P["backing_range"]
    hf = math.atan(math.tan(math.radians(fov) / 2) * ASPECT)
    best = None
    for k in range(-int(P["backing_az"]), int(P["backing_az"]) + 1, 5):
        a = caz + k
        d = tuple(-x for x in _u(a, 0))             # view direction (camera -> subject), horizontal
        for p in S.props:
            if "size" not in p:
                continue
            (x, y, _), (sx, sy, _) = p["pos"], p["size"]
            v = (x - centre[0], y - centre[1], 0)
            along = _dot(v, d)
            lat = abs(v[0] * d[1] - v[1] * d[0])
            if lo <= along <= hi and lat < along * math.tan(hf) + max(sx, sy) / 2:
                score = along + 0.15 * abs(k)
                if best is None or score < best[0]:
                    best = (score, a)
    return best[1] if best else caz


def frame(S, subject, t, size="medium", height="chest", az=0.0, fov=None, side=0.0, el=None, face_y=None,
          backing=False, width=None, world_az=False, top_y=None, aim=None):
    """Camera channel values framing `subject` (actor, box prop dict, or a LIST of them) at t, from the posed
    bodies (actor.bounds). size: wide | medium | close | xclose | group | a number (projected span / frame
    height). height: chest | ground | high | top | shoulder | studs. az: degrees around the first subject from
    its front (world_az=True: absolute). side: head x offset, fraction of frame width (-0.17 = left third).
    top_y: head top (incl. hair) from the top at settle (medium 0.34, close 0.35); face_y: or give the head
    centre directly. Wides put the body centre at 0.60 (head top never above 31 %).
    backing: turn up to +-60 deg to get a prop 5-25 studs behind the subject. width: group span (0.9)."""
    prepare(S)
    subs = subject if isinstance(subject, (list, tuple)) else [subject]
    group = len(subs) > 1 or size == "group"
    pts, heads = [], []
    for s in subs:
        p, h = points(s, t)
        pts += p
        if _is_actor(s):
            heads.append(h)
    if not heads:
        heads = [points(subs[0], t)[1]]
    if group:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        tgt = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, sum(h[2] for h in heads) / len(heads))
    else:
        tgt = heads[0]
    if not group and aim is not None and not _is_actor(subs[0]):
        ax, ay, az0 = aim
        px, py, pz = subs[0]["pos"]
        yaw = math.radians(_yaw(subs[0], t))
        tgt = (px + ax * math.cos(yaw) - ay * math.sin(yaw),
               py + ax * math.sin(yaw) + ay * math.cos(yaw),
               pz + az0)
    frac = None
    if size != "group":
        frac = P["size"].get(size, size) if isinstance(size, str) else float(size)
        if not 0.05 < frac < 3:
            raise ValueError("size=%r: wide|medium|close|xclose|group or a fraction 0.05..3" % (size,))
    if fov is None:
        fov = P["fov_ground"] if height == "ground" else P["fov"]
    caz = (az if world_az else _yaw(subs[0], t) + az)
    if backing:
        caz = _backing_az(S, tgt, caz, fov)
    tanh_ = math.tan(math.radians(fov) / 2)
    e = {"high": P["high_el"], "top": P["top_el"], "ground": -12.0}.get(height, 0.0) if el is None else el
    for _ in range(3):                                  # el and distance depend on each other: iterate
        ev, eh, cu, cr = _extent(pts, caz, e)
        if group:
            dist = eh / ((width or P["group_width"]) * ASPECT * 2 * tanh_)
            if frac:
                dist = max(dist, ev / (frac * 2 * tanh_))
        else:
            dist = ev / (frac * 2 * tanh_)
        if el is None and height not in ("high", "top"):
            h = P["height"].get(height) if isinstance(height, str) else float(height)
            e = math.degrees(math.asin(max(-0.95, min(0.95, (h - tgt[2]) / dist))))
            if height == "ground":
                lo, hi = P["ground_el_sky"] if getattr(S, "skybox", False) else P["ground_el"]
                e = max(-hi, min(-lo, e))
            elif height in P["level_el"]:          # chest/shoulder read as LEVEL: the camera rises with the aim
                lo, hi = P["level_el"][height]
                e = max(lo, min(hi, e))
    vh = 2 * dist * tanh_
    ev, eh, cu, cr = _extent(pts, caz, e)
    _, _, up = _basis((0, 0, 0), tuple(-x for x in _u(caz, e)))
    head_u = _dot(tgt, up)                              # target's position on the up axis
    top_u = max(_dot((h[0], h[1], h[2] + 1.2), up) for h in heads)   # head top incl. hair (bounds: +0.6+0.6)
    if face_y is not None:
        v_head = face_y
    elif not group and not _is_actor(subs[0]):
        # Props have no head: centre the requested detail/aim point directly.
        v_head = 0.5
    elif group or (frac is not None and frac < 0.4):
        v_head = P["wide_centre"] - (head_u - cu) / vh
        v_head = max(v_head, 0.31 + (top_u - head_u) / vh)
    else:
        v_head = top_y + (top_u - head_u) / vh if top_y is not None else _top_y(frac, size) + (top_u - head_u) / vh
    return dict(tx=tgt[0], ty=tgt[1], tz=tgt[2], dist=dist, az=caz, el=e, fov=fov, roll=0.0,
                sx=-side * ASPECT, sy=v_head - 0.5)


# ====================================================================================== shots

def _install_move(cam, t0, move, amount, drift, roll, orbit, orbit_drift, pan, tilt, dolly, decay):
    """Opening ease-out (velocity x decay per fr, already full speed on frame 1) then constant drift."""
    sgn = {"push": 1, "pull": -1, "orbit": -1, "hold": 0}[move]
    amount = P["amount"][move] if amount is None else amount
    drift = P["drift"][move] if drift is None else drift
    _check_amount("amount", amount, -0.9, 3.0)
    _check_drift("drift", drift)
    orbit = P["orbit"].get(move, 0.0) if orbit is None else orbit
    orbit_drift = P["orbit_drift"].get(move, 0.0) if orbit_drift is None else orbit_drift
    r = P["decay"] if decay is None else decay
    k = P["shot_dolly"] if dolly is None else dolly
    R = rig(cam)
    A = _ls(sgn * abs(amount)) if move != "orbit" else _ls(-abs(amount))
    D = _ls(sgn * abs(drift) / 100.0) if move != "hold" else _ls(drift / 100.0)
    lr = -math.log(r)
    # velocity = max(ease-out velocity, drift): geometric until as slow as the drift (V2 S1: x0.875 -> 0.82 %/fr)
    if A and abs(A) * lr > abs(D) and (D == 0 or (A > 0) == (D > 0)):
        n_sw = math.log(abs(A) * lr / abs(D)) / lr if D else 1e9
    else:
        n_sw = 0.0

    def z(tt):
        n = max(0.0, _fr(tt, t0))
        if n <= n_sw:
            return -A * r ** n
        return -A * r ** n_sw + D * (n - n_sw)
    R.zoom(z, k)
    if orbit or orbit_drift or roll or pan or tilt:
        def o(tt):
            n = max(0.0, _fr(tt, t0))
            e = r ** n
            return dict(az=-orbit * e + orbit_drift * n, roll=roll * n, pan=-pan * e, tilt=-tilt * e)
        R.off(o)


def _cut(S, t, v, subjects, kind, move="push", amount=None, drift=None, roll=0.0, orbit=None, orbit_drift=None,
         pan=0.0, tilt=0.0, dolly=None, decay=None, follow=None, lead=None, start=None, fg=None):
    cam = S.cut(t, **v)
    _install_move(cam, t if start is None else start, move, amount, drift, roll, orbit, orbit_drift, pan, tilt,
                  dolly, decay)
    subs = subjects if isinstance(subjects, (list, tuple)) else [subjects]
    if follow:
        actor = next(s for s in subs if _is_actor(s))
        _follow(S, cam, actor, t, alpha=P["follow_alpha"] if follow is True else float(follow), lead=lead)
    cam.info = dict(t=t, kind=kind, subjects=[s for s in subs if _is_actor(s)], frame=v, fg=fg)
    _check_clear(S, cam, t)
    return cam


def shot(S, t, subject, size="medium", height="chest", az=0.0, move="push", amount=None, drift=None,
         roll=0.0, fov=None, side=0.0, el=None, face_y=None, backing=False, width=None, world_az=False,
         orbit=None, orbit_drift=None, pan=0.0, tilt=0.0, dolly=None, decay=None, follow=None, lead=None,
         start=None, fg=None, pose_t=None, top_y=None, aim=None, track="auto"):
    """Hard cut at t to a camera on `subject` (actor, box prop or a list = two-shot / group) that opens at FULL
    speed and eases out exponentially (velocity x0.85/fr: 85 % of the move done by fr 12), then drifts at a
    constant rate forever. The framing given (see `frame`) is where the ease-out SETTLES.
    move: push | pull | orbit | hold. amount: ease-out image scale change, fraction (0.6 = +60 %; pull 0.15 =
    -15 %); drift: %/fr after (push 0.35, pull 0.30, orbit 0.22 out). roll: deg/fr creep. orbit: deg of az in
    the ease-out (orbit move 20); orbit_drift: deg/fr. pan/tilt: deg riding the ease-out (ref ratio ~0: keep 0).
    follow: True = damped follow of the first actor (0.15/fr, z 0.35, lead room `lead` 0.12 of frame width).
    track: "auto" = follow a single actor's yaw changes (keeps the opening angle through turns); False holds a
    deliberate locked angle. world_az shots stay absolute and never track.
    fg: an actor/prop that should be foreground (check() warns if it is not in frame).
    pose_t: frame the pose the subject has at this time instead of at t (e.g. the seated pose of a sit that
    starts in the shot).
    Ref: V2 S1 trunk push (8.70, 7.70, 6.87 ... %/fr, x0.885, then 0.82 %/fr), V1 S4 pull -15.5 % in 8 fr.
    Returns the new Camera."""
    subs = subject if isinstance(subject, (list, tuple)) else [subject]
    actors = [s for s in subs if _is_actor(s)]
    if track == "auto":
        track = not world_az and len(subs) == 1 and len(actors) == 1
    ref_t = pose_t if pose_t is not None else t
    v = frame(S, subject, ref_t, size, height, az, fov, side, el, face_y, backing,
              width, world_az, top_y, aim)
    cam = _cut(S, t, v, subject, "shot", move, amount, drift, roll, orbit, orbit_drift, pan, tilt, dolly, decay,
               follow, lead, start, fg)
    if track and actors and not world_az and subs[0] is actors[0]:
        _track_yaw(cam, actors[0], ref_t)
    return cam


def ots(S, t, subject, over, side="right", size=0.30, fov=55.0, height=None, move="push", amount=None,
        drift=None, **kw):
    """Over-the-shoulder (V3 S6/S10, V3 S9): the camera sits behind `over`'s shoulder at shoulder height and
    looks at `subject`'s head; `over`'s head and shoulder fill ~25-50 % of the frame on `side` ("right" /
    "left"), the subject sits at `size` in the opposite third. The distance comes from size + fov.
    Returns the new Camera."""
    prepare(S)
    hs = over_head = None
    _, hs = points(subject, t)
    bo = over.bounds(t)
    over_head = bo["head"]
    sgn = 1 if side == "right" else -1
    d = _norm((over_head[0] - hs[0], over_head[1] - hs[1], 0))       # subject -> over (horizontal)
    lat = (d[1], -d[0], 0)                                           # right of the view (camera looks along -d)
    ev = 5.6
    dist = ev / (size * 2 * math.tan(math.radians(fov) / 2))
    so = math.hypot(over_head[0] - hs[0], over_head[1] - hs[1])
    back = max(1.2, dist - so)
    if not 1.0 <= dist - so <= 4.5:
        print("shots.ots WARNING: camera %.1f studs behind %s's head (wants 1.5-2.5); adjust size/fov"
              % (dist - so, over.name))
    hz = (bo["top"] - 1.6) if height is None else height                # shoulder height (~4 studs standing)
    pos = (over_head[0] + d[0] * back - lat[0] * sgn * 0.9, over_head[1] + d[1] * back - lat[1] * sgn * 0.9, hz)
    dist, caz, el = _orbit_of(pos, hs)
    v = dict(tx=hs[0], ty=hs[1], tz=hs[2], dist=dist, az=caz, el=el, fov=fov, roll=0.0,
             sx=-(-0.17 * sgn) * ASPECT, sy=0.40 - 0.5)
    return _cut(S, t, v, subject, "ots", move, amount, drift, fg=over, **kw)


# ====================================================================================== damped follow

def _follow(S, cam, actor, t0, alpha=0.15, lead=None, wz=None, dead=None):
    """Critically damped follow of the actor's posed position (bounds head), evaluated lazily at bake time:
    c += alpha (p - c) per 30 fps frame; z follows at weight wz outside a +-dead zone; lead room in the
    direction of travel (fraction of frame width, saturating at ~2 studs/s)."""
    lead = P["follow_lead"] if lead is None else lead
    wz = P["follow_z"] if wz is None else wz
    dead = P["follow_dead"] if dead is None else dead
    k = -math.log(1 - alpha) * 30.0
    cache = {}
    v0 = cam.info["frame"] if hasattr(cam, "info") else None

    def sim():
        prepare(S)
        dt = 1 / 120.0
        t_end = S.duration + 0.1
        for tt, c in S.cuts:
            if tt > t0 + 1e-6 and c is not cam:
                t_end = tt
                break
        p0 = actor.bounds(t0)["head"]
        c = list(p0)
        vel = [0.0, 0.0]
        arr = []
        n = int((t_end - t0) / dt) + 2
        for i in range(n):
            tt = t0 + i * dt
            p = actor.bounds(tt)["head"] if i % 2 == 0 else p
            prev = list(c)
            a = 1 - math.exp(-k * dt)
            for j in range(3):
                c[j] += a * (p[j] - c[j])
            for j in range(2):
                vel[j] += (1 - math.exp(-6 * dt)) * ((c[j] - prev[j]) / dt - vel[j])
            arr.append((c[0] - p0[0], c[1] - p0[1], c[2] - p0[2], vel[0], vel[1]))
        cache["arr"], cache["dt"] = arr, dt

    def off(tt):
        if tt < t0:
            return {}
        if "arr" not in cache:
            sim()
        arr, dt = cache["arr"], cache["dt"]
        i = min(len(arr) - 1, int((tt - t0) / dt))
        dx, dy, dz, vx, vy = arr[i]
        ez = math.copysign(max(0.0, abs(dz) - dead), dz) * wz
        b = cam.rig.base(tt)
        az = b["az"]
        track = getattr(cam, "track_az", None)    # _track_yaw adds its offset after this layer is installed
        if track is not None:
            az += (track(tt) or {}).get("az", 0.0)
        ra = math.radians(az)
        right = (-math.cos(ra), -math.sin(ra))
        vr = vx * right[0] + vy * right[1]
        vw = 2 * b["dist"] * math.tan(math.radians(b["fov"]) / 2) * ASPECT
        ld = lead * vw * math.tanh(vr / 2.0)
        return dict(dx=dx + ld * right[0], dy=dy + ld * right[1], dz=ez)
    rig(cam).off(off)


def _track_yaw(cam, actor, t0):
    """Orbit the camera with the actor's yaw changes, preserving the opening angle from `frame()`.

    `frame()` chooses az once, relative to the actor's yaw at the cut. Without this layer a turn or a walk-away
    leaves the camera behind and the next frames show the back of the head. The offset is additive, so an
    intentional az (three-quarter, profile, low/high) is kept; only the actor's rotation is followed."""
    yaw0 = _yaw(actor, t0)

    def off(tt):
        if tt < t0:
            return {}
        return dict(az=_yaw(actor, tt) - yaw0)

    cam.track_az = off                        # _follow reads this so lead room follows the tracked view
    rig(cam).off(off)


# ====================================================================================== beat moves

def _anchor(cam, t, anchor, zfn):
    """Keep frame point `anchor` (u, v) still while zoom zfn(t) scales about the head (lens-shift compensation)."""
    if anchor is None:
        return
    c = cam.ch
    sx, sy = c["sx"].sample(t), c["sy"].sample(t)
    uh, vh = 0.5 - sx / ASPECT, 0.5 + sy
    ax, ay = (anchor[0] - uh) * ASPECT, -(anchor[1] - vh)
    rig(cam).off(lambda tt: (lambda k: dict(shx=k * ax, shy=k * ay))(math.exp(zfn(tt)) - 1))


def punch(cam, t, amount=None, frames=10, style="bell", dolly=0.0, anchor=None):
    """Beat punch-in that does NOT return. style "bell": ease-in 3 fr, ease-out 6 fr, peak velocity on fr 4
    (profile .03 .08 .16 .21 .17 .14 .11 .08 .04 .01 x total; V3 S12 f314-323 +11 %, V2 S7 +7.5 %).
    style "spring": the curve-fit sit punch (cam_punch, 0.14 s rise, 7 % overshoot; V3 S2 f39-43 +15 %).
    Negative amount = bell pull-out (V2 S3 -6 %). anchor=(u, v): zoom toward that frame point instead of the
    head (V2 S7: toward the speaker at u 0.65). Returns end time."""
    amount = P["punch_amount"] if amount is None else amount
    _check_amount("amount", amount)
    A = _ls(amount)
    if style == "spring" and _BE is not None:
        def z(tt):
            u = tt - t
            return 0.0 if u <= 0 else A * _BE.bounce_ease(u, preset="cam_punch")
        end = t + 0.3
    else:
        prof = _profile(P["bell"])
        s = len(P["bell"]) / float(frames)

        def z(tt):
            return A * prof(_fr(tt, t) * s)
        end = t + frames * F
    rig(cam).zoom(z, dolly)
    _anchor(cam, t, anchor, z)
    return end


def shout(cam, t, amount=None, antic=None, antic_fr=None, dolly=0.0, profile=None, anchor=None):
    """Hard punch-in on a shout, starting at t: +25 % in 3 fr (velocity .45 .40 .15). With antic > 0 it is
    preceded by a pull-back of `antic` over 4 fr (starting at speed) ending 1 fr before t (V3 S3 "PA ...
    PAPA!!!": f75-78 -15 %, f80-82 +27 %; the opening punch f66-69 +23 % = shout(antic=0, profile=(.5,.36,.14))).
    Returns end time."""
    amount = P["shout_amount"] if amount is None else amount
    antic = P["shout_antic"] if antic is None else antic
    _check_amount("amount", amount)
    _check_amount("antic", antic, -1e-9, 0.9)
    n_a = P["shout_antic_fr"] if antic_fr is None else antic_fr
    R = rig(cam)
    prof = _profile(profile or P["shout"])
    A = _ls(amount)
    zs = [lambda tt: A * prof(_fr(tt, t))]
    if antic:
        ta = t - (n_a + P["shout_hold_fr"]) * F
        B = _ls(-antic)
        pa = _profile(P["shout_antic_vel"])
        sa = len(P["shout_antic_vel"]) / float(n_a)
        zs.append(lambda tt: B * pa(_fr(tt, ta) * sa))
    for z in zs:
        R.zoom(z, dolly)
        _anchor(cam, t, anchor, z)
    return t + len(profile or P["shout"]) * F


def kick(cam, t, back=None, down=None, roll=None, frames=None, recover=None, decay=None, dolly=None):
    """Impact kick (V3 f118-130): within 2 fr the camera is knocked BACK ~20 % image scale, drops by `down`
    x frame height while still aiming at the face (it looks up: background slides down, ref ty +38/480) and
    rolls 3-6 deg; then it springs back with a critically damped return (velocity x0.82/fr) toward 75 % of the
    kick = ~65 % recovered after 10-11 fr, never past the start. Drop and dutch are held.
    Returns the time the return is ~done (+13 fr)."""
    back = P["kick_back"] if back is None else back
    down = P["kick_down"] if down is None else down
    roll = P["kick_roll"] if roll is None else roll
    nk = P["kick_fr"] if frames is None else frames
    rec = P["kick_recover"] if recover is None else recover
    r = P["kick_decay"] if decay is None else decay
    k = P["kick_dolly"] if dolly is None else dolly
    _check_amount("back", back, -0.9, 0.9)
    K = _ls(-back)
    tr = P["kick_tilt_recover"]
    c = cam.sample(t)
    dist = math.dist(c["pos"], c["target"])
    drop_el = math.degrees(math.atan(down * 2 * math.tan(math.radians(c["fov"]) / 2)))  # same image drop

    def shape(n):          # 0 -> 1 (knocked) -> 1 - rec (asymptote)
        if n <= 0:
            return 0.0
        if n <= nk:
            return n / nk
        return 1.0 - rec * (1 - r ** (n - nk))
    R = rig(cam)
    R.zoom(lambda tt: K * shape(_fr(tt, t)), k)

    def o(tt):
        n = _fr(tt, t)
        if n <= 0:
            return {}
        s = min(1.0, n / nk)
        if n > nk:
            s = 1.0 - tr * (1 - r ** (n - nk))
        return dict(el=-drop_el * s, roll=roll * s)
    if down or roll:
        R.off(o)
    del dist
    return t + (nk + 11) * F


def slap(cam, t, amount=None, dolly=0.0, anchor=None):
    """Slap / hit punch-in AND back out (V3 S1 f11-23, camera_look 0.4): +14 % in 3 fr (.45 .40 .15), then
    eases back to the previous framing over 8 fr (.26 .31 .20 .10 .06 .04 .02 .01). Returns end time."""
    amount = P["slap_amount"] if amount is None else amount
    _check_amount("amount", amount)
    A = _ls(amount)
    pi, po = _profile(P["slap_in"]), _profile(P["slap_out"])
    n_in = len(P["slap_in"])

    def z(tt):
        n = _fr(tt, t)
        return A * (pi(n) - po(n - n_in))
    rig(cam).zoom(z, dolly)
    _anchor(cam, t, anchor, z)
    return t + (n_in + len(P["slap_out"])) * F


def jolt(cam, t, amount=None, back=None, dolly=0.3):
    """Spin jolt (V1 S4 f164-169): -3.9 % in 2 fr, then 30 % of it back over ~4 fr. Returns end time."""
    amount = P["jolt_amount"] if amount is None else amount
    back = P["jolt_back"] if back is None else back
    return kick(cam, t, back=-amount, down=0, roll=0, frames=2, recover=back, decay=0.6, dolly=dolly)


def counter(cam, t, amount=-0.045, dolly=0.0):
    """Camera counter-move on a big story beat (curve fit cam_counter, V3 S12 pillar): first leans ~50 % the
    wrong way for 0.12 s, then glides to `amount` with no overshoot (0.44 s). Returns end time."""
    A = _ls(amount)
    if _BE is None:
        return punch(cam, t, amount)

    def z(tt):
        u = tt - t
        return 0.0 if u <= 0 else A * _BE.bounce_ease(u, preset="cam_counter")
    rig(cam).zoom(z, dolly)
    return t + 0.56


def crash(cam, t, amount=None, frames=None, dolly=0.3, power=2.0):
    """Crash zoom: accelerating push (power 2 = linear velocity ramp ~2 -> 20 %/fr), ending at full speed on
    t + frames (cut or stop there). V3 S10 f254-263 ~+120 %; V3 S4 ease-in push into the drop: amount 0.16,
    frames 9, power 3. Returns end time."""
    amount = P["crash_amount"] if amount is None else amount
    _check_amount("amount", amount)
    n = P["crash_fr"] if frames is None else frames
    A = _ls(amount)
    rig(cam).zoom(lambda tt: A * min(1.0, max(0.0, _fr(tt, t) / n)) ** power, dolly)
    return t + n * F


def dutch(cam, t, deg=8.0, snap=True, frames=None, rate=None):
    """Dutch roll. snap: reach `deg` in 2 fr (sine in-out) and hold, no spring back (V3 f84-85 +7.7 deg).
    snap=False: creep at `rate` deg/fr (0.2 default; V2 S5/S7 0.21-0.25) until `deg` is reached.
    Returns end time."""
    if snap:
        n = P["dutch_fr"] if frames is None else frames
        rig(cam).off(lambda tt: dict(roll=deg * anim.E.smooth(min(1.0, max(0.0, _fr(tt, t) / n)))))
        return t + n * F
    rate = P["dutch_rate"] if rate is None else rate
    n = abs(deg / rate)
    rig(cam).off(lambda tt: dict(roll=deg * min(1.0, max(0.0, _fr(tt, t) / n))))
    return t + n * F


def jerk(cam, t, x=0.33, y=0.0, frames=1):
    """Hard sideways jerk held (no return): content jumps by x (fraction of frame width, + = right) in
    `frames` (V3 f84: +90 px at 270 wide = 0.33 w in 1 fr, with a +7.7 deg dutch). A camera pan.
    Returns end time."""
    fov = cam.ch["fov"].sample(t)
    hfov = math.degrees(2 * math.atan(math.tan(math.radians(fov) / 2) * ASPECT))
    ang_x = math.degrees(math.atan(2 * x * math.tan(math.radians(hfov) / 2)))
    ang_y = math.degrees(math.atan(2 * y * math.tan(math.radians(fov) / 2)))
    rig(cam).off(lambda tt: (lambda s: dict(pan=ang_x * s, tilt=-ang_y * s))(
        min(1.0, max(0.0, _fr(tt, t) / frames))))
    return t + frames * F


def shake(cam, t0, t1, amp=None, vamp=None, seed=7):
    """Scream shake from t0 to t1 (V3 f86-102): a NEW random offset every 1-2 fr, |x| spread 0.2-2.4 % of
    frame width (frame-to-frame jumps 0-14 px at 270, mean ~4), +-1.1 % of height vertically, direction flips
    60 % of the time, a 15 % jitter on held frames, no roll, no decay. Lens shift, so the framing does not
    swing. Returns t1."""
    lo, hi = P["shake_x"] if amp is None else (amp * 0.1, amp)
    vamp = P["shake_y"] if vamp is None else vamp
    rnd = random.Random(seed)
    steps, n, sgn = [], 0, rnd.choice((-1, 1))
    total = _fr(t1, t0)
    while n < total:
        hold = rnd.choice((1, 1, 2))
        x, y = sgn * rnd.uniform(lo, hi), rnd.uniform(-vamp, vamp)
        steps.append((n, x, y))
        for h in range(1, hold):
            j = P["shake_jitter"] * hi
            steps.append((n + h, x + rnd.uniform(-j, j), y + rnd.uniform(-j, j) * vamp / hi))
        if rnd.random() < P["shake_flip"]:
            sgn = -sgn
        n += hold

    def o(tt):
        n = _fr(tt, t0)
        if n < 0 or n >= total:
            return {}
        cur = steps[0]
        for s in steps:
            if s[0] <= n + 1e-6:
                cur = s
        return dict(sx=cur[1], sy=cur[2])
    rig(cam).off(o)
    return t1


def handheld(cam, t0, t1=1e9, roll=1.0, period=22, bob=0.011):
    """Calm handheld float (V1 S2): roll +-1 deg sine, period 20-25 fr, with a matching vertical bob of +-1 %
    of frame height (= +-1.5 px/fr at 480 high). Returns t1."""
    def o(tt):
        if tt < t0 or tt > t1:
            return {}
        ph = 2 * math.pi * _fr(tt, t0) / period
        return dict(roll=roll * math.sin(ph), sy=bob * math.sin(ph + 1.3))
    rig(cam).off(o)
    return t1


# ====================================================================================== events

def on(S, name, fn, *args, actor=None, after=None, before=None, offset=0.0, first=False, **kw):
    """Attach a beat to recorded move events: for each S.events(name) (optionally only `actor`'s, inside
    [after, before]) call fn(camera active at that time, event time + offset, *args, **kw).
    e.g. C.on(S, "land", C.kick); C.on(S, "sit", C.punch, 0.15, style="spring"). Returns the list of end times."""
    out = []
    for e in S.events(name):
        tt = e["t"] + offset
        if actor is not None and e["actor"] != getattr(actor, "name", actor):
            continue
        if (after is not None and tt < after) or (before is not None and tt > before):
            continue
        out.append(fn(S.camera_at(tt), tt, *args, **kw))
        if first:
            break
    if not out:
        print("shots.on WARNING: no '%s' event matched" % name)
    return out


# ====================================================================================== transitions

def whip(S, t, subject, direction="auto", peak=None, ramp=None, land=None, **shot_kw):
    """Whip transition with the cut inside the fastest frame (V2 S5->S6 f306-310, 0.13 s; V2 f237-239).
    The outgoing camera accelerates over its last 3 frames (0.25, 0.70, 1.0 x `peak` frame heights/fr = 45, 125,
    180 px at 480 high), the edit lands at t, and the new shot (`shot(**shot_kw)`) shows one more landing step of
    0.33 x peak, then stops dead. No blur, no overshoot. direction: auto | up | down | left | right (the way the
    camera turns). auto = toward the new subject as seen from the old camera; tilting UP is only used when the old
    camera looks down > 20 deg (the ref case, across the road) - otherwise it sweeps sideways (no sky frames).
    Returns the new Camera."""
    peak = P["whip_peak"] if peak is None else peak
    ramp = P["whip_ramp"] if ramp is None else ramp
    land = P["whip_land"] if land is None else land
    prepare(S)
    old = S.camera_at(t - 1e-4)
    oc = old.sample(t - 1e-4)
    o_el = math.degrees(math.asin(max(-1, min(1, (oc["pos"][2] - oc["target"][2])
                                              / max(1e-6, math.dist(oc["pos"], oc["target"]))))))
    if direction == "auto":
        subs = subject if isinstance(subject, (list, tuple)) else [subject]
        u, v, depth = project(oc, points(subs[0], t)[1])
        dx, dy = (u - 0.5) * ASPECT, 0.5 - v
        if depth <= 0:
            dx, dy = 1.0, 0.0
        if abs(dy) > abs(dx) * 1.5:
            direction = "up" if dy > 0 else "down"
        else:
            direction = "right" if dx >= 0 else "left"
    if direction == "up" and o_el < 20:
        direction = "right"
        print("shots.whip: old camera looks %s (el %.0f): whipping right instead of up (no sky frames)"
              % ("up" if o_el < 0 else "level", o_el))
    key, sg = {"up": ("tilt", 1), "down": ("tilt", -1), "right": ("pan", -1), "left": ("pan", 1)}[direction]
    w_old = peak * oc["fov"]
    prof = _profile(ramp)
    ts = t - (len(ramp) + 1) * F

    def o_old(tt):
        if tt >= t or tt <= ts:
            return {}
        return {key: sg * w_old * sum(ramp) * prof(_fr(tt, ts))}
    rig(old).off(o_old)
    cam = shot(S, t, subject, **shot_kw)
    w_new = peak * cam.sample(t)["fov"]
    lprof = _profile(land)

    def o_new(tt):
        n = _fr(tt, t)
        if n >= len(land):
            return {}
        return {key: -sg * w_new * sum(land) * (1 - lprof(max(0.0, n)))}
    rig(cam).off(o_new)
    cam.info["whip"] = direction
    return cam


def _orbit_of(pos, target):
    d = [pos[i] - target[i] for i in range(3)]
    dist = math.sqrt(sum(x * x for x in d)) or 1e-6
    el = math.degrees(math.asin(max(-1, min(1, d[2] / dist))))
    az = math.degrees(math.atan2(-d[0], d[1]))
    return dist, az, el


def fly(S, t, from_actor, to_actor, frames=None, side=None, **shot_kw):
    """Fly-through from the current camera to a framing on `to_actor` (V2 f158-169), one continuous camera:
      approach  4 fr (+1 per 4 studs over 14): straight line, arc-length, from the current camera to just BEHIND
                the arrival head (fly_r 1.7 + 0.3 up), velocity .10 .30 .35 .25; aim eases onto the head; lens -> 60
      wrap      5 fr: horizontal orbit around the arrival head at r 1.7, constant 27 deg/fr (135 deg), el 0 -> 10,
                aim LOCKED on the head, roll 0: hair fills the frame while the background slides
      release   the remaining az + dolly out to the arrival framing, geometric x0.5/fr (70 % in 2 fr), then the
                arrival shot's drift carries on (no overshoot)
    Face reveal ~fr 9; swap the speaker caption at t + 7 fr (`cam.info["caption_t"]`, head fills the frame).
    side: "left"/"right" = which way round; default = the shorter way from the departure side.
    from_actor: the departure subject (its side picks the default wrap direction). shot_kw = arrival framing
    (size, height, az, move, drift ...; amount defaults to 0). Returns the new Camera."""
    prepare(S)
    oc = S.camera_at(t - 1e-4).sample(t - 1e-4)
    for k in ("amount", "orbit", "pan", "tilt"):
        shot_kw.setdefault(k, 0.0)
    P0 = oc["pos"]
    H = to_actor.bounds(t)["head"]
    # arrival framing (computed at t; the arrival shot itself starts its drift after the fly)
    v_end = frame(S, to_actor, t, **{k: shot_kw[k] for k in ("size", "height", "az", "fov", "side", "el",
                                                             "face_y", "backing", "world_az", "top_y")
                                                    if k in shot_kw})
    az_arr = v_end["az"]
    # wrap: start on the side the camera comes FROM (so the straight approach never crosses a body), orbit
    # toward the arrival az by up to fly_wrap_deg (leaving ~45 deg for the release)
    a_from = math.degrees(math.atan2(-(P0[0] - H[0]), P0[1] - H[1]))
    dd = (a_from - az_arr + 540) % 360 - 180
    if side is not None and abs(dd) > 150:
        dd = abs(dd) * (1 if side == "left" else -1)
    sg = 1 if dd >= 0 else -1
    az_w0 = az_arr + dd
    wrap = min(P["fly_wrap_deg"], max(0.0, abs(dd) - 45.0))
    az_w1 = az_w0 - sg * wrap
    el0, el1 = P["fly_wrap_el"]
    r = P["fly_r"]
    B = tuple(H[i] + r * _u(az_w0, el0)[i] for i in range(3))
    B = (B[0], B[1], B[2] + P["fly_lift"])
    L = math.dist(P0, B)
    n_ap = len(P["fly_approach"]) + max(0, math.ceil((L - P["fly_max_len"]) / 4.0))
    if n_ap > len(P["fly_approach"]):
        print("shots.fly: approach %.1f studs > %.0f: %d approach frames (start the fly from a medium)"
              % (L, P["fly_max_len"], n_ap))
    ap = _profile(P["fly_approach"])
    sap = len(P["fly_approach"]) / float(n_ap)
    n_w = P["fly_wrap_fr"]
    rel = P["fly_release"]
    n_rel = P["fly_settle_fr"]
    t_w, t_r = t + n_ap * F, t + (n_ap + n_w) * F
    t1 = t_r + n_rel * F
    shot_kw2 = dict(shot_kw)
    cam = shot(S, t, to_actor, start=t_r, **shot_kw2)
    end = dict((k, cam.ch[k].sample(t1)) for k in cam.NAMES)
    L0 = oc["target"]
    fov_w = P["fly_fov"]
    keys = []
    for i in range(int(n_ap * 2) + 1):                  # approach
        n = i / 2.0
        s = ap(n * sap)
        pos = tuple(P0[j] + (B[j] - P0[j]) * s for j in range(3))
        sl = anim.E.smooth(min(1.0, n / n_ap))
        tg = tuple(L0[j] + (H[j] - L0[j]) * sl for j in range(3))
        keys.append((t + n * F, pos, tg, oc["fov"] + (fov_w - oc["fov"]) * sl, oc["roll"] * (1 - sl),
                     oc["sx"] * (1 - sl), oc["sy"] * (1 - sl)))
    for i in range(1, n_w * 2 + 1):                     # wrap (constant az rate, aim locked)
        n = i / 2.0
        a = az_w0 - sg * wrap * n / n_w
        e = el0 + (el1 - el0) * n / n_w
        u = _u(a, e)
        pos = (H[0] + r * u[0], H[1] + r * u[1], H[2] + P["fly_lift"] * (1 - n / n_w) + r * u[2])
        keys.append((t_w + n * F, pos, H, fov_w, 0.0, 0.0, 0.0))
    a_rel0 = az_w1
    d_az = (az_arr - a_rel0 + 540) % 360 - 180
    for i in range(1, n_rel * 2 + 1):                   # release + settle (geometric)
        n = i / 2.0
        q = 1 - rel ** n if i < n_rel * 2 else 1.0
        a = a_rel0 + d_az * q
        e = el1 + (end["el"] - el1) * q
        dist = r + (end["dist"] - r) * q
        tg = (H[0] + (end["tx"] - H[0]) * q, H[1] + (end["ty"] - H[1]) * q, H[2] + (end["tz"] - H[2]) * q)
        u = _u(a, e)
        pos = tuple(tg[j] + dist * u[j] for j in range(3))
        keys.append((t_r + n * F, pos, tg, fov_w + (end["fov"] - fov_w) * q, 0.0, end["sx"] * q, end["sy"] * q))
    prev_az = None
    for tt, pos, tg, fv, rl, sx, sy in keys:
        dist, az, el = _orbit_of(pos, tg)
        if prev_az is not None:
            az = prev_az + ((az - prev_az + 180) % 360 - 180)
        prev_az = az
        cam.key(tt, "linear", tx=tg[0], ty=tg[1], tz=tg[2], dist=dist, az=az, el=el, fov=fv, roll=rl, sx=sx, sy=sy)
    cam.info.update(kind="fly", caption_t=t + 7 * F, reveal_t=t + (n_ap + n_w) * F, end_t=t1)
    return cam


# ====================================================================================== checks

def _check_clear(S, cam, t):
    """Warn when the camera sits inside a box prop."""
    pos = cam.sample(t)["pos"]
    for p in S.props:
        if p.get("kind", "box") != "box" or "size" not in p:
            continue
        (x, y, z), (sx, sy, sz) = p["pos"], p["size"]
        if abs(pos[0] - x) < sx / 2 + 0.5 and abs(pos[1] - y) < sy / 2 + 0.5 and z - 0.5 < pos[2] < z + sz + 0.5:
            print("shots.py WARNING: camera at t=%.2f is inside prop at %s" % (t, (x, y)))


def _sky(S, c, nx=9, ny=16):
    """Fraction of the frame that sees open sky (rays above the horizon with no box prop hit)."""
    f, r, up = _basis(c["pos"], c["target"], c["roll"])
    th = math.tan(math.radians(c["fov"]) / 2)
    sky = 0
    boxes = [p for p in S.props if "size" in p]
    for i in range(nx):
        for j in range(ny):
            xh = ((i + 0.5) / nx - 0.5) * ASPECT + c["sx"]
            yh = (0.5 - (j + 0.5) / ny) + c["sy"]
            d = tuple(f[k] + 2 * th * (xh * r[k] + yh * up[k]) for k in range(3))
            if d[2] <= 0:
                continue
            hit = False
            for p in boxes:
                (x, y, z), (sx, sy, sz) = p["pos"], p["size"]
                lo = (x - sx / 2, y - sy / 2, z)
                hi = (x + sx / 2, y + sy / 2, z + sz)
                t0, t1 = 0.0, 1e9
                for k in range(3):
                    if abs(d[k]) < 1e-9:
                        if not lo[k] <= c["pos"][k] <= hi[k]:
                            t0, t1 = 1, 0
                        continue
                    a, b = (lo[k] - c["pos"][k]) / d[k], (hi[k] - c["pos"][k]) / d[k]
                    t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
                if t0 <= t1:
                    hit = True
                    break
            sky += not hit
    return sky / float(nx * ny)


def check(S, fps=30, verbose=True):
    """Pre-render framing check over every frame: head top in the caption band (15-28 % from the top) or above
    it, subjects out of frame, no subject in frame, camera turning > 40 deg/fr inside a shot, > 50 % open sky,
    requested foreground (fg/ots) missing or > 60 % of the frame. Prints one line per run of frames
    ("f45-60 red head top 19-22 %") and returns the list of (kind, f0, f1, text). Also returns per-shot head-top
    stats in check.stats."""
    prepare(S)
    n = int(round(S.duration * fps))
    runs, stats = {}, {}
    prev = None
    lo_b, hi_b = P["caption_band"]
    for i in range(n):
        t = i / float(fps)
        cam = S.camera_at(t)
        c = cam.sample(t)
        info = getattr(cam, "info", {}) or {}
        subs = info.get("subjects") or [a for a in S.actors if a.visible_at(t)]
        key_shot = id(cam)
        st = stats.setdefault(key_shot, dict(f0=i + 1, kind=info.get("kind", "?"), tops=[], names=[
            s.name for s in subs]))
        inframe = 0
        for a in subs:
            if not a.visible_at(t):
                continue
            b = a.bounds(t)
            hu, hv, hd = project(c, b["head"])
            tu, tv, _ = project(c, (b["head"][0], b["head"][1], b["top"]))
            if hd > 0 and 0 <= hu <= 1 and 0 <= hv <= 1:
                inframe += 1
                st["tops"].append(tv)
                if tv < hi_b:
                    runs.setdefault(("band", a.name), []).append((i + 1, tv))
            else:
                runs.setdefault(("out", a.name), []).append((i + 1, hv))
        if subs and not inframe:
            runs.setdefault(("empty", ""), []).append((i + 1, 0))
        f, _, _ = _basis(c["pos"], c["target"])
        if prev is not None and prev[0] is cam:
            ang = math.degrees(math.acos(max(-1, min(1, _dot(f, prev[1])))))
            if ang > P["max_turn"]:
                runs.setdefault(("turn", ""), []).append((i + 1, ang))
        prev = (cam, f)
        if i % 3 == 0:
            sk = _sky(S, c)
            if sk > P["max_sky"]:
                runs.setdefault(("sky", ""), []).append((i + 1, sk))
        fg = info.get("fg")
        if fg is not None and _is_actor(fg):
            pts, _ = points(fg, t)
            pr = [project(c, p) for p in pts]
            pr = [p for p in pr if p[2] > 0]
            if pr:
                u0, u1 = max(0, min(p[0] for p in pr)), min(1, max(p[0] for p in pr))
                v0, v1 = max(0, min(p[1] for p in pr)), min(1, max(p[1] for p in pr))
                cov = max(0, u1 - u0) * max(0, v1 - v0)
            else:
                cov = 0
            if cov < 0.12 or cov > 0.6:
                runs.setdefault(("fg", fg.name), []).append((i + 1, cov))
    out = []
    names = dict(band="head top in/above the caption band", out="out of frame", empty="no subject in frame",
                 turn="camera turns > %d deg/fr" % P["max_turn"], sky="open sky > %d %%" % (P["max_sky"] * 100),
                 fg="foreground coverage outside 12-60 %")
    for (kind, who), lst in runs.items():
        seg = [lst[0]]
        for fr in lst[1:] + [(None, None)]:
            if fr[0] is not None and fr[0] - seg[-1][0] <= (3 if kind == "sky" else 1):
                seg.append(fr)
                continue
            vals = [v for _, v in seg]
            fmt = "%.0f-%.0f %%" % (100 * min(vals), 100 * max(vals)) if kind in ("band", "sky", "fg") else (
                "%.0f deg/fr" % max(vals) if kind == "turn" else "")
            out.append((kind, seg[0][0], seg[-1][0], "f%d-%d %s %s %s" % (seg[0][0], seg[-1][0], who,
                                                                       names[kind], fmt)))
            if fr[0] is not None:
                seg = [fr]
    out.sort(key=lambda x: x[1])
    if verbose:
        for o in out:
            print("check:", o[3])
        for st in sorted(stats.values(), key=lambda s: s["f0"]):
            if st["tops"]:
                tp = sorted(st["tops"])
                print("check: shot f%d %-5s %-12s head top %2.0f-%2.0f %% (median %2.0f)" % (
                    st["f0"], st["kind"], ",".join(st["names"]), 100 * tp[0], 100 * tp[-1], 100 * tp[len(tp) // 2]))
    check.stats = stats
    return out
