"""scripts/install_sunday_run.sh: what it would install (PRD v2 §6)."""

import os
import plistlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_the_mac_runs_it_on_sundays_at_06_23():
    script = ROOT / "scripts" / "install_sunday_run.sh"
    env = os.environ | {"UV": "/opt/uv & co/uv", "HOME": "/Users/some one"}
    done = subprocess.run(
        ["bash", str(script), "--print"], env=env, capture_output=True, check=True
    )
    plist = plistlib.loads(done.stdout)
    assert plist["StartCalendarInterval"] == {"Weekday": 0, "Hour": 6, "Minute": 23}
    assert plist["ProgramArguments"] == [
        *("/usr/bin/caffeinate", "-i"),  # on battery the Mac would sleep in the middle of it
        *("/opt/uv & co/uv", "run", "--no-dev", "career-watch", "--patient"),
    ]
    assert plist["WorkingDirectory"] == str(ROOT)
    assert plist["StandardErrorPath"] == "/Users/some one/Library/Logs/career-watch.log"
    assert "RunAtLoad" not in plist and "KeepAlive" not in plist  # nothing runs by installing it
