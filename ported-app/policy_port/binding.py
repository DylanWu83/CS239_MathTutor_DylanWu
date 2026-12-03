"""Host-generated fixed policy factory. Do not edit."""
from pathlib import Path
from policyweave.enforcement import Policy as _Policy

CONTRACT = {'fields': {'outcome': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}, 'session': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}, 'profile': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}, 'plan': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}, 'item': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}, 'submission': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}, 'response_index': {'cardinality': 'one', 'type': 'number', 'unit': 'choice_index_zero_based', 'observedAt': None}, 'diagnosis': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}, 'result': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}, 'cause': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}, 'target_misconception': {'cardinality': 'one', 'type': 'symbol', 'unit': None, 'observedAt': None}}}
CALLS = {'plan_next_item': {}, 'generate_question': {}, 'diagnose_answer': {'user_index': 'number'}, 'main_item_display': {}, 'main_submission': {}, 'record': {'user_index': 'number'}, 'save': {}, 'load': {}, 'reset_learner_action': {}, 'render_feedback': {}, 'kickoff': {'schema': 'symbol'}, 'run_output_acceptance': {}, 'summary_for_agents': {}, 'recent_stems': {'topic': 'symbol'}}
MECHANISMS = ('capability', 'observations')
INVARIANTS = ()

def make_policy(**options):
    if {'bundle', 'mechanisms', 'invariants', 'observation_contract', 'call_contract'} & options.keys():
        raise ValueError('Cannot override the frozen policy binding.')
    return _Policy(Path(__file__).with_name('rules.dl'), mechanisms=MECHANISMS,
                   invariants=INVARIANTS, observation_contract=CONTRACT, call_contract=CALLS, **options)
