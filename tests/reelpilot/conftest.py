import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


@pytest.fixture
def talking_video(tmp_path: Path) -> Path:
    """6s landscape clip: tone 0-1.5s, silence 1.5-3.5s, tone 3.5-6s."""
    path = tmp_path / "talk.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30:duration=6",
        "-f", "lavfi", "-i",
        "aevalsrc='if(between(t,1.5,3.5),0,0.5*sin(2*PI*440*t))':s=48000:d=6",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path),
    ], check=True)
    return path
