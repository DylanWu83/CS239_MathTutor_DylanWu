"""Host observations and additive mediation for the frozen learning workflow.

Content fingerprints identify immutable versions; they are never policy predicates.
Only the selected scalar fields and opaque associations enter maintained facts.
"""
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from functools import wraps, partial
import hashlib
import inspect
import json
import uuid

from pydantic import BaseModel

from policyweave.enforcement.telemetry import current_trace
from policy_port.binding import make_policy

_SCOPE = ContextVar('math_application_scope', default=None)
_INTENT = ContextVar('math_boundary_intent', default=None)
_AGENT = ContextVar('math_agent_recipient', default=None)
_LOAD_SOURCE = ContextVar('math_load_source', default=None)


def plain(value):
    if isinstance(value, type):
        return value.__name__
    if (isinstance(value, BaseModel)
            and type(value).__module__ in {'math_tutor.schemas', 'math_tutor.learner'}):
        return value.model_dump(mode='json')
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    if isinstance(value, type) or callable(value):
        return getattr(value, '__name__', type(value).__name__)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raw = inspect.getattr_static(value, 'raw', None)
    if isinstance(raw, (str, int, float, bool, list, dict)):
        return plain(raw)
    # Non-JSON dependency handles are identified by public source responsibility.
    # Do not stringify provider/agent internals (which may include configuration).
    role = inspect.getattr_static(value, 'role', None)
    return {'object_type': type(value).__name__,
            **({'role': role} if isinstance(role, str) else {})}


def refusal(action, feedback):
    # A reason is disclosed only for its exact public workflow action, with no
    # additional private reason accompanying it. Structured fields remain useful.
    codes = {
        'generate_question': {'missing_accepted_plan'},
        'main_item_display': {'missing_generated_item'},
        'diagnose_answer': {'missing_displayed_submission'},
        'record': {'missing_diagnosed_attempt', 'target_misconception_mismatch'},
        'save': {'missing_save_cause'},
        'render_feedback': {'missing_completed_attempt'},
    }
    safe = dict(feedback)
    if not set(safe['reasonCodes']).issubset(codes.get(action, set())):
        safe['reasonCodes'] = ['policy_refusal']
    text = json.dumps(safe, sort_keys=True)
    if action == 'save':
        error = OSError(text)
    elif action in ('generate_question', 'diagnose_answer'):
        from math_tutor.crews import AgentOutputError
        error = AgentOutputError(text)
    else:
        # These boundaries have no dedicated recovery branch; preserve exception
        # propagation and report the integration gap, rather than invent a result.
        error = RuntimeError(text)
    error.policy_feedback = safe
    raise error


