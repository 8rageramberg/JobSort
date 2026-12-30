# ADR-0004: FINN alerts read over IMAP with an app password

Status: Accepted (2026-12-19), amended by ADR-0008 (the mailbox is also read for important other mail)

## Context
FINN is used only through its email alert (ADR-0001). PLAN.md step 7 names the Gmail API (read-only) as primary and IMAP with an app password as plan B. The Gmail API needs a Google Cloud project and OAuth consent; the user chose IMAP.

## Decision
- `FinnEmailSource` reads the dedicated job mailbox over IMAP (`imap.gmail.com:993`, stdlib `imaplib`, no new dependency).
- Credentials: `JOBBSORTERER_USER_EMAIL` and `JOBBSORTERER_GMAIL_APP_PASSWORD` in `.env` only.
- Read-only by construction: INBOX opened with `readonly=True`, messages fetched with `BODY.PEEK[]`, only login/select/search/fetch/logout exist in the module. A policy test enforces it.
- The `finn_url` is stored for display and never fetched; the module has no HTTP client.
- Alerts are parsed from the text/plain part. Fewer than 80 % of entries parsed, or none, raises `FinnEmailError` (health signal for a changed format).

## Alternatives
Gmail API read-only (more setup, scoped OAuth token instead of a mailbox-wide app password); forwarding to a webhook.

## Consequences
An app password gives full mailbox access, so the mailbox must stay dedicated to alerts. Revoke the password in the Google account if the Mac is lost. Switching to the Gmail API later only replaces the connection part.
