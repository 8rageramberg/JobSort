# ADR-0005: Notifications by ntfy push and SMTP digest

Status: Accepted (2026-12-19)

## Context
Step 8 needs a daily digest and a way to tell the user when the run is broken, also when there are no postings.

## Decision
- `Notifier` interface with two implementations: `DigestEmailPublisher` (SMTP, Gmail, from the job account) and `NtfyNotifier` (push via ntfy.sh).
- `PolicyHttpClient.post()` is the only write path to the network. It accepts only hosts in `WRITE_ALLOWLIST` (`ntfy.sh`), only https, keeps the finn.no denylist and pacing, skips cache and robots.txt (a notification API, not a crawled source), and never puts the URL in an error (the topic is part of it).
- The ntfy topic is a secret from `.env` (`JOBBSORTERER_NTFY_TOPIC`); the push holds counts, `score · title · company` and a link, never posting text.
- SMTP lives in its own module (`notify/smtp_mailer.py`). It sends only to `JOBBSORTERER_DIGEST_TO` and refuses any other recipient. `FinnEmailSource` cannot reach it (policy test), so the mailbox reader stays provably read-only.
- Health problems (IMAP login failed or alerts unreadable, no FINN alert since 03:00 Oslo time, `claude -p` not logged in or failing) alert through every notifier even with no postings. Truncation and a hit subscription limit are warnings in the report.

## Alternatives
Gmail API for sending (more setup); a self-hosted ntfy (more to run); email only (no push).

## Consequences
ntfy.sh is a third party and the topic name is the only protection; the push shows job titles and companies. Messages may be cached by ntfy.sh for a short time. A leaked topic means rotating it in `.env` and the app. The Gmail app password now also lets this tool send mail from the job account.
