"""Opens a repo file at a line in the editor installed on this Mac."""

import subprocess
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote

APP_FOLDERS = [Path("/Applications"), Path.home() / "Applications"]
JETBRAINS = ["WebStorm", "IntelliJ IDEA", "IntelliJ IDEA CE", "Android Studio"]
URL_EDITORS = {"Visual Studio Code": "vscode", "Cursor": "cursor"}


def _installed(app: str) -> Optional[Path]:
    return next((f / f"{app}.app" for f in APP_FOLDERS if (f / f"{app}.app").exists()), None)


def editor_command(platform: str, path: Path, line: int) -> List[str]:
    if platform == "ios" and _installed("Xcode"):
        return ["xed", "--line", str(line), str(path)]
    names = ["Android Studio"] if platform == "android" else []
    for app in names + list(URL_EDITORS) + JETBRAINS:
        found = _installed(app)
        if not found:
            continue
        if app in URL_EDITORS:
            return ["open", f"{URL_EDITORS[app]}://file{quote(str(path))}:{line}"]
        return ["open", "-na", str(found), "--args", "--line", str(line), str(path)]
    return ["open", "-t", str(path)]  # the default text editor; it cannot jump to a line


def open_in_editor(platform: str, path: Path, line: int) -> bool:
    try:
        return subprocess.run(editor_command(platform, path, line), capture_output=True, timeout=20, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
