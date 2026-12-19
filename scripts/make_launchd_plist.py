"""Fill in the launchd template with this machine's paths and print the install commands.

Writes ``data/com.jobbsorterer.daily.plist`` (gitignored). It does NOT install anything:
you run the printed commands yourself. The plist never contains secrets; credentials stay in
``.env``, which the job reads from the repo folder. ``ANTHROPIC_API_KEY`` must never be added.
"""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "deploy" / "com.jobbsorterer.daily.plist.template"
OUT = ROOT / "data" / "com.jobbsorterer.daily.plist"


def main() -> int:
    uv, claude = shutil.which("uv"), shutil.which("claude")
    if not uv or not claude:
        print("need `uv` and `claude` on PATH")
        return 1
    path = ":".join(dict.fromkeys([str(Path(uv).parent), str(Path(claude).parent),
                                   "/usr/local/bin", "/usr/bin", "/bin"]))  # fmt: skip
    text = TEMPLATE.read_text().replace("@UV@", uv).replace("@REPO@", str(ROOT))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    (ROOT / "data" / "logs").mkdir(parents=True, exist_ok=True)
    OUT.write_text(text.replace("@PATH@", path))
    print(f"wrote {OUT}\nInstall (run yourself):")
    print(f"  cp {OUT} ~/Library/LaunchAgents/")
    print("  launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jobbsorterer.daily.plist")
    print("Test now:  launchctl kickstart -k gui/$(id -u)/com.jobbsorterer.daily")
    print("Remove:    launchctl bootout gui/$(id -u)/com.jobbsorterer.daily")
    return 0


if __name__ == "__main__":
    sys.exit(main())
