"""Entry point of the daily run: ``python -m jobbsorterer.run`` (launchd calls this).

Wires real implementations from ``.env`` and runs ``DailyRun`` once. launchd triggers it
hourly and at login; ``skip_reason`` makes every trigger after the first success a no-op.
Prints one summary line without personal data. Exit codes: 0 ok, 1 run had problems or
nothing could be delivered, 2 configuration error (missing credentials, profile or notifier).
"""

import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from jobbsorterer.config import Settings
from jobbsorterer.domain.interfaces import Notifier, Source
from jobbsorterer.filter.rules import RuleFilter, load_filter_config
from jobbsorterer.http.policy_client import PolicyHttpClient, build_user_agent, can_connect
from jobbsorterer.logging_setup import configure_logging
from jobbsorterer.mail.service import ImportantMail
from jobbsorterer.mail.triage import MailTriage
from jobbsorterer.mail.watch import MailWatch, load_mail_config, own_addresses
from jobbsorterer.notify.digest_email import DigestEmailPublisher
from jobbsorterer.notify.ntfy import NtfyNotifier
from jobbsorterer.notify.smtp_mailer import SmtpMailer
from jobbsorterer.pipeline import OSLO, DailyRun, RunRepository, skip_reason
from jobbsorterer.resolve.chain import ResolverChain, refresh_nav_index
from jobbsorterer.resolve.matching import Candidate
from jobbsorterer.resolve.nav_detail import NavDetailResolver
from jobbsorterer.resolve.nav_wiring import build_nav, nav_lock
from jobbsorterer.resolve.text_cache import TextCache
from jobbsorterer.scoring.claude_code import ClaudeCodeScorer
from jobbsorterer.scoring.prompt import load_system_prompt
from jobbsorterer.scoring.runner import ClaudeCliRunner
from jobbsorterer.sources.finn_email import FinnEmailSource
from jobbsorterer.storage.sqlite_repository import SqliteRepository

PROMPT_VERSION = "v001"


# What the run needs: the mailbox, Claude (for `claude -p`) and the push server.
NETWORK_TARGETS = (("imap.gmail.com", 993), ("api.anthropic.com", 443), ("ntfy.sh", 443))


def network_ready(
    targets: tuple[tuple[str, int], ...] = NETWORK_TARGETS,
    wait_s: float = 600.0,
    confirm_gap_s: float = 20.0,
    sleep: Callable[[float], None] = time.sleep,
    connect: Callable[[str, int], None] = can_connect,
) -> bool:
    """Wait (up to ``wait_s``) until every target accepts a connection twice in a row.

    Two checks ``confirm_gap_s`` apart, so a connection that comes up and drops again (new
    wifi, captive portal, laptop just woke) does not start the run. False = still not stable;
    the caller exits quietly and the next hourly trigger tries again.
    """
    waited, good_in_row = 0.0, 0
    while True:
        try:
            for host, port in targets:
                connect(host, port)
            good_in_row += 1
        except OSError:
            good_in_row = 0
        if good_in_row >= 2:
            return True
        if waited >= wait_s:
            return False
        gap = confirm_gap_s if good_in_row else 10.0
        sleep(gap)
        waited += gap


def main(
    argv: list[str] | None = None,
    *,
    make_source: Callable[[SqliteRepository], Source] | None = None,
    wrap_repo: Callable[[SqliteRepository], RunRepository] | None = None,
    push: bool = True,
) -> int:
    """Run once. ``--force`` skips the "too early / already done today" guard.

    ``make_source``/``wrap_repo``/``push`` exist for one-off maintenance scripts (e.g.
    ``scripts/rescore_dropped.py``); the scheduled job uses the defaults.
    """
    force = "--force" in (sys.argv[1:] if argv is None else argv)
    s = Settings()
    configure_logging(s.log_level)
    user = s.user_email.get_secret_value() if s.user_email else None
    password = s.gmail_app_password.get_secret_value() if s.gmail_app_password else None
    profile = Path("config/profile.md")
    if not (user and password and profile.exists()):
        print("config error: need JOBBSORTERER_USER_EMAIL, JOBBSORTERER_GMAIL_APP_PASSWORD, "
              "config/profile.md")  # fmt: skip
        return 2
    http = PolicyHttpClient(build_user_agent(s.contact))
    notifiers: list[Notifier] = []
    if s.digest_to:
        mailer = SmtpMailer(user, password, s.digest_to)
        notifiers.append(DigestEmailPublisher(mailer, s.ntfy_min_score))
    if s.ntfy_topic and push:
        notifiers.append(
            NtfyNotifier(
                http,
                s.ntfy_topic,
                s.ntfy_server,
                s.ntfy_min_score,
                digest_in_mail=bool(s.digest_to),
            )
        )
    if not notifiers:
        print("config error: set JOBBSORTERER_DIGEST_TO and/or JOBBSORTERER_NTFY_TOPIC")
        return 2
    repo = SqliteRepository(s.db_path)
    try:
        if not force and (why := skip_reason(datetime.now(OSLO), repo.last_success_at())):
            print(f"skipped: {why}")
            return 0
        if not network_ready():
            print("skipped: network not stable yet, the next hourly trigger will retry")
            return 0
        scorer = ClaudeCodeScorer(
            ClaudeCliRunner(),
            load_system_prompt(PROMPT_VERSION, profile.read_text()),
            PROMPT_VERSION,
            max_postings=s.max_postings_per_call,
            max_chars=s.max_chars_per_call,
            usage_sink=repo.log_llm_call,
        )
        cache = TextCache(s.text_cache_dir)
        nav = build_nav(s, http, http, repo, cache)

        def nav_prepare() -> None:
            with nav_lock() as free:
                if not free:  # `make nav-sync` is running; it does the NAV work
                    return
                refresh_nav_index(nav.feed, repo, cache)
                if not nav.feed.caught_up:  # still walking the backlog: ads closed later in the
                    return  # feed would waste detail requests, so details wait
                nav.details.run(budget_s=nav.config.daily_detail_budget_s)

        chain = ResolverChain(
            [
                NavDetailResolver(
                    lambda: [Candidate(a, t, e, m) for a, t, e, m in repo.nav_ads()],
                    http,
                    nav.token,
                    refresh_token=nav.refresh,
                )
            ],
            repo,
            cache,
            prepare_steps=[nav_prepare],
        )
        today = datetime.now(OSLO).date()
        mail = None
        mail_cfg_path = Path("config/mail_watch.yaml")
        if mail_cfg_path.exists() and (mail_cfg := load_mail_config(mail_cfg_path)).enabled:
            watch = MailWatch(user, password, mail_cfg, repo, own_addresses(user, s.digest_to))
            triage = (
                MailTriage(ClaudeCliRunner(), repo.log_llm_call)
                if mail_cfg.triage_with_claude
                else None
            )
            mail = ImportantMail(watch, triage, repo)
        source = make_source(repo) if make_source else None
        outcome = DailyRun(
            source or FinnEmailSource(user, password, since_days=s.finn_lookback_days),
            wrap_repo(repo) if wrap_repo else repo,
            RuleFilter(load_filter_config(Path("config/filters.yaml")), today),
            scorer,
            notifiers,
            resolver=chain,
            mail=mail,
        ).run()
    finally:
        repo.close()
        http.close()
    print(
        f"run {outcome.status}: {outcome.n_new} new, {outcome.n_scored} scored, "
        f"{len(outcome.problems)} problems, {outcome.delivered} delivered, "
        f"{outcome.delivery_failures} delivery failures"
    )
    return 0 if outcome.status == "ok" and outcome.delivered > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
