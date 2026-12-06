"""Render a segmented story clip end to end.

    python bounce/tools/story_render.py <clip_dir> [--res 540x960] [--samples 12] [--quality preview|final]
                                        [--segs 0,3,5] [--only-post]

<clip_dir>/story.py defines SEGMENTS and build(index); timings.json holds word times; audio/vo.wav the voice.
Steps: each segment -> run.py (frames in <clip>/segs/<i>/frames) -> joined into <clip>/frames (absolute numbering)
-> word captions (1-2 words, just below the middle) -> sfx.json from the segments' "sfx" effects + impacts
-> audio mix (audio_tools/mix.py) -> <clip>/out.mp4.
"""
import argparse
import glob
import importlib.util
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.dirname(HERE)
ROOT = os.path.dirname(B)
sys.path.insert(0, HERE)
import post  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("clip")
ap.add_argument("--res", default="540x960")
ap.add_argument("--samples", type=int, default=12)
ap.add_argument("--quality", default=None)
ap.add_argument("--segs", default=None)
ap.add_argument("--only-post", action="store_true")
ap.add_argument("--force", action="store_true", help="render even when the staging audit finds problems")
ap.add_argument("--ambience", action="store_true", help="add per-set ambience beds (off by default: user 2026-11-18)")
ap.add_argument("--jobs", type=int, default=3, help="segments rendered at the same time")
ap.add_argument("--grade", default="vivid", help="colour grade preset from grade.py, or none")
ap.add_argument("--music-db", default="21", help="music bed level under the voice, dB")
args = ap.parse_args()
clip = os.path.abspath(args.clip)

import preflight  # noqa: E402

if not args.force and not preflight.gate(clip, "the render"):
    sys.exit(2)

from render_backend import choose_render_engine  # noqa: E402
render_engine = choose_render_engine(ROOT)
os.environ["CHROMA_RENDER_ENGINE"] = render_engine
print("render engine:", render_engine)

spec = importlib.util.spec_from_file_location("story", os.path.join(clip, "story.py"))
story = importlib.util.module_from_spec(spec)
spec.loader.exec_module(story)
FPS = story.FPS
segs = list(range(len(story.SEGMENTS))) if not args.segs else [int(s) for s in args.segs.split(",")]

# ------------------------------------------------------------------ 1. render segments
if not args.only_post:
    from concurrent.futures import ThreadPoolExecutor

    def render_seg(i):
        out = os.path.join(clip, "segs", str(i))
        cmd = [sys.executable, os.path.join(B, "run.py"), os.path.join(clip, "story.py"), "--fps", str(FPS),
               "--res", args.res, "--samples", str(args.samples), "--sheet-only", "--out", out]
        if args.quality:
            cmd += ["--quality", args.quality]
        env = dict(os.environ, SEG=str(i))
        r = subprocess.run(cmd, env=env, capture_output=True, text=True)
        ok = "done ->" in r.stdout
        print("segment %d %s %s" % (i, story.SEGMENTS[i][0], "ok" if ok else "FAILED"), flush=True)
        if not ok:
            print(r.stdout[-2000:], r.stderr[-2000:], flush=True)
        return ok

    with ThreadPoolExecutor(max(1, args.jobs)) as ex:
        results = list(ex.map(render_seg, segs))
    if not all(results):
        sys.exit(1)

# ------------------------------------------------------------------ 2. join frames
fdir = os.path.join(clip, "frames")
os.makedirs(fdir, exist_ok=True)
for f in glob.glob(os.path.join(fdir, "*.png")):
    os.remove(f)
import foley  # noqa: E402
sfx, pairs, amb = [], [], []
prev_set = None
for i, (name, t0, t1, set_name, fn) in enumerate(story.SEGMENTS):
    f0, f1 = story.frames_of(t0, t1)
    src = sorted(glob.glob(os.path.join(clip, "segs", str(i), "frames", "*.png")))
    if len(src) != f1 - f0:
        print("segment %d has %d frames, expected %d: refusing to make a video with missing/extra frames"
              % (i, len(src), f1 - f0))
        sys.exit(1)
    for k, s in enumerate(src[: f1 - f0]):
        pairs.append((s, os.path.join(fdir, "%04d.png" % (f0 + k + 1))))
    bake = json.load(open(os.path.join(clip, "segs", str(i), "bake.json")))
    base = f0 / FPS
    fx, bed = foley.segment(bake, base, set_name, prev_set)
    sfx += fx
    if bed and args.ambience:          # ambience beds read as hiss/noise to the user: off unless asked for
        amb.append(bed)
    prev_set = set_name
    for e in bake.get("effects", []):
        if e["kind"] == "sfx":
            sfx.append([round(base + e["t"], 3), e["name"], e.get("gain", 1.0), e.get("dur")])
