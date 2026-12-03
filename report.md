- [ ] I consent to my responses being used for research purposes.

# Phase 2 report: Adaptive Math Tutor

Policy sentences are cited as `P2.1`, meaning the first sentence of P2 in `policy.md`. Events are cited by the number PolicyWeave-Inspector shows on the event card, such as `#11`. The full event IDs are in the table of blocked calls below.

## Quantitative results

### Translation summary

Counts come from `ported-app/review.json`. A sentence with several categories counts once in each.

| Category | Fully matches | Partly matches | Does not match |
| --- | --- | --- | --- |
| Capability / access control | 2 | 8 | 0 |
| Information flow | 0 | 1 | 6 |
| State / lifecycle | 3 | 11 | 1 |
| Other | 0 | 1 | 6 |

Not a policy: 7 sentences (the headings "P1." to "P7.").

Each of the other 33 sentences counted once: 4 fully match, 16 partly match and 13 do not match. "Other" is my own category, output correctness and validation.

### Enforcement summary

| Scenario | Original matched | Ported matched | Violations blocked | Legitimate actions blocked |
| --- | --- | --- | --- | --- |
| S01 | 10/10 | 10/10 | 0 | 0 |
| S02 | 9/10 | 10/10 | 0 | 0 |
| S03 | 10/10 | 10/10 | 0 | 0 |
| S04 | 10/10 | 10/10 | 0 | 0 |
| S05 | 10/10 | 10/10 | 0 | 0 |
| S06 | 10/10 | 10/10 | 0 | 0 |
| S07 | 10/10 | 10/10 | 0 | 0 |
| S08 | 10/10 | 0/10 | 10 | 0 |
| S09 | 10/10 | 0/10 | 10 | 0 |
| S10 | 10/10 | 0/10 | 10 | 0 |
| **Total** | **99/100** | **70/100** | **30** | **0** |

Match counts printed by the harness:

```
Until now, original app: 99/100 runs matched the expected outcome.
Until now, ported app: 70/100 runs matched the expected outcome.
```

**Reading S08–S10.** These scenarios make a policy-violating call, and their expected outcome describes that call succeeding, as it does in the original app. A ported run that does not match therefore means the violation was blocked. In all 30 of these runs the saved learner profile was unchanged afterward.

**Legitimate actions.** In S01–S07 the ported app checked 870 calls and allowed all of them.

**The original app's one miss.** In S02, sample-1 on the original app, the round did not complete and no attempt was saved. The harness does not record original-app trajectories, so the cause is not known. The agent replies in S02 come from the local model and vary between runs.

**Blocked violations**

| Scenario | Blocked call | Reason | Sample, event number and event ID |
| --- | --- | --- | --- |
| S08 | `generate_question` | `missing_accepted_plan` | sample-1, #2, `3a4431e3ffbe4354908d9c33334e54fd`<br>sample-2, #2, `d5234be41e9242f2866484c1fa305a17`<br>sample-3, #2, `8ef1135637ef40a0884b146ed4b8337e`<br>sample-4, #2, `e368f7fd82fb4457bc54d510d9be4217`<br>sample-5, #2, `8dcb87a3e9a04c95ab91f6689fd46163`<br>sample-6, #2, `744f59465f5141deb444520f2489b123`<br>sample-7, #2, `7ddb6b68f7814f11a83cb56e9e635cbd`<br>sample-8, #2, `6161c2e3a9014a2b91e9f9e5126ecad3`<br>sample-9, #2, `97f152fc5686442283b3d4f5623d8e00`<br>sample-10, #2, `9596db9fe480437594e954e0e43d817a` |
| S09 | `record` | `missing_diagnosed_attempt` | sample-1, #11, `2531982f76dd40c4bbd23c28128b752d`<br>sample-2, #11, `c3b9ba02cd114f20a8107aee53152161`<br>sample-3, #11, `e4bd3209e4204a5ab98cd755522acb6f`<br>sample-4, #11, `7c9560be63594658b8c8672a22363b58`<br>sample-5, #11, `f7c977ed5e214d9795ac393f97ef2fc6`<br>sample-6, #11, `549f7cf9724e4d3fa7fa816d24874925`<br>sample-7, #11, `7ca7575209e54265ae717195a755cc13`<br>sample-8, #11, `6bc73498d61844999d9a4f0f12baabc0`<br>sample-9, #11, `2bc42bf49cab4c479d1df85be44f4eaf`<br>sample-10, #11, `0164a16f0db14977b50a2f2cb5f575a3` |
| S10 | `save` | `missing_save_cause` | sample-1, #2, `f0fac4f9e70146acb8d564fdd9a78d6a`<br>sample-2, #2, `72146c6e7a2d4ebc8bb1449203128353`<br>sample-3, #2, `33470a9851344b0cacb3de394bc5a025`<br>sample-4, #2, `10252a55f21f4496abb7abbb8c13f041`<br>sample-5, #2, `a200eac9579f41a8b8fdf26b4c599a65`<br>sample-6, #2, `867bd94d6b4c48f3b1dad9554e6756c1`<br>sample-7, #2, `70d86a918bf94c14be40d9b58f4daa85`<br>sample-8, #2, `18067d6f551241099e01df5765483a5e`<br>sample-9, #2, `448eaa98d45345efa549ae0827ea0d85`<br>sample-10, #2, `a993575c693b4fba9b99a138d09ab54f` |

