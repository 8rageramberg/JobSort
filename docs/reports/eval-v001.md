# Scoring eval, prompt v001

Date: 2026-12-18 | claude -p calls: 1 | skipped by limit guard: 0

Targets: within +-2 of label >= 80 %, top-5 overlap >= 3. The `status=confirmed` and `label by=user` slices are the ones that count.

| Slice | n | within +-2 | top-5 overlap | mean abs error |
|---|---|---|---|---|
| all | 13 | 92% | 4/5 | 0.85 |
| text_quality=full | 6 | 83% | 5/5 | 1.33 |
| status=confirmed | 0 | n/a | n/a | n/a |
| label by=user | 12 | 92% | 5/5 | 0.83 |

## 5 largest disagreements (all slice)

- emp-sopra-9386: label 9, model 6. Model said: Graduate programme fits the candidate's new-grad status and includes a data and AI track, but it is broad consulting with tracks like Dynamics/SAP that the candidate wants to avoid. Engineering depth depends on track placement.
- emp-fremtind-aieng: label 9, model 7. Model said: In-house AI team working on production AI with evaluation, guardrails and observability aligns closely with the candidate's interests in agents and AI reliability. Experience is phrased as a wish ('erfaring med') and a master's is accepted, though production experience is thin.
- emp-aimz-agent: label 8, model 9. Model said: Startup building an AI-agent framework with evals, tool use, human-in-the-loop and retrieval is an excellent match for the candidate's agent and evaluation interests. New graduates are explicitly welcome and work experience matters little.
- emp-cisco-buildsys: label 3, model 2. Model said: Requires professional experience and C++ build system expertise, which the candidate lacks, and the work is far from AI. The posting requires professional experience.
- emp-cisco-techwriter: label 1, model 2. Model said: Technical writing for API docs and admin guides is not engineering and does not match the candidate's goals. The posting requires professional experience.