if args.grade != "none":
    import grade
    grade.grade_files(pairs, args.grade)
else:
    for s, d in pairs:
        shutil.copyfile(s, d)
sfx.sort(key=lambda e: e[0])
json.dump(sfx, open(os.path.join(clip, "sfx.json"), "w"))
json.dump(amb, open(os.path.join(clip, "amb.json"), "w"))

# ------------------------------------------------------------------ 3. word captions (one word at a time, lowercase)
tm = json.load(open(os.path.join(clip, "timings.json")))

frames = sorted(glob.glob(os.path.join(fdir, "*.png")))
if not frames:
    print("no frames were rendered: refusing to make an empty video")
    sys.exit(1)
video_seconds = len(frames) / float(FPS)          # the picture is the clock: frame counts are exact
words, times = tm["words"], tm["times"]

cp = os.path.join(clip, "captions.json")

if os.path.exists(cp):
    c = json.load(open(cp, encoding="utf8"))
    words, times = c["words"], c["times"]

# Group aligned words into readable dialogue phrases.
caps = []
phrase = []
phrase_start = None

for k, w in enumerate(words):
    token = str(w).strip()
    if not token:
        continue

    if not phrase:
        phrase_start = times[k][0]

    phrase.append(token)

    next_start = times[k + 1][0] if k + 1 < len(words) else video_seconds
    sentence_end = token[-1] in ".!?"
    phrase_too_long = next_start - phrase_start >= 2.8
    phrase_full = len(phrase) >= 7

    if sentence_end or phrase_too_long or phrase_full or k == len(words) - 1:
        text = " ".join(phrase)
        caps.append([phrase_start, next_start, text, "word"])
        phrase = []
        phrase_start = None

data = dict(fps=FPS, captions=caps, effects=[])

post.captions(fdir, data)

# ------------------------------------------------------------------ 4. audio + encode
# The mix runs to the exact frame-derived length. Never use timings.json["duration"] here: it comes from the voice
# and can be several frames longer/shorter than the joined picture.
subprocess.run([sys.executable, os.path.join(ROOT, "audio_tools", "mix.py"), "%.6f" % video_seconds], cwd=clip,
               check=True, env=dict(os.environ, MUSIC_DB=args.music_db))
post.sheet(fdir, clip, FPS, per=FPS * 3, cols=8, w=120)
silent = os.path.join(clip, "silent.mp4")
post.encode(fdir, silent, FPS)
out = os.path.join(clip, "out.mp4")
# No -shortest: it silently drops the last frame(s) when the audio is a hair shorter. Both streams must be whole.
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", silent, "-i", os.path.join(clip, "audio", "final_audio.wav"),
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", out], check=True)


def probe(path, stream):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", stream, "-count_frames",
                        "-show_entries", "stream=nb_read_frames,duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    fields = (r.stdout.strip().splitlines() or [""])[0].split(",")
    try:
        return int(fields[0]), float(fields[1])
    except (ValueError, IndexError):
        return None, None


nframes, _ = probe(out, "v:0")
asecs, _ = None, None
r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration",
                    "-of", "csv=p=0", out], capture_output=True, text=True)
try:
    asecs = float(r.stdout.strip())
except ValueError:
    pass
if nframes is not None and nframes != len(frames):
    print("video has %d frames, expected %d: refusing to call this finished" % (nframes, len(frames)))
    sys.exit(1)
if asecs is not None and abs(asecs - video_seconds) > 0.05:
    print("audio is %.3fs but the picture is %.3fs: sound and picture would drift apart"
          % (asecs, video_seconds))
    sys.exit(1)
print("picture %d frames / %.3fs, audio %.3fs" % (len(frames), video_seconds, asecs or -1))
print("done ->", out)
