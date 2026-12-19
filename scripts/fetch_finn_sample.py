"""Fetch ONE recent FINN alert read-only and save it raw to data/scratch/ (gitignored).

Why: the parser fixture must come from a real email. Errors: exits 1 when credentials are
missing or no alert is found. Prints no personal data. Delete the raw file after scrubbing.
"""

import contextlib
import imaplib
import sys
from pathlib import Path

from jobbsorterer.config import Settings

OUT = Path("data/scratch/finn_alert_raw.eml")


def main() -> int:
    s = Settings()
    if s.user_email is None or s.gmail_app_password is None:
        print("missing JOBBSORTERER_USER_EMAIL / JOBBSORTERER_GMAIL_APP_PASSWORD in .env")
        return 1
    conn = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    try:
        conn.login(s.user_email.get_secret_value(), s.gmail_app_password.get_secret_value())
        conn.select("INBOX", readonly=True)
        _, data = conn.search(None, "FROM", '"finn.no"')
        ids = data[0].split()
        if not ids:
            print("no FINN alert found")
            return 1
        _, msg = conn.fetch(ids[-1], "(BODY.PEEK[])")
        raw = msg[0][1]  # type: ignore[index]
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_bytes(raw)  # type: ignore[arg-type]
        print(f"saved 1 of {len(ids)} FINN messages to {OUT}")
        return 0
    finally:
        with contextlib.suppress(imaplib.IMAP4.error):
            conn.logout()


if __name__ == "__main__":
    sys.exit(main())
