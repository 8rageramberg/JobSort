"""One read-only IMAP login: print how many FINN alerts arrived today. Nothing personal."""

import sys

from jobbsorterer.config import Settings
from jobbsorterer.sources.finn_email import FinnEmailError, FinnEmailSource


def main() -> int:
    s = Settings()
    pw = s.gmail_app_password.get_secret_value() if s.gmail_app_password else None
    user = s.user_email.get_secret_value() if s.user_email else None
    try:
        n = FinnEmailSource(user, pw, since_days=1).count_alerts()
    except FinnEmailError as e:
        print(f"live check FAILED: {e}")
        return 1
    print(f"live login OK; FINN alerts today: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
