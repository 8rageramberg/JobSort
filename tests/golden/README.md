# Golden set (your hand labels)

Needed for the step 6 gate: about 30 real postings that you score yourself.

- `tests/golden/labels.yaml` (committed, no posting text): a list of `{id: a1, label: 7}`.
  `label` is your own 1-10 score using the rubric in `prompts/score/v001.md`.
- `data/golden/postings.yaml` (git-ignored, keep at most 30 days, CLAUDE.md data rules):
  `{id: a1, title: ..., company: ..., location: ..., requirements: ..., deadline: null}`.
  Paste only the requirements section.
- `config/profile.md` (git-ignored): your profile, max 200 words. Copy `config/profile.example.md`.

Then run `make eval` (one `claude -p` call). Metrics only go to `docs/reports/eval-v001.md`.
