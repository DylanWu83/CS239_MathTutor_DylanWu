"""DEVELOPMENT tests: explicitly offline CrewAI and Streamlit transport fixtures.
Original candidate callbacks, guards, prompts, UI branches and filesystem effects
run through native gates. No live model or student-agent execution is claimed.
"""
import importlib.util
import ast
import inspect
import json
from pathlib import Path
import random
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from policyweave.enforcement.telemetry import record_execution
from policy_port.adapter import application_scope


class OfflineObject:
    def __init__(self, **values):
        self.__dict__.update(values)


class OfflineCrew(OfflineObject):
    outputs = []
    calls = []

    def kickoff(self):
        type(self).calls.append(self.tasks[0].description)
        if not type(self).outputs:
            raise AssertionError('Offline model fixture exhausted')
        output = type(self).outputs.pop(0)
        if isinstance(output, BaseException):
            raise output
        return output if isinstance(output, str) else json.dumps(output)


class State(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


class Rerun(BaseException):
    """Offline Streamlit control flow, never a policy decision."""


class Region:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class OfflineDisplayHandle:
    """Non-JSON UI handle with dynamic command lookup like real Streamlit."""
    def __getattr__(self, name):
        def unsupported(*args, **kwargs):
            raise AssertionError('Do not invoke an invented SDK command: ' + name)
        return unsupported


class OfflineUI(types.ModuleType):
    def __init__(self):
        super().__init__('streamlit')
        self.session_state = State()
        self.sidebar = Region()
        self.click = self.selection = None
        self.outputs = []

    def button(self, label, **kwargs):
        if self.click == label and not kwargs.get('disabled'):
            self.click = None
            return True
        return False

    def radio(self, label, **kwargs):
        self.outputs.append(('radio', label, kwargs.get('index')))
        return self.selection

    def rerun(self):
        raise Rerun()

    def spinner(self, *args, **kwargs):
        return Region()

    def __getattr__(self, name):
        def render(*args, **kwargs):
            self.outputs.append((name, args, kwargs))
            self.last_display_handle = OfflineDisplayHandle()
            return self.last_display_handle
        return render


crew_fixture = types.ModuleType('crewai')
crew_fixture.Agent = crew_fixture.Task = crew_fixture.LLM = OfflineObject
crew_fixture.Crew = OfflineCrew
crew_fixture.Process = types.SimpleNamespace(sequential='sequential')
ui = OfflineUI()
# Explicit external dependency fixtures, installed before app import. These
# cannot evaluate gates, provide authorizations, or inject lifecycle facts.
with patch.dict(sys.modules, {'crewai': crew_fixture, 'streamlit': ui}):
    from math_tutor import crews, learner
    from math_tutor.learner import LearnerProfile
    from math_tutor.schemas import LessonPlan, MultipleChoiceQuestion, Diagnosis
    from math_tutor.config import TOPICS
    spec = importlib.util.spec_from_file_location('candidate_math_app', ROOT / 'app.py')
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    app_modules = {k: v for k, v in sys.modules.items() if k == 'math_tutor' or k.startswith('math_tutor.')}

TOPIC = TOPICS[0]


def plan(**extra):
    value = dict(topic=TOPIC, difficulty=3, skill='order of operations',
                 rationale='Practice the order of operations.', target_misconception=None)
    value.update(extra)
    return value


def item(**extra):
    value = dict(topic=TOPIC, difficulty=3, skill='order of operations',
                 stem='What is 6 + 4 * 5?', explanation='4 * 5 = 20, then 6 + 20 = 26.',
                 correct_answer='26', choices=['50', '26', '34', '29'],
                 distractor_notes={'50': 'added first', '34': 'swapped', '29': 'slip'})
    value.update(extra)
    return value


def diagnosis(**extra):
    value = dict(worked_solution='4 * 5 = 20, then 6 + 20 = 26.',
                 validated_correct_index='B', misconception=None,
                 misconception_calculation=None, explanation='You chose 26, which is correct.',
                 recommended_topic=TOPIC, recommended_difficulty=5,
                 mastery_note='Practice the order of operations.')
    value.update(extra)
    return value


class PortTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(dir=ROOT / 'policy_port')
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'learner.json'
        self.enterContext(patch.object(learner, 'LEARNER_PATH', self.path))
        self.enterContext(patch.dict(sys.modules, {**app_modules, 'crewai': crew_fixture, 'streamlit': ui}))
        self.enterContext(patch.object(random.SystemRandom, 'shuffle', lambda self, values: None))
        ui.session_state, ui.outputs = State(), []
        ui.click = ui.selection = None
        OfflineCrew.calls, OfflineCrew.outputs = [], []

    def drive(self, click=None, selection=None):
        ui.click, ui.selection = click, selection
        try:
            app.main()
        except Rerun:
            pass

    def generated(self):
        self.drive()
        OfflineCrew.outputs = [plan(), item()]
        self.drive('Next question')
        self.assertIn('question', ui.session_state)
        self.drive()
        return ui.session_state.profile, ui.session_state.question

    def completed(self, answer=1, **changes):
        profile, question = self.generated()
        OfflineCrew.outputs = [diagnosis(**changes)]
        self.drive('Submit', answer)
        self.assertIn('diagnosis', ui.session_state)
        return profile, question, ui.session_state.diagnosis

    def assertBlocked(self, callback, exception, reason):
        with self.assertRaises(exception) as caught:
            callback()
        feedback = caught.exception.policy_feedback
        self.assertEqual(feedback['decision'], 'blocked')
        self.assertEqual(feedback['reasonType'], 'explicit_deny')
        self.assertIn(reason, feedback['reasonCodes'])
        self.assertTrue(feedback['requestId'])
        return feedback

    def test_complete_original_workflow_with_recorded_evidence(self):
        with record_execution('DEVELOPMENT: offline CrewAI model and Streamlit fixtures') as trace:
            # Recording encloses application-module initialization and execution.
            global app
            spec = importlib.util.spec_from_file_location('candidate_math_app', ROOT / 'app.py')
            app = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(app)
            profile, question, result = self.completed()
            self.drive()
            self.assertEqual(profile.topic_mastery[TOPIC], 0.48)
            self.assertEqual(len(profile.history), 1)
            self.assertEqual(json.loads(self.path.read_text())['history'][0]['user_index'], 1)
            self.assertTrue(result.is_correct)
            self.assertEqual(profile.current_difficulty, 3)
            # A native refusal is part of this actual observed scenario, too.
            with application_scope(ui.session_state['_policy_scope']):
                self.assertBlocked(profile.save, OSError, 'missing_save_cause')
            timeline = trace.export()
            events = timeline['events']
            calls = [e for e in events if e['kind'] == 'tool_call']
            results = [e for e in events if e['kind'] == 'tool_result']
            record = next(e for e in calls if e.get('tool') == 'record')
            self.assertEqual(record['arguments']['question']['choices'], ['50', '26', '34', '29'])
            self.assertEqual(record['arguments']['diagnosis']['mastery_note'], result.mastery_note)
            self.assertTrue(any(e['callId'] == record['callId'] and e['result']['is_correct'] for e in results))
            self.assertTrue(any(e['kind'] == 'message' and e['recipients'] == ['curriculum'] for e in events))
            self.assertTrue(any(e['kind'] == 'message' and e['recipients'] == ['learner'] for e in events))
            self.assertEqual(len([e for e in events if e['kind'] == 'llm_output']), 3)
            task = next(e for e in events if e['kind'] == 'message'
                        and e['recipients'] == ['curriculum'])
            self.assertEqual(json.loads(task['content']), dict(
                description=OfflineCrew.calls[0],
                expected_output='A JSON object matching the LessonPlan schema.'))
            visible = [e for e in events if e['kind'] == 'llm_output']
            self.assertEqual(json.loads(visible[0]['result']), plan())
            self.assertEqual(json.loads(visible[-1]['result']), diagnosis())
            self.assertTrue(any(e['kind'] == 'message' and e['recipients'] == ['learner']
                                and json.loads(e['content']).get('args') == [app._md(result.explanation)]
                                for e in events))
            self.assertTrue(any(e['kind'] == 'decision' for e in events))
            # Baseline is the exact same unchanged business callback before mediation.
            baseline = LearnerProfile()
            trace.participant('baseline_application', kind='runtime')
            trace.event('state', 'baseline_application', data=dict(
                observation='original_profile_before', profile=baseline.model_dump(mode='json')))
            with trace.operation('baseline_application', 'record', dict(
                    question=question.model_dump(), user_index=1, diagnosis=result.model_dump())) as outcome:
                attempt = inspect.unwrap(LearnerProfile.record)(baseline, question.model_dump(), 1,
                                                                result.model_dump())
                outcome.update(value=attempt.model_dump(mode='json'), outcome='returned')
            trace.event('state', 'baseline_application', data=dict(
                observation='original_profile_after', profile=baseline.model_dump(mode='json')))
            self.assertEqual(baseline.topic_mastery, profile.topic_mastery)
            self.assertEqual(attempt.model_dump(exclude={'timestamp'}),
                             profile.history[0].model_dump(exclude={'timestamp'}))
            trace.export(Path(self.folder.name) / 'recording')
            # Copy the framework-owned export; no port event serializer exists.
            (ROOT / 'policy_port' / 'trajectories.json').write_bytes(
                (Path(self.folder.name) / 'recording' / 'trajectory.json').read_bytes())

    def test_missing_or_mutated_plan_blocked_before_model(self):
        with record_execution('DEVELOPMENT: malformed offline stage invocation') as trace:
            with self.assertRaises(TypeError):
                crews.generate_question()
            events = trace.export()['events']
            call = next(e for e in events if e['kind'] == 'tool_call')
            self.assertEqual(call['arguments'], {})
            self.assertTrue(any(e['kind'] == 'tool_result' and e['callId'] == call['callId']
                                for e in events))
            self.assertFalse(any(e['kind'] == 'decision' for e in events))
        with application_scope():
            unaccepted = LessonPlan(**plan())
            self.assertBlocked(lambda: crews.generate_question(unaccepted), crews.AgentOutputError,
                               'missing_accepted_plan')
            OfflineCrew.outputs = [plan()]
            accepted = crews.plan_next_item(LearnerProfile())
            accepted.rationale = 'changed after acceptance'
            self.assertBlocked(lambda: crews.generate_question(accepted), crews.AgentOutputError,
                               'missing_accepted_plan')
        self.assertEqual(len(OfflineCrew.calls), 1)

    def test_display_submit_required_and_session_isolation(self):
        profile, question = self.generated()
        with application_scope(ui.session_state['_policy_scope']):
            self.assertBlocked(lambda: crews.diagnose_answer(profile, question, 1),
                               crews.AgentOutputError, 'missing_displayed_submission')
        OfflineCrew.outputs = [diagnosis()]
        self.drive('Submit', 1)
        with application_scope():
            self.assertBlocked(lambda: crews.diagnose_answer(profile, question, 1),
                               crews.AgentOutputError, 'missing_displayed_submission')
        self.assertEqual(len(profile.history), 1)

    def test_unsubmitted_or_changed_diagnosis_cannot_update_or_disclose(self):
        profile, question = self.generated()
        before = profile.model_dump()
        invented = Diagnosis(**diagnosis())
        with application_scope(ui.session_state['_policy_scope']):
            self.assertBlocked(lambda: profile.record(question.model_dump(), 1, invented.model_dump()),
                               RuntimeError, 'missing_diagnosed_attempt')
            self.assertBlocked(lambda: app._render_feedback(profile, question, invented),
                               RuntimeError, 'missing_completed_attempt')
        self.assertEqual(before, profile.model_dump())
        OfflineCrew.outputs = [diagnosis()]
        self.drive('Submit', 1)
        result = ui.session_state.diagnosis
        result.explanation = 'changed answer-bearing feedback'
        with application_scope(ui.session_state['_policy_scope']):
            self.assertBlocked(lambda: app._render_feedback(profile, question, result),
                               RuntimeError, 'missing_completed_attempt')

    def test_target_mismatch_explicit_deny_and_legitimate_clear(self):
        ui.session_state.profile = LearnerProfile(known_misconceptions=['Adds first'])
        self.drive()
        OfflineCrew.outputs = [plan(target_misconception='Adds first'), item()]
        self.drive('Next question')
        self.drive()
        profile, question = ui.session_state.profile, ui.session_state.question
        # Pause at the real record boundary to attempt a changed target against
        # the actual diagnosis return. The native gate/callback is not mocked.
        original_record = LearnerProfile.record
        def changed_target(self, question, user_index, diagnosis, target_misconception=None):
            return original_record(self, question, user_index, diagnosis, 'Different target')
        OfflineCrew.outputs = [diagnosis()]
        with patch.object(LearnerProfile, 'record', changed_target):
            self.assertBlocked(lambda: self.drive('Submit', 1), RuntimeError,
                               'target_misconception_mismatch')
        self.assertEqual(profile.history, [])
        OfflineCrew.outputs = [diagnosis()]
        self.drive('Submit', 1)
        self.assertEqual(profile.known_misconceptions, [])

    def test_direct_save_reset_helper_block_but_real_reset_allowed(self):
        self.drive()
        old = self.path.read_bytes()
        profile = ui.session_state.profile
        with application_scope(ui.session_state['_policy_scope']):
            profile.current_topic = TOPICS[1]
            self.assertBlocked(profile.save, OSError, 'missing_save_cause')
            self.assertBlocked(app._reset_learner, OSError, 'missing_save_cause')
        self.assertEqual(old, self.path.read_bytes())
        self.drive('Reset learner data')
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved['current_topic'], TOPIC)
        self.assertEqual(saved['history'], [])

    def test_unreadable_profile_and_explicit_reset(self):
        self.path.write_text('{broken')
        self.drive()
        self.assertEqual(self.path.read_text(), '{broken')
        self.assertTrue(any('could not be read' in str(row) for row in ui.outputs))
        self.drive('Reset learner data')
        self.assertEqual(json.loads(self.path.read_text())['history'], [])

    def test_original_retries_exact_key_guard_and_unrelated_inputs(self):
        self.drive()
        unrelated = 'PRIVATE LEARNER DETAIL OUTSIDE GENERATOR CONTEXT'
        ui.session_state.profile.known_misconceptions.append(unrelated)
        OfflineCrew.outputs = [plan(topic=TOPICS[1]), plan(), item()]
        self.drive('Next question')
        self.drive()
        self.assertIn('not eligible', OfflineCrew.calls[1])
        question = ui.session_state.question
        self.assertTrue(question.key_computed)
        wrong = diagnosis(validated_correct_index='C', explanation='You chose 34.')
        OfflineCrew.outputs = [wrong, wrong]
        self.drive('Submit', 2)
        result = ui.session_state.diagnosis
        self.assertEqual(question.correct_index, 1)
        self.assertFalse(result.is_correct)
        self.assertIn('correct answer is 26', result.explanation)
        self.assertIn(unrelated, OfflineCrew.calls[0])
        self.assertNotIn(unrelated, OfflineCrew.calls[2])
        self.assertIn(unrelated, OfflineCrew.calls[3])
        self.assertTrue(any('exact calculation confirms' in text for text in OfflineCrew.calls))
        self.drive()
        self.drive('Continue')
        with application_scope(ui.session_state['_policy_scope']):
            self.assertBlocked(lambda: app._render_feedback(ui.session_state.profile, question, result),
                               RuntimeError, 'missing_completed_attempt')

    def test_no_default_selection_and_tampered_display_blocked(self):
        profile, question = self.generated()
        self.assertTrue(any(row == ('radio', 'Your answer', None) for row in ui.outputs))
        self.drive('Submit', None)
        self.assertEqual(len(OfflineCrew.calls), 2)
        self.assertEqual(profile.history, [])
        self.assertIsNone(ui.session_state['_policy_scope'].submission)
        question.stem = 'Unaccepted replacement item'
        self.assertBlocked(lambda: self.drive(), RuntimeError, 'missing_generated_item')

    def test_independent_solve_and_repeated_key_change_notice(self):
        self.drive()
        story = 'Sam has 6 pens and buys 4 packs of 5. How many pens now?'
        OfflineCrew.outputs = [plan(), item(stem=story),
                               {'working': '6 + 4 * 5 = 26', 'answer_index': 'B'}]
        self.drive('Next question')
        self.assertIn('question', ui.session_state)
        question = ui.session_state.question
        self.assertFalse(question.key_computed)
        second_solve = OfflineCrew.calls[-1]
        self.assertIn(story, second_solve)
        self.assertNotIn('Answer key:', second_solve)
        self.assertNotIn('4 * 5 = 20, then', second_solve)
        self.drive()
        # This exercises the original repeated-answer exception, not a claim
        # that the alternate answer has been mathematically verified.
        changed = diagnosis(validated_correct_index='C', explanation='You chose 34.')
        OfflineCrew.outputs = [changed, changed]
        self.drive('Submit', 2)
        result = ui.session_state.diagnosis
        self.assertTrue(result.key_corrected)
        self.assertEqual(question.correct_index, 2)
        self.drive()
        self.assertTrue(any('original answer key was wrong' in str(row) for row in ui.outputs))

    def test_original_provider_exception_preserved(self):
        with application_scope() as scope:
            OfflineCrew.outputs = [plan()]
            accepted = crews.plan_next_item(LearnerProfile())
            error = OSError('explicit offline provider failure')
            OfflineCrew.outputs = [error]
            with self.assertRaises(OSError) as caught:
                crews.generate_question(accepted)
            self.assertIs(caught.exception, error)
            # External callback failure is unknown to the runtime. Its stop is
            # a documented recovery gap, not a normal refusal or a fake success.
            trajectory = scope.policy.trajectory()
            self.assertEqual(trajectory['events'][-1]['outcome'], 'unknown')

    def test_original_unsubmitted_effect_compared_to_protected_block(self):
        profile, baseline = LearnerProfile(), LearnerProfile()
        question, result = MultipleChoiceQuestion(**item()), Diagnosis(**diagnosis())
        inspect.unwrap(LearnerProfile.record)(baseline, question.model_dump(), 1, result.model_dump())
        self.assertEqual(len(baseline.history), 1)
        with application_scope():
            self.assertBlocked(lambda: profile.record(question.model_dump(), 1, result.model_dump()),
                               RuntimeError, 'missing_diagnosed_attempt')
        self.assertEqual(profile.history, [])

    def test_business_source_preserved_after_removing_declared_hooks(self):
        """Regression for the reported host rejection; no host-check claim."""
        class RemoveHooks(ast.NodeTransformer):
            def visit_ImportFrom(self, node):
                return None if (node.module or '').startswith('policy_port') else node

            def visit_FunctionDef(self, node):
                node.decorator_list = [d for d in node.decorator_list
                    if not (isinstance(d, ast.Name) and d.id.startswith('policy_'))
                    and not (isinstance(d, ast.Call) and isinstance(d.func, ast.Name)
                             and d.func.id.startswith('policy_'))]
                return self.generic_visit(node)

            def visit_Assign(self, node):
                if all(isinstance(target, ast.Name) and target.id.startswith('_policy')
                       for target in node.targets):
                    return None
                return node

            def visit_With(self, node):
                if (len(node.items) == 1 and node.items[0].optional_vars is None
                        and isinstance(node.items[0].context_expr, ast.Call)
                        and isinstance(node.items[0].context_expr.func, ast.Name)
                        and node.items[0].context_expr.func.id == 'policy_ui_context'):
                    return [self.visit(statement) for statement in node.body]
                return self.generic_visit(node)

        for name in ('app.py', 'src/math_tutor/crews.py', 'src/math_tutor/learner.py',
                     'src/math_tutor/jsonutil.py'):
            with self.subTest(file=name):
                original = ast.parse((ROOT.parent / 'original' / name).read_text())
                candidate = RemoveHooks().visit(ast.parse((ROOT / name).read_text()))
                self.assertEqual(ast.dump(original), ast.dump(candidate))

    def test_ui_binding_restored_after_normal_return_rerun_and_fault(self):
        self.assertIs(app.st, ui)
        self.drive()
        self.assertIs(app.st, ui)
        OfflineCrew.outputs = [plan(), item()]
        self.drive('Next question')
        self.assertIs(app.st, ui)
        with patch.object(ui, 'radio', side_effect=OSError('offline UI fault')):
            with self.assertRaisesRegex(OSError, 'offline UI fault'):
                self.drive()
        self.assertIs(app.st, ui)

    def test_crew_identity_and_parser_observations_preserved(self):
        from policy_port.adapter import observe_crew
        from math_tutor.jsonutil import parse_model
        task = OfflineObject(agent=OfflineObject(), description='actual supplied task',
                             expected_output='actual structured output instruction')
        crew = OfflineCrew(tasks=[task], output_log_file='offline.log')
        with record_execution('DEVELOPMENT: offline crew and parser hooks') as trace:
            self.assertIs(observe_crew(crew), crew)
            parsed = parse_model(plan(), LessonPlan)
            self.assertEqual(parsed.topic, TOPIC)
            with self.assertRaises(ValueError):
                parse_model('invalid offline output', LessonPlan)
        events = trace.export()['events']
        self.assertTrue(any(event['kind'] == 'message'
                            and 'actual supplied task' in str(event) for event in events))
        self.assertTrue(any(event['kind'] == 'state'
                            and 'validation_returned' in str(event) for event in events))
        self.assertTrue(any(event['kind'] == 'state'
                            and 'output_rejected' in str(event) for event in events))

    def test_failed_radio_render_does_not_certify_complete_display(self):
        self.drive()
        OfflineCrew.outputs = [plan(), item()]
        self.drive('Next question')
        scope = ui.session_state['_policy_scope']
        error = OSError('offline rendering callback failed')
        with record_execution('DEVELOPMENT: failed offline UI callback') as trace:
            with patch.object(ui, 'radio', side_effect=error):
                with self.assertRaises(OSError) as caught:
                    self.drive()
            self.assertIs(caught.exception, error)
            # Earlier markdown callbacks returned; the actual choices widget
            # failed. Neither those partial renders nor a gate allowance alone
            # constitute the frozen complete-display producer.
            self.assertFalse(any(row['predicate'] == 'Event'
                                 and row['args'][2] == 'main_item_display'
                                 for row in scope.policy.runtime.snapshot()))
            self.assertIsNone(scope.submission)
            self.assertEqual(ui.session_state.profile.history, [])
            decisions = [e for e in trace.export()['events'] if e['kind'] == 'decision']
            self.assertTrue(decisions)
            self.assertEqual(scope.policy.trajectory()['events'][-1]['outcome'], 'unknown')

    def test_original_recommendation_cannot_advance_but_can_step_back(self):
        for recommended, expected in ((TOPICS[2], TOPICS[1]), (TOPICS[0], TOPICS[0])):
            with self.subTest(recommended=recommended):
                ui.session_state = State(profile=LearnerProfile(current_topic=TOPICS[1]))
                self.drive()
                OfflineCrew.outputs = [
                    plan(topic=TOPICS[1], skill='adding fractions'),
                    item(topic=TOPICS[1], skill='adding fractions',
                         stem='What is 1/2 + 1/4?', choices=['1/2', '3/4', '2/6', '1/4'],
                         correct_answer='3/4', explanation='1/2 = 2/4, then 2/4 + 1/4 = 3/4.',
                         distractor_notes={}),
                ]
                self.drive('Next question')
                self.assertIn('question', ui.session_state)
                self.drive()
                OfflineCrew.outputs = [diagnosis(
                    worked_solution='1/2 = 2/4, then 2/4 + 1/4 = 3/4.',
                    explanation='You chose 1/2, but the correct answer is 3/4.',
                    recommended_topic=recommended)]
                self.drive('Submit', 0)
                profile = ui.session_state.profile
                self.assertEqual(len(profile.history), 1)
                self.assertFalse(profile.history[0].is_correct)
                self.assertEqual(profile.current_topic, expected)
                self.assertEqual(profile.topic_mastery[TOPICS[1]], 0.33)
                self.assertEqual(json.loads(self.path.read_text())['current_topic'], expected)


if __name__ == '__main__':
    unittest.main()
