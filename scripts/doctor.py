"""Verify the subscription path works: `claude -p` must reply exactly OK."""

import subprocess
import sys


def main() -> int:
    result = subprocess.run(
        ["claude", "-p", "Reply only: OK"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    reply = result.stdout.strip()
    if result.returncode != 0 or reply != "OK":
        print(f"doctor: FAIL (exit {result.returncode}, reply {reply!r})", file=sys.stderr)
        return 1
    print("doctor: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
