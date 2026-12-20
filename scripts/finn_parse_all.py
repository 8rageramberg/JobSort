"""Gate check: parse ALL FINN alerts in the mailbox read-only and print parse rate per alert.

Nothing is saved; no ad titles or addresses are printed. Exit 0 only when at least 10 alerts
exist and every one parses at 100 %.
"""

import sys

from jobbsorterer.config import Settings
from jobbsorterer.sources.finn_email import FinnEmailError, FinnEmailSource

GATE_ALERTS = 10


def main() -> int:
    s = Settings()
    pw = s.gmail_app_password.get_secret_value() if s.gmail_app_password else None
    user = s.user_email.get_secret_value() if s.user_email else None
    try:
        alerts = FinnEmailSource(user, pw).all_alerts()
    except FinnEmailError as e:
        print(f"FAILED: {e}")
        return 1
    print(
        f"{'sent':<32} {'search':<30} {'part':<10} {'parsed/listed':>13} {'N':>5} "
        f"{'rate':>5} {'titles':>6}"
    )
    for a in alerts:
        n = "?" if a.total_hits is None else str(a.total_hits)
        flag = " TRUNCATED" if a.report.truncated else ""
        print(
            f"{(a.sent_at or '?'):<32} {(a.search_name or '?'):<30} {a.mime_part:<10} "
            f"{len(a.refs):>6}/{a.expected:<6} {n:>5} {a.parse_rate:>5.0%} "
            f"{a.title_rate:>6.0%}{flag}"
        )
    perfect = sum(1 for a in alerts if a.expected > 0 and a.parse_rate == 1.0)
    entries = sum(a.expected for a in alerts)
    titled = sum(a.html_titles for a in alerts)
    print(f"\nalerts: {len(alerts)}, parsed at 100%: {perfect}")
    print(
        f"HTML job-title parse rate: {titled}/{entries} = {titled / entries if entries else 1:.0%}"
    )
    ok = len(alerts) >= GATE_ALERTS and perfect == len(alerts)
    print("gate (10 alerts at 100%):", "MET" if ok else "PENDING")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
