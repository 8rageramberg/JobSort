# ADR-0008: Watch the job inbox for other important mail

Status: Accepted (2026-12-30). Amends ADR-0004.

## Context
The job mailbox gets more than FINN alerts: replies from NAV, employers and recruiters. The user missed NAV's token mail (the one-time link expired) because they only check the account when the app tells them to. They asked for the daily notification to say when the job inbox holds mail worth reading.

## Decision
- `MailWatch` reads INBOX and the Sent folder (found by its `\Sent` flag) read-only over the same IMAP login: `readonly=True`, `BODY.PEEK`, no write commands (policy test).
- Rules first, free: (1) a reply to a mail you sent (In-Reply-To/References names a Sent Message-ID), (2) a sender on the list in `config/mail_watch.yaml` (`nav.no`), (3) subject words (intervju, tilbud om stilling, avslag, ...). Bulk mail (List-Unsubscribe, List-Id, Precedence, Auto-Submitted, no-reply senders), FINN alerts and the app's own digest are skipped.
- Mail no rule decides goes to one small `claude -p` call (`MailTriage`, prompt `mail-v001`) with sender, subject and the first 300 characters. At most 30 mails a day; only made when there is at least one; logged in `llm_calls` (purpose `mail`). `triage_with_claude: false` turns it off.
- Nothing from a mail is stored or logged. The table `mail_seen` holds only a SHA-256 of the Message-ID and a date (120 days), so a mail is told once. A mail is marked seen only after the notification went out.
- Output: a count in the push ("📬 2 mails in your job inbox worth reading"), sender and subject in the digest email. Subjects never go to ntfy.sh. Important mail alone is reason enough for the day's one notification.
- A failing inbox check or Claude check is a warning in the digest, never a failed run. If the Claude check fails, rule hits are still told and the unsure mails are checked again next run.

## Alternatives
- Rules only: free, but misses a recruiter writing from a new address with an ordinary subject.
- Claude on every mail: more tokens and more mail content sent out, for little gain over rules plus Claude on the rest.
- A separate immediate push per mail: breaks the "one notification a day" rule.

## Consequences
- Usually one extra small `claude -p` call per day (a few hundred tokens per mail), only on days with unsure personal mail.
- Mail arriving after the day's notification is told the next day.
- The mailbox app password already gave full access (ADR-0004); this uses it for more reading, still never writing.