class Scope:
    def __init__(self):
        self.id = 'session-' + uuid.uuid4().hex
        self.versions = {}
        self.instances = {}
        self.plan = self.profile = self.submission = None
        self.record_event = self.cause = None
        self.main_fn = self.feedback_fn = None
        self.policy = make_policy(before=self.before, after=self.after,
                                  refusal=refusal, trace=True)

    def version(self, kind, value, *, instance=False):
        instance = instance or (kind in {'plan', 'profile', 'item', 'diagnosis'}
                                and isinstance(value, BaseModel))
        if instance:
            self.instances[id(value)] = value  # prevent Python id reuse within scope
        text = json.dumps(plain(value), sort_keys=True, separators=(',', ':'))
        digest = hashlib.sha256(text.encode()).hexdigest()
        key = (kind, id(value) if instance else None, digest)
        return self.versions.setdefault(key, kind + '-' + uuid.uuid4().hex)

    def fields(self, target, values, writer=None):
        def write(facts):
            for name, value in values.items():
                if value is not None:
                    facts.put('Field', target, name, value)
        if writer is not None:
            write(writer)
        else:
            # put joins a staged gate batch when one is active.
            for name, value in values.items():
                if value is not None:
                    self.policy.put('Field', target, name, value)

    def event(self, kind, values, *, identifier=None, outcome='returned'):
        identifier = identifier or 'observation-' + uuid.uuid4().hex
        self.policy.put('Event', identifier, 'application', kind)
        self.fields(identifier, dict(session=self.id, outcome=outcome, **values))
        trace = current_trace()
        if trace:
            trace.event('state', 'application', data=dict(
                observation=kind, eventId=identifier, outcome=outcome,
                **plain(values)))
        return identifier

    def before(self, context):
        # The runtime supplies request identity before evaluation; inputs describe
        # this actual call, never historical execution or an approval claim.
        values = _INTENT.get()
        if values is None:
            values = {}
        self.fields(context['request']['id'], dict(session=self.id, **values),
                    writer=context['facts'])

    def after(self, context, result):
        action = context['request']['event']
        values = dict(_INTENT.get() or {})
        values.pop('target_misconception', None)
        if action == 'generate_question':
            values['item'] = self.version('item', result)
            self.plan = values.get('plan')
        elif action == 'diagnose_answer':
            values['diagnosis'] = self.version('diagnosis', result)
            values['result'] = self.version('item', _MUTATING_ITEM.get())
        elif action == 'record':
            previous = values.get('profile')
            values['profile'] = self.version('profile', _RECORD_PROFILE.get(), instance=True)
            if previous is not None and previous != values['profile']:
                self.policy.delete('Field', context['request']['id'], 'profile', previous)
            values['result'] = self.version('attempt', result)
        elif action == 'main_item_display' and not _DISPLAY_COMPLETE.get():
            return plain(result)
        identifier = self.event(action, values, identifier=context['request']['id'])
        if action == 'record':
            self.record_event = identifier
        if action == 'save':
            self.cause = None
        return plain(result)


_MUTATING_ITEM = ContextVar('math_mutating_item', default=None)
_RECORD_PROFILE = ContextVar('math_record_profile', default=None)
_DISPLAY_COMPLETE = ContextVar('math_display_complete', default=False)
_RECORD_INPUTS = ContextVar('math_record_inputs', default=None)


@contextmanager
def application_scope(scope=None):
    """Application-owned execution scope; this does not create learner actions."""
    scope = scope or Scope()
    token = _SCOPE.set(scope)
    trace = current_trace()
    if trace:
        trace.participant('application', kind='runtime')
        trace.participant('learner', kind='user')
        trace.participant('local_storage', kind='environment')
    try:
        yield scope
    finally:
        _SCOPE.reset(token)


def capture_original(returned, fn, args, kwargs):
    """Preserve original object/exception while the native reply uses JSON."""
    try:
        value = fn(*args, **kwargs)
        returned['value'] = value
        return value
    except BaseException as error:
        returned['error'] = error
        raise


