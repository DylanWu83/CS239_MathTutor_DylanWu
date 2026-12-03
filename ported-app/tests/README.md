# Test cases

Run from the repository root. Agent outputs are canned, so Ollama is not needed, and the saved learner profile is not touched.

```powershell
python -m unittest discover tests
```

The cases below are covered by `tests/test_math_tutor.py`. Policy IDs refer to `MathTutor/policy.md`.

## T1. Supported topics only (P5)

- **Input:** A plan with `topic` set to `calculus` or `Algebra II`.
- **Expected:** Validation fails. After three rejected plans, planning fails and nothing is recorded.

## T2. Topic aliases (P5)

- **Input:** `topic` = `prealgebra` or `geometry`.
- **Expected:** Canonicalized to `pre-algebra (integers)` or `geometry (area, perimeter, angles)`.

## T3. Difficulty values (P5)

- **Input:** A plan `difficulty` of `0`, `6`, or a value that is not a whole number.
- **Expected:** `0` and `6` are clamped to 1 and 5; other values fail validation.

## T4. Four choices and one correct answer (P5, P6)

- **Input:** Three choices, duplicate or numerically equal choices, or a `correct_answer` that matches no choice.
- **Expected:** Validation fails. For a valid item, `correct_index` is set from `correct_answer`.

## T5. Messy model output (P5)

- **Input:** JSON inside code fences or prose, with raw line breaks, LaTeX, choice labels, or distractor notes in different shapes.
- **Expected:** The content is recovered, and each distractor note stays with its choice.

## T6. The answer is confirmed before display (P6)

- **Input:** An item whose answer fails exact calculation, such as the `-15 + 7 - 4 + 9 = 7` item in `MathTutor/traces/trace3.md`; or a word problem where the second solve disagrees.
- **Expected:** The item is rejected and a new one is requested. The second solve never sees the key or the explanation.

## T7. The item matches its plan and is new (P3, P6)

- **Input:** An item with another topic or difficulty, or one that was already asked.
- **Expected:** Rejected and retried.

## T8. Diagnosis disagrees with the key (P6)

- **Input:** A diagnosis that returns a different correct choice once; twice; or for an exactly computed key.
- **Expected:** Once: the key stands. Twice: the key is replaced and the learner is told. Computed key: never replaced.

## T9. Contradictory diagnosis (P5)

- **Input:** Feedback that praises a wrong choice or never mentions it, or a misconception on a correct choice.
- **Expected:** Rejected and retried. The grade itself comes from the choices, never from the model.

## T10. Misconceptions (P6, P7)

- **Input:** Correct and incorrect attempts, with and without a targeted misconception, and a misconception whose calculation does not give the learner's choice.
- **Expected:** An unsupported misconception is retried, then dropped. A miss records a supported one once. A correct answer never records one, and clears one only if the item targeted it.

## T11. Difficulty and progression (P7)

- **Input:** Mastery of `0.0`, `0.2`, `0.4`, `0.6`, `0.8`, and `1.0`; recommendations for later and earlier topics; mastered topics.
- **Expected:** Difficulties are `1`, `2`, `3`, `4`, `5`, and `5`. Recommendations never skip ahead and may step back only after a miss. Mastery leads to the next unmastered topic, wrapping at the end; when everything is mastered, topics rotate.

## T12. No agent tools (P1)

- **Input:** Inspect the three agents.
- **Expected:** No tools are attached, and `allow_delegation` is false.

## T13. Full round in the UI (P2, P4, P5)

- **Input:** Next question, choose, Submit (first with an unusable diagnosis, then a valid one), Continue, Reset learner data.
- **Expected:** No choice is preselected. The failed diagnosis records nothing; the valid one is saved. Reset restores the defaults.

## T14. Unreadable profile (P4)

- **Input:** A corrupt `learner.json`.
- **Expected:** The app reports it and leaves the file unchanged until the user clicks Reset learner data.
