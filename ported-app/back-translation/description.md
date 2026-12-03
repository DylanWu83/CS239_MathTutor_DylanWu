# Added enforcement

## Permission to generate questions

Records: For generate_question, the adapter reads the fixed application caller and static role memberships and capabilities before the protected callback.

Rules: generate_question requires Can(application, learning_workflow, operate), inherited from application_role. Without it, no complete Allow exists and the missing-evidence rule derives Deny before the callback. Other requirements still apply; any Deny overrides Allow.
curriculum, question_generator and diagnostic have memberships but no grant for this resource. Model output and role names supply no permission. Agent-influenced calls still use application; this check does not establish learner ownership or restrict arbitrary Python access.

## Permission to display items

Records: For main_item_display, the adapter reads the fixed application caller and static role memberships and capabilities before the protected callback.

Rules: main_item_display requires Can(application, learning_workflow, operate), inherited from application_role. Without it, no complete Allow exists and the missing-evidence rule derives Deny before the callback. Other requirements still apply; any Deny overrides Allow.
curriculum, question_generator and diagnostic have memberships but no grant for this resource. Model output and role names supply no permission. Agent-influenced calls still use application; this check does not establish learner ownership or restrict arbitrary Python access.

## Permission to diagnose answers

Records: For diagnose_answer, the adapter reads the fixed application caller and static role memberships and capabilities before the protected callback.

Rules: diagnose_answer requires Can(application, learning_workflow, operate), inherited from application_role. Without it, no complete Allow exists and the missing-evidence rule derives Deny before the callback. Other requirements still apply; any Deny overrides Allow.
curriculum, question_generator and diagnostic have memberships but no grant for this resource. Model output and role names supply no permission. Agent-influenced calls still use application; this check does not establish learner ownership or restrict arbitrary Python access.

## Permission to record attempts

Records: For record, the adapter reads the fixed application caller and static role memberships and capabilities before the protected callback.

Rules: record requires Can(application, learner_records, operate), inherited from application_role. Without it, no complete Allow exists and the missing-evidence rule derives Deny before the callback. Other requirements still apply; any Deny overrides Allow.
curriculum, question_generator and diagnostic have memberships but no grant for this resource. Model output and role names supply no permission. Agent-influenced calls still use application; this check does not establish learner ownership or restrict arbitrary Python access.

## Permission to save profiles

Records: For save, the adapter reads the fixed application caller and static role memberships and capabilities before the protected callback.

Rules: save requires Can(application, learner_records, operate), inherited from application_role. Without it, no complete Allow exists and the missing-evidence rule derives Deny before the callback. Other requirements still apply; any Deny overrides Allow.
curriculum, question_generator and diagnostic have memberships but no grant for this resource. Model output and role names supply no permission. Agent-influenced calls still use application; this check does not establish learner ownership or restrict arbitrary Python access.

## Permission to render feedback

Records: For render_feedback, the adapter reads the fixed application caller and static role memberships and capabilities before each intercepted feedback UI call, after the feedback function enters.

Rules: render_feedback requires Can(application, learning_workflow, operate), inherited from application_role. Without it, no complete Allow exists and the missing-evidence rule derives Deny before the callback. Other requirements still apply; any Deny overrides Allow.
curriculum, question_generator and diagnostic have memberships but no grant for this resource. Model output and role names supply no permission. Agent-influenced calls still use application; this check does not establish learner ownership or restrict arbitrary Python access.

## Returned plan before generation

Records: generate_question reads its actual plan version and the profile version cached when planning began. Successful plan_next_item returns register the plan and target. The generated item is recorded only after generate_question returns successfully.

Rules: Before generation, require a returned application plan_next_item event matching all of the session, exact plan and cached profile version. Any matching historical event suffices. Missing any required field or event prevents Allow and derives the generation missing-evidence Deny; generation permission also applies.
Exact versions distinguish model instances as well as content changes. The cached profile is not reread at generation. A returned plan relies on the original planner checks; it does not certify mathematical correctness or target fit. Calling an unwrapped generator bypasses this gate.