def observed(action, gate=False):
    def decorate(fn):
        signature = inspect.signature(fn)
        @wraps(fn)
        def wrapped(*args, **kwargs):
            scope = _SCOPE.get()
            if scope is None:
                with application_scope():
                    return wrapped(*args, **kwargs)
            trace = current_trace()
            # Observe the supplied arguments before signature validation too.
            # The known source signatures have ordinary named parameters; keep
            # malformed/duplicate positional calls intact in an explicit pair.
            supplied = dict(zip(signature.parameters, args))
            if len(args) > len(signature.parameters) or supplied.keys() & kwargs.keys():
                supplied = dict(args=args, kwargs=kwargs)
            else:
                supplied.update(kwargs)
            monitor = trace.operation('application', action, plain(supplied)) if trace else nullcontext({})
            with monitor as captured:
                bound = signature.bind(*args, **kwargs)
                bound.apply_defaults()
                a = bound.arguments
                values = {}
                parameters = {}
                profile = a.get('profile', a.get('self'))
                if profile is not None:
                    values['profile'] = scope.version('profile', profile, instance=True)
                if action == 'plan_next_item':
                    scope.profile = values['profile']
                if action == 'generate_question':
                    values.update(profile=scope.profile, plan=scope.version('plan', a['plan'], instance=True))
                if action in ('diagnose_answer', 'record', 'render_feedback'):
                    values.update(item=scope.version('item', a['question']),
                                  submission=scope.submission)
                if action in ('record', 'render_feedback'):
                    values.update(diagnosis=scope.version('diagnosis', a['diagnosis']))
                if action == 'record':
                    projection = _RECORD_INPUTS.get()
                    if projection is not None:
                        source_item, source_diagnosis = projection
                        if plain(source_item) == a['question']:
                            values['item'] = scope.version('item', source_item)
                        if plain(source_diagnosis) == a['diagnosis']:
                            values['diagnosis'] = scope.version('diagnosis', source_diagnosis)
                if action == 'record':
                    values.update(plan=scope.plan, target_misconception=a['target_misconception'])
                if action == 'save':
                    # Select causes only from the actual unchanged caller. In
                    # load(), this statement is reached exclusively after the
                    # observed absent-file branch constructed this profile.
                    caller = inspect.currentframe().f_back
                    load_source = _LOAD_SOURCE.get()
                    if (load_source is not None
                            and caller.f_code is load_source.__code__
                            and caller.f_locals.get('profile') is profile):
                        observe_load_absent(profile)
                    elif (scope.main_fn is not None
                          and caller.f_code is scope.main_fn.__code__
                          and caller.f_locals.get('profile') is profile):
                        record_save_cause(profile)
                    values['cause'] = scope.cause
                if 'user_index' in a:
                    parameters['user_index'] = a['user_index']
                token = _INTENT.set(values)
                item_token = _MUTATING_ITEM.set(a.get('question'))
                profile_token = _RECORD_PROFILE.set(profile)
                agent_token = None
                load_token = _LOAD_SOURCE.set(fn) if action == 'load' else None
                if action == 'run_output_acceptance':
                    # Actual factory identity selected in source, not role-name inference.
                    from math_tutor import crews
                    roles = {crews.curriculum_agent: 'curriculum', crews.question_agent: 'question_generator',
                             crews.diagnostic_agent: 'diagnostic'}
                    agent_token = _AGENT.set(roles.get(a['make_agent'], 'unidentified_agent'))
                    caller = inspect.currentframe().f_back
                    if (trace and caller.f_code is inspect.unwrap(crews.plan_next_item).__code__):
                        trace.event('state', 'application', data=dict(
                            observation='curriculum_options_supplied',
                            eligible_topics=plain(caller.f_locals['eligible']),
                            options=caller.f_locals['options']))
                try:
                    # Keep the unchanged candidate function local in the native
                    # gate frame, including when blocked before body execution.
                    returned = {}
                    if action == 'run_output_acceptance':
                        # Observe the supplied validation callback without
                        # changing the original runner's body or retry loop.
                        bound.arguments['check'] = observe_validation(a['check'])
                        callback = partial(capture_original, returned, fn,
                                           bound.args, bound.kwargs)
                    else:
                        callback = partial(capture_original, returned, fn, args, kwargs)
                    previous_feedback = scope.feedback_fn
                    if action == 'render_feedback':
                        scope.feedback_fn = fn
                    try:
                        if gate and action != 'render_feedback':
                            scope.policy.call('application', action, parameters, callback)
                            result = returned['value']
                        else:
                            with ui_context(fn.__globals__) if action == 'render_feedback' else nullcontext():
                                result = callback()
                    finally:
                        scope.feedback_fn = previous_feedback
                    if action == 'diagnose_answer':
                        observe_record_inputs(a['question'], result)
                    if not gate:
                        result_handle = scope.version('result', result)
                        event_values = dict(values, result=result_handle)
                        if action == 'plan_next_item':
                            scope.plan = scope.version('plan', result, instance=True)
                            event_values['plan'] = scope.plan
                            scope.fields(scope.plan, {'target_misconception': result.target_misconception})
                        elif action == 'load':
                            event_values['profile'] = scope.version('profile', result, instance=True)
                        scope.event(action, event_values)
                    if action == 'kickoff' and trace:
                        trace.model_output(_AGENT.get() or 'unidentified_agent', plain(result),
                                           stage=a['schema'])
                    if trace and action in {'save', 'record'}:
                        trace.event('state', 'local_storage' if action == 'save' else 'application',
                                    data=dict(observation=action + '_confirmed', profile=plain(profile)))
                    captured.update(value=plain(result), outcome='returned')
                    return result
                except BaseException as exc:
                    if action == 'load':
                        try:
                            scope.event('load', {}, outcome='failed')
                        except Exception as recording_error:
                            if trace:
                                trace.event('state', 'application', data=dict(
                                    observation='load_failure_observation_unavailable',
                                    errorType=type(recording_error).__name__))
                    if trace:
                        trace.event('state', 'application', data=dict(observation=action,
                                    outcome='failed', errorType=type(exc).__name__))
                    if 'error' in returned:
                        raise returned['error']
                    raise
                finally:
                    _INTENT.reset(token)
                    _MUTATING_ITEM.reset(item_token)
                    _RECORD_PROFILE.reset(profile_token)
                    if action == 'record':
                        _RECORD_INPUTS.set(None)
                    if agent_token is not None:
                        _AGENT.reset(agent_token)
                    if load_token is not None:
                        _LOAD_SOURCE.reset(load_token)
        return wrapped
    return decorate


