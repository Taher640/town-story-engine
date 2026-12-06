"""Choose Eevee when a real Metal render is available; otherwise use portable Cycles CPU."""
import importlib.util
import os
import subprocess
import sys


def choose_render_engine(root):
    """Respect an explicit override, and probe EEVEE before relying on Metal on macOS."""
    override = os.environ.get("CHROMA_RENDER_ENGINE", "").strip().lower()
    if override:
        return override
    if sys.platform != "darwin":
        return "eevee"

    settings_path = os.path.join(root, "settings.py")
    spec = importlib.util.spec_from_file_location("chroma_render_settings", settings_path)
    settings = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(settings)
    blender = settings.blender_exe()
    probe = os.path.join(root, "bounce", "render", "metal_probe.py")
    try:
        result = subprocess.run(
            [blender, "-b", "--python", probe],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "cycles_cpu"
    if result.returncode == 0 and "METAL_PROBE_OK" in result.stdout:
        return "eevee"
    return "cycles_cpu"