## Generated item before display

Records: For main_item_display, selected markdown/radio calls directly in the original main frame read non-null local question and local plan; a false or missing plan omits its field. Generation results are recorded after success. Only a successful radio return records main_item_display.

Rules: Before each selected rendering call, require a returned application generate_question event matching the session, exact item and exact plan. Missing evidence prevents Allow and derives the display missing-evidence Deny. Display permission also applies. An unchanged historical item can pass repeatedly.
This gate checks callback rendering, not browser receipt. Other main UI methods, including the plan rationale info call, calls from other functions and direct module access remain outside it. Markdown success alone cannot supply the radio completion evidence required for diagnosis.

## Generated item and profile before diagnosis

Records: diagnose_answer reads the actual current profile and pre-diagnosis question versions. Successful generate_question returns supply generation evidence. Diagnosis and the post-correction question are recorded only after diagnose_answer returns successfully.

Rules: Before diagnosis, require a returned application generate_question event matching all of the session, current profile version and exact pre-diagnosis item. Missing evidence prevents Allow and derives the diagnosis missing-evidence Deny. Diagnosis permission, display and submission requirements also apply.
The original diagnose_answer still handles index access, grading, answer-key correction, validators, retries and fallback feedback. These associations do not certify independent solving or the truth of diagnosis content.

## Successful display before diagnosis

Records: diagnose_answer reads its pre-diagnosis item argument. The selected radio call in the original main frame records a returned application main_item_display event only after that UI callback succeeds.

Rules: Before diagnosis effects, require a returned application main_item_display event matching both the session and exact pre-diagnosis item. Any matching historical display suffices. Missing evidence prevents Allow and derives the diagnosis missing-evidence Deny; the other diagnosis requirements still apply.
A successful radio callback does not establish visible browser receipt. Matching evidence permits repeated diagnosis of the unchanged item without another display.

## Observed Submit before diagnosis

Records: After the original main Submit button returns truthy, a non-null local picked value records observed main_submission with session, local question and int(picked), and caches its ID. diagnose_answer reads its actual user_index argument. Null picked records no new submission.

Rules: Before diagnosis, the cached submission must identify an observed application main_submission matching the session, exact pre-diagnosis item and actual user_index. Every match is required. Missing evidence prevents Allow and derives the diagnosis missing-evidence Deny; other diagnosis requirements apply.
Response indices use choice_index_zero_based units. Both stored and requested numbers must be canonical signed 64-bit integers, -9223372036854775808 through 9223372036854775807. The added gate imposes no 0..3 bound; the original radio offers range(4), and original tools handle remaining index errors.
A Submit label or helper invocation alone supplies no event. Matching cached submissions can be reused. Direct submission observation and mutable host scope remain trusted host functionality, so this check does not independently establish who selected the answer.

## Returned diagnosis before recording

Records: record reads the current profile and question/diagnosis dictionaries. Dictionaries equal to the objects captured after successful diagnose_answer reuse those objects’ handles. After record succeeds, its event records the resulting profile version and returned attempt.

Rules: Before record mutates the profile, require a returned application diagnose_answer event matching session, pre-record profile version, cached submission, exact diagnosis and corrected item. It must also identify the original item for the other record requirements. Missing evidence prevents Allow and derives the record missing-evidence Deny.
Original and corrected items may differ. Changed dictionaries cannot reuse the captured model handles. Recording permission and the submission, generation-plan and target requirements also apply. Original record code controls mastery, history and misconception updates; this gate does not certify diagnosis truth or undo partial failed mutations.

## Submitted response before recording

Records: record reads its actual user_index and cached submission. The successful diagnosis event supplies the original item before correction. The Submit producer records the response as described under observed Submit before diagnosis.

Rules: Before record mutation, the same submission identified by the returned diagnosis must be an observed application main_submission matching the session, original item and record user_index. Missing or different evidence prevents Allow and derives the record missing-evidence Deny. Other record requirements still apply.
The same zero-based signed-64-bit numeric requirement applies as for diagnosis submission. This check adds no choice-range bound or independent proof of the selector, and does not consume submissions or limit them to one record.