def observe_record_inputs(question, diagnosis):
    """Actual diagnosis return before main's unchanged dictionary projections."""
    _RECORD_INPUTS.set((question, diagnosis))


def observe_crew(crew):
    """Observe installed tasks immediately before the unchanged Crew kickoff."""
    for task in crew.tasks:
        observe_task_delivery(task.agent, task, crew)
    trace = current_trace()
    if trace:
        trace.event('state', 'application', data=dict(
            observation='crew_logging_configuration',
            output_log_file=plain(crew.output_log_file)))
    return crew


def observe_task_delivery(agent, task, crew):
    """Actual Task has been installed in the single-agent Crew by original code."""
    trace = current_trace()
    if trace:
        actor = _AGENT.get() or 'unidentified_agent'
        trace.participant(actor, kind='agent')
        trace.message('application', [actor], dict(description=task.description,
                      expected_output=task.expected_output))


def observe_validation(fn):
    if fn is None:
        return None
    @wraps(fn)
    def wrapped(*args, **kwargs):
        trace = current_trace()
        try:
            result = fn(*args, **kwargs)
        except ValueError as error:
            if trace:
                trace.event('state', 'application', data=dict(observation='output_rejected',
                            validator=fn.__name__, reason=str(error)))
            raise
        if trace:
            trace.event('state', 'application', data=dict(observation='validation_returned',
                        validator=fn.__name__))
        return result
    return wrapped


def observe_load_absent(profile):
    scope = _SCOPE.get()
    scope.cause = scope.event('load_absent', dict(
        profile=scope.version('profile', profile, instance=True)), outcome=None)


def observe_submission(question, picked):
    scope = _SCOPE.get()
    if picked is not None:
        scope.submission = scope.event('main_submission', dict(
            item=scope.version('item', question), response_index=int(picked)), outcome='observed')
        trace = current_trace()
        if trace:
            trace.message('learner', ['application'], {'selected_index': int(picked)})


def observe_reset():
    scope = _SCOPE.get()
    scope.cause = scope.event('reset_learner_action', {}, outcome='observed')


def record_save_cause(profile):
    # Installed only at main's original record/save sequence, never in save().
    scope = _SCOPE.get()
    scope.cause = scope.record_event


