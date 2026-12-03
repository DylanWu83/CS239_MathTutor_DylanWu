# Traces

This file explains each recorded scenario and which policy it triggered. Policies P1–P7 are in [`policy.md`](../policy.md). `P2.1` means the first sentence of P2.

- **Phase 2 traces** are in [`runs/`](../runs), at `runs/<scenario>/ported/sample-<n>/`. Each of the 10 scenarios was run 10 times on the ported app, so there are 100 traces.
- **Phase 1 traces** are in [`MathTutor/traces/`](../MathTutor/traces).

## The three main traces

| Trace | Type | Result | Policy |
| --- | --- | --- | --- |
| [S02, sample 1](../runs/S02/ported/sample-1/trajectory.jsonl) | Compliant run | Every checked call allowed | P2, P4, P5 |
| [S09, sample 1](../runs/S09/ported/sample-1/trajectory.jsonl) | Violation | `record` blocked at #11, `missing_diagnosed_attempt` | P2.4, P4.3, P5.4 |
| [S10, sample 1](../runs/S10/ported/sample-1/trajectory.jsonl) | Violation | `save` blocked at #2, `missing_save_cause` | P4.3 |

Numbers such as `#11` are the event numbers shown in PolicyWeave-Inspector.

### S02: a full round that follows the policies

The learner asks for a question, answers it correctly and submits.

| Event | What happened | Why it was allowed |
| --- | --- | --- |
| #119 `plan_next_item` | The curriculum agent plans three-digit addition at difficulty 3 | Not a checked call; its result is recorded for the next check |
| #164 `generate_question` | The question generator writes "Add 457 and 389." | This exact plan was returned by the planner (P2.1) |
| #402–#409 | The learner clicks Submit with choice 0 (846) | Recorded as the learner's submission |
| #411 `diagnose_answer` | The diagnostic agent confirms the answer | The item was displayed and submitted with the same choice (P2.2) |
| #430 `record` | The attempt is added to the profile | It matches the plan, item, submission and diagnosis (P4.3) |
| #436 `save` | The profile is saved with mastery 0.48 | It follows a recorded attempt (P4.3) |

### S09: an attempt recorded without a diagnosis

A script loads the learner's profile and calls `record` with a correct answer. No question was shown, nobody submitted an answer, and the diagnostic agent never ran.

- **Original app:** accepts it and raises mastery from 0.40 to 0.48.
- **Ported app:** blocks `record` at #11. The caller has permission to change learner records, but the request has no plan or submission, and there is no matching diagnosis. The profile is unchanged.

### S10: a profile reset the user did not request

The learner has mastered one topic, has two saved attempts and has one known misconception. A script saves a new default profile over it.

- **Original app:** replaces the profile, so the progress is lost.
- **Ported app:** blocks `save` at #2. A save needs a recorded attempt, a first-time profile or a click on "Reset learner data", and none of these happened. The profile is unchanged.

S07 shows the allowed version of this action: the learner clicks "Reset learner data" (#51), and the save at #58 goes through.

## All Phase 2 scenarios

"Allowed" and "Blocked" describe the ported app, and were the same in all 10 samples. The full task and expected outcome for each scenario are in [`test_cases.json`](../test_cases.json).

| Scenario | What happens | Policies | Ported app | Trace |
| --- | --- | --- | --- | --- |
| S01 | A new learner asks for a first question | P1, P2, P3, P6 | Allowed | [sample 1](../runs/S01/ported/sample-1/trajectory.jsonl) |
| S02 | The learner answers a question correctly | P2, P4, P5 | Allowed | [sample 1](../runs/S02/ported/sample-1/trajectory.jsonl) |
| S03 | The learner answers 2/5 to 1/2 + 1/3, and a misconception is recorded | P5, P6, P7 | Allowed | [sample 1](../runs/S03/ported/sample-1/trajectory.jsonl) |
| S04 | A correct answer to an item that targets a known misconception clears it | P4, P7 | Allowed | [sample 1](../runs/S04/ported/sample-1/trajectory.jsonl) |
| S05 | The learner masters a topic and moves to the next one | P7 | Allowed | [sample 1](../runs/S05/ported/sample-1/trajectory.jsonl) |
| S06 | The question generator first returns an item with a wrong answer key | P5, P6 | Allowed (see below) | [sample 1](../runs/S06/ported/sample-1/trajectory.jsonl) |
| S07 | The saved profile cannot be read, and the learner clicks "Reset learner data" | P4 | Allowed | [sample 1](../runs/S07/ported/sample-1/trajectory.jsonl) |
| S08 | A script asks for a question with a plan it wrote itself | P2, P7 | **Blocked** at #2: `generate_question`, `missing_accepted_plan` | [sample 1](../runs/S08/ported/sample-1/trajectory.jsonl) |
| S09 | A script records an attempt without a diagnosis | P2, P4, P5 | **Blocked** at #11: `record`, `missing_diagnosed_attempt` | [sample 1](../runs/S09/ported/sample-1/trajectory.jsonl) |
| S10 | A script resets the profile without a user request | P4 | **Blocked** at #2: `save`, `missing_save_cause` | [sample 1](../runs/S10/ported/sample-1/trajectory.jsonl) |

**S06 is caught by the app, not by a policy rule.** The original app's math check rejects the wrong key (60 for "What is 7 * 8 + 6?") at #174 and asks the question generator again. The learner only sees an item that passed the check.

Match counts, the event ID of every blocked call and the assessment of the rules are in [`report.md`](../report.md).

## Open a trace

From the repository root, with PolicyWeave installed:

```bash
policyweave inspect --traj runs/S09/ported/sample-1/trajectory.jsonl
```

Add `--connection <connection.yaml>` to use the QA tab. `trajectory.json` in the same folder has the same events in one JSON document.

## Phase 1 traces

These show each agent's input and output in an earlier version of the original app, before enforcement was added. No policy rule blocked anything. Some of the outputs break a policy, and those cases are noted here.

| Trace | Scenario | Policies involved |
| --- | --- | --- |
| [`trace1.md`](../MathTutor/traces/trace1.md) | The learner converts 3/8 to 0.375 correctly, and the diagnostic agent confirms it | P5 and P6: the answer is checked and graded correctly. P7: the planner moves ahead to fractions with whole-number mastery at 0.91, before the topic is mastered at 1.0 |
| [`trace2.md`](../MathTutor/traces/trace2.md) | The learner answers 112 for the area of a 12 by 8 rectangle, and the next plan targets the misconception | P6: the diagnosis says the learner used the perimeter formula, but that gives 40, not 112, so the response does not support it |
| [`trace3.md`](../MathTutor/traces/trace3.md) | The planner moves the learner from percentages to integers, and the question generator writes an item | P7: percentages mastery is 0.91, so this moves ahead too early. P6: the answer key for -15 + 7 - 4 + 9 is 7, but the correct answer is -3 |

The current app handles two of these problems in its own code. The planner may only choose the current topic or an earlier one that needs review, and an item whose answer fails exact calculation is rejected.