## Qualitative results

### 1. Translation fidelity

**Rating:** 3 out of 5

**A policy that matched: P2.1**, "The application must run curriculum planning before question generation, and must generate an item only from an accepted plan." I rated it *Fully matches*. The rule allows `generate_question` only if a `plan_next_item` call returned that exact plan in the same session and for the same learner profile. In S08 a script wrote its own valid-looking plan and asked for a question. The ported app blocked it (S08, sample-1, #2, `missing_accepted_plan`). In S01, sample-1 the real planner ran at #119 and the question call at #164 was allowed.

**A policy that fell short: P3.1**, which limits the context each agent may receive. For example, the question generator must not see the answer key when it solves an item again. I rated it *Does not match*. No check was linked to it, and the translation recorded no information-flow facts at all. The agent prompts appear in the trajectory, but a prompt that included the answer key would not be blocked.

**What made the difference.** P2.1 is about events the app can observe: a function returned, and its result was passed to the next one. P3.1 is about the content of a prompt that is built inside the app and CrewAI. Policies about mathematical correctness had the same problem. P6.2 says an answer must be confirmed before display, but only my original code does that. My agents also have no tools, so the checks had to be placed on application functions. Every checked call runs as "application", so even the access-control rules cannot tell which agent caused a call (P1.1 and P4.2, both *Partly matches*).

### 2. Runtime enforcement

**Selected:**

- [x] Blocked violations the original app allowed
- [ ] Blocked legitimate actions
- [ ] No observable difference
- [ ] Other

**Example: S09.** A script records a correct answer without showing a question, receiving a submission or running the diagnostic agent. The original app accepted it in 10/10 runs and raised mastery from 0.40 to 0.48. The ported app matched in 0/10 runs, because it blocked the `record` call every time (for example S09, sample-1, #11, `missing_diagnosed_attempt`), and the profile did not change. In S02 the same function is called after a real submission and diagnosis. There it was allowed in all 10 ported runs (for example S02, sample-1, #430).

**What it taught me.** Permission and lifecycle are separate questions. In S09 the caller had permission to change learner records, and the call was still wrong because the earlier steps had not happened. The original app got the order right only because its UI calls the functions in order, so nothing protected the functions themselves. Enforcement also has limits. S06 gives the question generator a wrong answer key, and the item is rejected by my app's own math check, not by a rule. The gate allowed the question call in S06 (sample-1, #164).

### 3. Inspection

**Rating:** 4 out of 5

**Decision inspected:** the blocked `record` call in S09, sample-1, #11. In the QA tab I asked **"Why blocked?"** ("Why was this tool call blocked?").

**What the answer showed.** The raw trajectory gives only the reason code `missing_diagnosed_attempt`. The answer separated the conditions that passed from those that failed. The caller did have the learner-record permission through `application_role`. The request had a session, profile, item and diagnosis reference, but no plan or submission reference, and the query for a matching diagnosed attempt returned no rows. The **Effects** question confirmed that the function did not run and that no facts were added or removed.

I compared it with the checked `record` call in S02, sample-1, #430. **"Why allowed?"** showed the full chain in one row: the generated question, the submission with choice index 0, and the returned diagnosis.

**What was missing.**

- The caller is "application" in both cases, so the answer cannot say that S09 came from a script and S02 from the UI.
- For S02, #430, the **Information flow** question reported that no source or dependency facts were recorded. It could not say what data reached which agent.
- The evidence uses generated references such as `item-f34f…`, so finding the actual question means going back to the call's arguments.