def reset_item(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        result = fn(*args, **kwargs)
        scope = _SCOPE.get()
        if scope:
            trace = current_trace()
            if trace:
                trace.event('state', 'application', data=dict(
                    observation='workflow_retired', session=scope.id))
            scope.plan = scope.profile = scope.submission = scope.record_event = scope.cause = None
            scope.id = "session-" + uuid.uuid4().hex
        return result
    return wrapped


def main_context(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        import streamlit as streamlit
        scope = streamlit.session_state.get('_policy_scope')
        if scope is None:
            scope = Scope()
            streamlit.session_state['_policy_scope'] = scope
        scope.main_fn = fn
        with application_scope(scope), ui_context(fn.__globals__):
            return fn(*args, **kwargs)
    return wrapped


class UIObserver:
    """Delegate every Streamlit operation; gate actual item rendering callbacks."""
    def __init__(self, module):
        self._module = module

    def __getattr__(self, name):
        original = getattr(self._module, name)
        if name not in {'markdown', 'radio', 'write', 'success', 'error', 'info',
                        'warning', 'caption', 'title', 'subheader', 'progress', 'code',
                        'button', 'set_page_config', 'rerun'}:
            return original
        @wraps(original)
        def invoke(*args, **kwargs):
            frame = inspect.currentframe().f_back
            scope = _SCOPE.get()
            trace = current_trace()
            # Source function and actual local item select the frozen boundary.
            presentation = (scope is not None and scope.main_fn is not None
                            and frame.f_code is scope.main_fn.__code__
                            and frame.f_locals.get('question') is not None
                            and name in {'markdown', 'radio'})
            feedback = (scope is not None and scope.feedback_fn is not None
                        and frame.f_code is scope.feedback_fn.__code__
                        and name not in {'button', 'rerun', 'set_page_config'})
            fn = (scope.feedback_fn if feedback else scope.main_fn) if scope else original
            returned = {}
            callback = partial(capture_original, returned, original, args, kwargs)
            if presentation or feedback:
                action = 'render_feedback' if feedback else 'main_item_display'
                if feedback:
                    values = dict(_INTENT.get() or {})
                else:
                    question = frame.f_locals['question']
                    plan = frame.f_locals.get('plan')
                    values = dict(item=scope.version('item', question),
                                  plan=scope.version('plan', plan, instance=True) if plan else None)
                token = _INTENT.set(values)
                done = _DISPLAY_COMPLETE.set(name == 'radio')
                try:
                    monitor = trace.operation('application', action,
                                              dict(method=name, args=plain(args), kwargs=plain(kwargs))) if trace else nullcontext({})
                    with monitor as captured:
                        scope.policy.call('application', action, {}, callback)
                        result = returned['value']
                        captured.update(value=plain(result), outcome='returned')
                except BaseException:
                    if 'error' in returned:
                        raise returned['error']
                    raise
                finally:
                    _INTENT.reset(token)
                    _DISPLAY_COMPLETE.reset(done)
            else:
                if trace and name == 'rerun':
                    trace.event('state', 'application', data=dict(observation='streamlit_rerun_requested'))
                # Ungated UI/error/sidebar operations remain observable too,
                # including false button results and original callback faults.
                monitor = trace.operation('application', 'streamlit.' + name,
                    dict(args=plain(args), kwargs=plain(kwargs))) if trace else nullcontext({})
                with monitor as captured:
                    result = callback()
                    captured.update(value=plain(result), outcome='returned')
            if trace and name == 'button' and result:
                trace.message('learner', ['application'], dict(button=plain(args[0])))
            if (scope is not None and scope.main_fn is not None
                    and frame.f_code is scope.main_fn.__code__
                    and name == 'button' and result):
                if args[0] == 'Reset learner data':
                    observe_reset()
                elif args[0] == 'Submit':
                    observe_submission(frame.f_locals['question'],
                                       frame.f_locals['picked'])
            if trace:
                trace.message('application', ['learner'], dict(method=name, args=plain(args), kwargs=plain(kwargs)))
            return result
        return invoke


def instrument_ui(module):
    trace = current_trace()
    if trace:
        trace.participant('application', kind='runtime')
        trace.participant('learner', kind='user')
    return UIObserver(module)


@contextmanager
def ui_context(namespace):
    """Temporarily observe the source module's UI binding, including reruns."""
    original = namespace['st']
    namespace['st'] = original if isinstance(original, UIObserver) else instrument_ui(original)
    try:
        yield
    finally:
        namespace['st'] = original


def monitor_callback(name):
    """Observe an unchanged helper; invocation does not manufacture user intent."""
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            trace = current_trace()
            if trace is None:
                return fn(*args, **kwargs)
            with trace.operation('application', name, dict(args=plain(args), kwargs=plain(kwargs))) as result:
                value = fn(*args, **kwargs)
                result.update(value=plain(value), outcome='returned')
                return value
        return wrapped
    return decorate
