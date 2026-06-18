# Orchestrator-Subagent Optimization Experiment

The experiment uses the same input files and mock LLM responses for both modes.
The optimized mode keeps the same specialist agents but changes orchestration semantics: the Hub emits task/state events and the NudgeGenerator consumes `confirmed_gaps` instead of all `rule_based_gaps`.

| Metric | Legacy | Optimized | Interpretation |
|---|---:|---:|---|
| `confirmed_gap_count` | 6 | 6 | Diagnosis remains comparable. |
| `selected_gap_batches` | 25 | 6 | Optimized mode narrows intervention planning to confirmed gaps. |
| `selected_question_count` | 75 | 18 | Less question-selection noise after confirmed-gap filtering. |
| `unique_selected_question_count` | 34 | 15 | Reduced practice set breadth without losing confirmed-gap coverage. |
| `generated_nudge_count` | 6 | 6 | Mock generator still emits six nudges because the same confirmed gap report is used. |
| `total_messages` | 19 | 29 | Optimized mode records Hub task dispatch and state commits. |
| `task_dispatch_events` | 0 | 5 | Hub orchestration is explicit in optimized mode. |
| `state_commit_events` | 0 | 5 | State ownership is centralized in optimized mode. |
| `worker_to_worker_messages` | 0 | 0 | Star topology forbids direct worker-to-worker task messages. |
| `gap_score` | 8 | 8 | Quality gate result is preserved. |
| `nudge_score` | 8 | 8 | Quality gate result is preserved. |

## Result

- Legacy selected 25 gap batches and 75 questions from `rule_based_gaps`.
- Optimized selected 6 gap batches and 18 questions from `confirmed_gaps`.
- Hub events increased from 0 dispatch / 0 commit events to 5 dispatch / 5 commit events.
- Worker-to-worker task messages remained 0, satisfying the star-topology constraint.

## So What

The redesign does not change the tutoring diagnosis, but it makes the workflow more controllable: downstream nudges are scoped to confirmed gaps, state ownership is explicit, and the communication log can be used to audit orchestration behavior.