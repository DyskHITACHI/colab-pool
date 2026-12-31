"""Headless Blender Cycles GPU render pipeline on Google Colab via colab-pool."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BLENDER_VER = os.environ.get("BLENDER_COLAB_VERSION", "4.4.0")

REMOTE_TEMPLATE = r'''
import subprocess, urllib.request, tarfile, pathlib

BLENDER_VER = {blender_ver!r}
BLEND_REMOTE = {blend_remote!r}
OUT_REMOTE = {out_remote!r}
FRAME = {frame!r}
START = {start!r}
END = {end!r}
SAMPLES = {samples!r}

bdir = pathlib.Path(f"/content/blender-{{BLENDER_VER}}-linux-x64")
bexe = bdir / "blender"
if not bexe.exists():
    series = BLENDER_VER.rsplit(".", 1)[0]
    url = f"https://download.blender.org/release/Blender{{series}}/blender-{{BLENDER_VER}}-linux-x64.tar.xz"
    tb = pathlib.Path("/content/blender.tar.xz")
    print(f"[blender-colab] Downloading {{url}}...")
    urllib.request.urlretrieve(url, tb)
    print("[blender-colab] Extracting Blender...")
    with tarfile.open(tb, "r:xz") as tf:
        tf.extractall("/content")
    tb.unlink(missing_ok=True)

cfg_py = pathlib.Path("/content/enable_gpu.py")
cfg_py.write_text(f"""
import bpy
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
prefs = bpy.context.preferences.addons['cycles'].preferences
prefs.compute_device_type = 'CUDA'
prefs.get_devices()
for d in prefs.devices:
    d.use = (d.type != 'CPU')
scene.cycles.device = 'GPU'
if {{SAMPLES!r}} is not None:
    scene.cycles.samples = {{SAMPLES!r}}
print('[blender-colab] Enabled devices:', [(d.name, d.type, d.use) for d in prefs.devices])
""".format(SAMPLES=SAMPLES))

cmd = [str(bexe), "-b", BLEND_REMOTE, "-P", str(cfg_py), "-o", OUT_REMOTE]
if START is not None and END is not None:
    cmd += ["-s", str(START), "-e", str(END), "-a"]
else:
    cmd += ["-f", str(FRAME if FRAME is not None else 1)]

print("[blender-colab] Running:", " ".join(cmd))
subprocess.run(cmd, check=True)
print("[blender-colab] Render complete.")
'''


def main() -> int:
    ap = argparse.ArgumentParser(description="Render a .blend file on Google Colab GPU via colab-pool")
    ap.add_argument("blend", help="Path to local .blend file")
    ap.add_argument("--gpu", default="T4", help="Colab GPU (default: T4; e.g. T4, L4, A100, G4)")
    ap.add_argument("--frame", type=int, default=1, help="Single frame to render (default: 1)")
    ap.add_argument("--start", type=int, default=None, help="Animation start frame")
    ap.add_argument("--end", type=int, default=None, help="Animation end frame")
    ap.add_argument("--samples", type=int, default=None, help="Override Cycles samples")
    ap.add_argument("--out-dir", default="./renders", help="Output directory for downloaded PNGs")
    ap.add_argument("--session", "-s", default="blender-render", help="Colab session name")
    args = ap.parse_args()

    blend_path = Path(args.blend).expanduser().resolve()
    if not blend_path.is_file():
        print(f"[blender-colab] File not found: {blend_path}", file=sys.stderr)
        return 2

    pool_bin = os.environ.get("COLAB_POOL_BIN") or shutil.which("colab-pool") or "colab-pool"
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = blend_path.stem
    is_anim = args.start is not None and args.end is not None
    out_remote = f"/content/{stem}_####" if is_anim else f"/content/{stem}_f{args.frame}.png"
    blend_remote = f"/content/{blend_path.name}"

    with tempfile.TemporaryDirectory(prefix="bcolab_") as td:
        driver = Path(td) / "render_driver.py"
        driver.write_text(
            REMOTE_TEMPLATE.format(
                blender_ver=BLENDER_VER,
                blend_remote=blend_remote,
                out_remote=out_remote,
                frame=args.frame,
                start=args.start,
                end=args.end,
                samples=args.samples,
            ),
            encoding="utf-8",
        )

        rc = subprocess.run([pool_bin, "run", "new", "-s", args.session, "--gpu", args.gpu]).returncode
        if rc != 0:
            return rc

        try:
            subprocess.run([pool_bin, "run", "upload", "-s", args.session, str(blend_path), blend_remote], check=True)
            subprocess.run([pool_bin, "run", "exec", "-s", args.session, "-f", str(driver)], check=True)
            if not is_anim:
                local_out = out_dir / f"{stem}_f{args.frame}.png"
                subprocess.run([pool_bin, "run", "download", "-s", args.session, out_remote, str(local_out)], check=True)
                print(f"[blender-colab] Saved render to: {local_out}")
            else:
                print(f"[blender-colab] Animation frames rendered to {out_remote} on VM '{args.session}'.")
        finally:
            subprocess.run([pool_bin, "run", "stop", "-s", args.session], check=False)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