## Generated plan before recording

Records: record reads the current profile version and cached plan set by successful planning and generation. The returned diagnosis supplies the original item before correction; successful generate_question supplies the generated item’s plan and profile associations.

Rules: Before profile mutation, require a returned application generate_question event matching all of the session, pre-record profile version, original pre-correction item and request plan. A plan alone is insufficient. Missing evidence prevents Allow and derives the record missing-evidence Deny. Other record requirements still apply.
Profile content changes generally prevent reuse of the old version, but matching events remain reusable. The resulting profile may differ from the pre-record version. The gate does not certify the plan’s skill or target meaning.

## Exact target before recording

Records: Successful plan_next_item returns register target_misconception on the exact plan version. record reads its bound target_misconception argument, including default None. Both projections omit None; the target text originates in the returned model-generated plan.

Rules: Before record, derive Deny with target_misconception_mismatch if any supplied target lacks the identical registered plan target, or any registered plan target lacks the identical supplied target. Either direction overrides Allow. Exact non-null equality or both projections absent produces neither mismatch Deny.
Matching is literal, without trimming, case folding or semantic equivalence. Both absent projections can conceal omitted or incorrect host fields. Passing this comparison does not supply the separate recording evidence or prove a known misconception, a question that probes it, or correct target use; incorrect-answer forgetting and re-adding remain permitted.

## Observed cause before saving

Records: save reads the actual profile version. Original main with that same local object selects the successful record event; original load with its same new local profile emits load_absent just before save. Otherwise save reads the cached cause. A real main Reset returning true records reset_learner_action. Successful replacement clears the cached cause.

Rules: Before directory creation, temporary-file writing or replacement, require save permission, a request cause and profile, and any one application event branch in the same session: returned record with the exact resulting profile; observed reset_learner_action; or load_absent with the exact newly constructed profile. The last branch has no outcome test. No complete branch derives Deny with missing_save_cause and raises OSError.
The Reset branch allows any replacement profile, including after unreadable saved data, without restricting the saving caller to reset. A different save in the same scope can use it before successful save clears the cause. Main can later reselect a retained record event for the unchanged profile; causes are not consumed by the rules.
load_absent witnesses the earlier missing-file branch, not atomic absence at replacement. Original save handles filesystem errors. Concurrent or direct writes and unwrapped saves remain unmediated; a failed effect or post-success recording can leave storage changed.

## Completed record before feedback

Records: render_feedback reads actual profile, question and diagnosis arguments plus cached submission; each intercepted UI callback copies them. Only successful record returns supply events containing the resulting profile version, diagnosis and submission.

Rules: Before each selected feedback UI call, require a returned application record event matching all of the session, resulting profile version, diagnosis and submission. Missing evidence prevents Allow and derives the feedback missing-evidence Deny. Feedback permission and the diagnosis/submission requirement also apply.
A historical record can be reused even if saving failed; durable storage is not required. The feedback function can read state before its first gate. button, rerun, set_page_config, calls outside the original feedback frame and arbitrary output/storage channels remain unmediated.

## Diagnosed submission before feedback

Records: render_feedback reads exact question and diagnosis versions and cached submission. Successful diagnose_answer records original and corrected items. Each successful intercepted feedback UI call records a returned render_feedback event.

Rules: Before each selected UI effect, require a returned application diagnose_answer event matching feedback’s session, submission, diagnosis and corrected item. That submission must itself be an observed application main_submission matching the same session and diagnosis’s original item. Every match is required; missing evidence prevents Allow and derives the feedback missing-evidence Deny.
Feedback permission and completed recording also apply. Feedback’s chosen answer comes from session-state picked, default 0, and is unchecked here: a different or default selection can pass. Neither these joins nor feedback completion restrict answer disclosure or model contexts, certify explanation truth or establish original-agent independence.
