# Golden set (tests/golden/)

The golden set is the ground truth the scorer is measured against. It must contain strong, borderline AND clearly-off postings, labelled by the user.

## Files
- `data/golden/postings.yaml`: posting text (git-ignored, employer/NAV text, kept at most 30 days; `make eval` refuses older files). Never text from finn.no.
- `tests/golden/labels.yaml`: the user's score per posting id (committed). `make eval` falls back to `data/golden/labels.yaml` until the file is moved here.
- `tests/golden/VERSION`: integer, bumped on every promotion (see below).
- `config/profile.md`: the user's profile, git-ignored (copy `config/profile.example.md`).

## Posting fields (`data/golden/postings.yaml`, a list)
| Field | Values | Meaning |
|---|---|---|
| `id` | `nav-...`, `emp-...` | Stable id, links posting and label |
| `text_quality` | `full`, `summary` | `summary` = short teaser, not the whole ad |
| `status` | `provisional`, `confirmed` | `confirmed` = user read the full ad and labelled it |
| `title`, `company`, `location`, `deadline` | text / date or null | Sent to the scorer |
| `about` | text | What the role does (condensed); sent as `ab`, first 600 characters |
| `requirements` | text | Who they want (condensed); sent as `req` |
| `source`, `source_url`, `salary_text`, `language` | | Metadata, not sent. Quote `language: "no"`, bare `no` is parsed as false by YAML |

## Label fields (`labels.yaml`, a mapping id -> entry)
`score` (1-10), `by` (`user` or `suggested`), `tags` (feedback tags), `note`.
`by: suggested` = filled in by Claude from the user's stated criteria and NOT yet checked. Change it to `user` when you agree or adjust the score. Suggested labels are a starting point, not ground truth: the gate counts only `by: user`.

## Label scale (same scale as daily ratings)
| Score | Meaning |
|---|---|
| 9-10 | Would apply today |
| 7-8 | Would apply |
| 5-6 | Maybe / mid fit. Any REQUIRED experience caps here |
| 3-4 | Unlikely |
| 1-2 | Never |

Score the fit from the ad and the profile. Private reasons the model cannot see go in `note`, not the score.

## Eval output
`make eval` (one `claude -p` call; `uv run python scripts/eval_scoring.py --dry-run` only validates the files) reports slices: all, `text_quality: full`, `status: confirmed`, `label by=user`. The `confirmed` and `by=user` slices are the ones that count; the others show whether thin data skews the result.
Metrics: share within +-2 of label (target >= 80 %), overlap of top 5 (target >= 3), the 5 largest disagreements with the model's reasoning. Output goes to `docs/reports/eval-<prompt version>.md` (ids, numbers and the model's own text; never posting text).

## How the set grows (promotion), planned for step 10
1. The user rates postings in the daily digest (same 1-10 scale, or thumbs as shortcut).
2. A rated posting is a promotion candidate only if its full text came from NAV or an employer page (never FINN) and the user read the full ad.
3. Candidates are ranked: largest model-vs-user disagreement first, then under-represented groups (borderline > clearly off > strong).
4. `make golden-promote` (not built yet) copies the top candidates into the golden set with `status: confirmed`, snapshotting the text.
5. The golden set is versioned (`tests/golden/VERSION`, bumped on every promotion). A prompt change is evaluated against a frozen version, never against a set that changed in the same commit.
6. Provisional and summary entries are replaced over time; target: >= 30 confirmed, at least 10 borderline.
