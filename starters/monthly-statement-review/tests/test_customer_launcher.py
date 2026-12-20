"""Exercise safe launch persistence and read-only recovery through the SDK boundary."""
import contextlib
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from urllib3.exceptions import ReadTimeoutError
from astraform_platform_client.models.agent_journey_goal_completion_policy import AgentJourneyGoalCompletionPolicy

DIRECTORY = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('banking_customer_launcher', DIRECTORY / 'run-customer.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def legacy_scenario():
    """Keep existing omitted-field compatibility cases independent of newer declarations."""
    scenario = json.loads((DIRECTORY / 'scenario.json').read_text())
    scenario['launchRequestTemplate'].pop('domainId', None)
    scenario['launchRequestTemplate']['completionPolicy']['requireCustomerFinish'] = True
    return scenario


def document(value):
    return SimpleNamespace(to_json=lambda: json.dumps(value))


class CustomerLauncherTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name) / 'run'
        self.sample = self.output.parent / 'legacy-scenario.json'
        self.sample.write_text(json.dumps(legacy_scenario()))
        environment = patch.dict(os.environ, {
            'ASTRAFORM_API_BASE': 'http://platform:8084',
            'BANKING_SAMPLE_FILE': str(self.sample),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.stdout = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.stdout))
        self.stderr = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_bank_error_reports_status_without_customer_path_or_response(self):
        url = "http://bank.example/contexts/private-context"
        response = io.BytesIO(b'{"subject":"private-customer"}')
        error = launcher.HTTPError(url, 422, 'private-reason', {}, response)
        with patch.object(launcher, 'urlopen', side_effect=error), self.assertRaises(SystemExit) as failure:
            launcher.bank_request("PUT", url, {})
        message = str(failure.exception)
        self.assertIn('422', message)
        for value in ('private-context', 'private-customer', 'private-reason'):
            self.assertNotIn(value, message)
        self.assertTrue(response.closed)

    def test_inspection_retries_reads_and_exports_failed_goal_without_any_launch(self):
        condition = {'pointer': '/bankingContext/subjectRef', 'oneOf': ['private-bank-customer']}
        run = {'runId': 'run-1', 'status': 'FAILED', 'metadata': {'nativeProgress': {
            'goal': {'status': 'ABANDONED', 'lastExchangeDigest': 'private-exchange',
                     'achievementEvidence': {'matchedConditions': [condition]}},
            'stopReason': 'GOAL_ABANDONED'}}}
        ledger = {'events': [{'eventId': 'private-bank-event'}]}
        reads = MagicMock()
        reads.get_simulation_run.side_effect = [ReadTimeoutError(None, '/run', 'slow'), document(run)]
        reads.inspect_simulation_run_ledger.return_value = document(ledger)
        reads.get_simulation_run_evidence_export_readiness_with_http_info.return_value = SimpleNamespace(status_code=204)
        reads.export_simulation_run_evidence.return_value = b'actual-export-bytes'
        with patch.object(launcher.evidence, 'SimulationRunsApi', return_value=reads), \
                patch.object(launcher, 'launch') as launch, patch.object(launcher.evidence.time, 'sleep'):
            code = launcher.main(['--inspect', 'run-1', '--output', str(self.output)])
        self.assertEqual(0, code)  # A failed simulation goal is a recorded result, not a CLI failure.
        launch.assert_not_called()
        self.assertEqual(run, json.loads((self.output / 'run.json').read_text()))
        self.assertEqual(ledger, json.loads((self.output / 'ledger.json').read_text()))
        self.assertEqual(b'actual-export-bytes', (self.output / 'evidence.zip').read_bytes())
        summary, _ = json.JSONDecoder().raw_decode(self.stdout.getvalue().lstrip())
        self.assertEqual({'runId': run['runId'], 'status': 'FAILED',
                          'goal': {'status': 'ABANDONED'}, 'stopReason': 'GOAL_ABANDONED'}, summary)
        console = self.stdout.getvalue() + self.stderr.getvalue()
        for detail in (condition['pointer'], condition['oneOf'][0], 'private-exchange', 'private-bank-event'):
            self.assertNotIn(detail, console)

    def test_repeated_read_failures_stop_after_three_attempts(self):
        reads = MagicMock()
        reads.get_simulation_run.side_effect = ReadTimeoutError(None, '/run', 'unavailable')
        with patch.object(launcher.evidence, 'SimulationRunsApi', return_value=reads), \
                patch.object(launcher, 'launch') as launch, patch.object(launcher.evidence.time, 'sleep'):
            with self.assertRaises(ReadTimeoutError):
                launcher.main(['--inspect', 'run-1', '--output', str(self.output), '--wait'])
        launch.assert_not_called()
        self.assertEqual(3, reads.get_simulation_run.call_count)
        reads.export_simulation_run_evidence.assert_not_called()

    def test_wait_deadline_keeps_run_for_read_only_resumption(self):
        reads = MagicMock()
        reads.get_simulation_run.return_value = document({'runId': 'run-1', 'status': 'RUNNING'})
        clock = [0.0]
        def advance(seconds):
            clock[0] += seconds
        with patch.object(launcher.evidence, 'SimulationRunsApi', return_value=reads), \
                patch.object(launcher, 'launch') as launch, \
                patch.object(launcher.evidence.time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(launcher.evidence.time, 'sleep', side_effect=advance):
            code = launcher.main(['--inspect', 'run-1', '--wait', '--timeout', '5', '--output', str(self.output)])
        self.assertEqual(3, code)
        launch.assert_not_called()
        reads.export_simulation_run_evidence.assert_not_called()
        self.assertEqual('RUNNING', json.loads((self.output / 'run.json').read_text())['status'])
        self.assertEqual('run-1', json.loads((self.output / 'manifest.json').read_text())['runId'])

    def test_uncertain_launch_response_keeps_exact_requests_and_refuses_relaunch(self):
        digest = 'sha256:' + 'a' * 64
        capabilities = {'bindingKey': 'banking', 'bindingRevision': 'v1', 'bindingDigest': digest,
                        'tools': [{'name': 'get_customer_accounts', 'descriptorDigest': digest,
                                   'inputSchemaDigest': digest, 'outputSchemaDigest': digest,
                                   'effectClass': 'READ_ONLY', 'scope': 'CUSTOMER_CONTEXT'}]}
        catalog = MagicMock()
        catalog.create_agent_definition.return_value = document({'definition': {
            'catalogAgentId': '8587236c-2854-462b-9fc5-d3c1d9128422',
            'draftVersion': 0, 'draftSpecDigest': digest}})
        catalog.publish_agent_definition.return_value = document({'revision': {
            'catalogRevisionId': 'd1d5e648-a161-416a-9db2-89e7b88b7425', 'catalogDefinitionDigest': digest}})
        events = MagicMock()
        events.inspect_public_customer_mcp_capabilities.return_value = document(capabilities)
        def seed(*_args):
            session = json.loads((self.output / 'session.json').read_text())
            self.assertTrue(session['scenario']['catalogDraftRequest']['requestId'])
            self.assertTrue(session['scenario']['launchRequestTemplate']['requestId'])
        # This persistence test uses the published-compatible omitted policy.
        scenario = legacy_scenario()
        scenario['launchRequestTemplate']['completionPolicy'].pop('requireCustomerFinish')
        ordinary = self.output.parent / 'ordinary.json'
        ordinary.write_text(json.dumps(scenario))
        journeys = MagicMock()
        def uncertain(request, *, _request_timeout):
            saved = json.loads((self.output / 'launch-request.json').read_text())
            self.assertIsInstance(request, launcher.AgentJourneyLaunchRequest)
            with launcher.ApiClient() as client:
                self.assertEqual(saved, client.sanitize_for_serialization(request))
            self.assertEqual(str(request.request_id), saved['requestId'])
            self.assertTrue((self.output / 'created.json').exists())
            self.assertTrue((self.output / 'published.json').exists())
            raise ReadTimeoutError(None, '/launch', 'response unknown')
        journeys.launch_agent_journey.side_effect = uncertain
        with patch.dict(os.environ, {'BANKING_SAMPLE_FILE': str(ordinary)}), \
                patch.object(launcher, 'AgentCatalogApi', return_value=catalog), \
                patch.object(launcher, 'SimulationEventsApi', return_value=events), \
                patch.object(launcher, 'AgentJourneysApi', return_value=journeys), \
                patch.object(launcher, 'bank_request', side_effect=seed) as bank:
            with self.assertRaises(ReadTimeoutError):
                launcher.main(['--output', str(self.output)])
            saved = (self.output / 'launch-request.json').read_bytes()
            with self.assertRaisesRegex(ValueError, 'not empty'):
                launcher.main(['--output', str(self.output)])
        bank.assert_called_once()
        journeys.launch_agent_journey.assert_called_once()
        self.assertEqual(saved, (self.output / 'launch-request.json').read_bytes())
        self.assertNotIn(json.loads(saved)['toolContexts'][0]['contextRef'], self.stdout.getvalue())

    def test_invalid_finish_policy_stops_before_seed_or_catalog_writes(self):
        for value in (None, "true", "false", 1, 0, 1.0, [], {}, [True]):
            with self.subTest(value=value):
                scenario = legacy_scenario()
                scenario['launchRequestTemplate']['completionPolicy']['requireCustomerFinish'] = value
                invalid = self.output.parent / 'invalid.json'
                invalid.write_text(json.dumps(scenario))
                catalog = MagicMock()
                with patch.dict(os.environ, {'BANKING_SAMPLE_FILE': str(invalid)}), \
                        patch.object(launcher, 'AgentCatalogApi', return_value=catalog), \
                        patch.object(launcher, 'bank_request') as bank, \
                        patch.object(launcher, 'AgentJourneysApi') as journeys:
                    with self.assertRaisesRegex(ValueError, 'must be a Boolean'):
                        launcher.main(['--output', str(self.output)])
                bank.assert_not_called()
                catalog.create_agent_definition.assert_not_called()
                catalog.publish_agent_definition.assert_not_called()
                journeys.assert_not_called()
                self.assertFalse(self.output.exists())

    def prepare_capabilities(self, binding="banking"):
        digest = 'sha256:' + 'a' * 64
        return {'bindingKey': binding, 'bindingRevision': 'actual-v3', 'bindingDigest': digest,
                'tools': [{'name': 'get_customer_accounts', 'descriptorDigest': digest,
                           'inputSchemaDigest': digest, 'outputSchemaDigest': digest,
                           'effectClass': 'READ_ONLY', 'scope': 'CUSTOMER_CONTEXT'}]}

    def test_discovery_retries_only_transient_unavailability_and_never_seeds_on_failure(self):
        transient = {'code': 'MCP_CAPABILITIES_UNAVAILABLE', 'retryable': True}
        capacity = {'code': 'MCP_TOOL_CAPACITY_UNAVAILABLE', 'retryable': True}
        cases = [(503, transient, 3), (503, {'error': json.dumps(capacity)}, 3),
                 (503, {**capacity, 'retryable': False}, 1), (503, {'code': capacity['code']}, 1),
                 (503, {**transient, 'retryable': 'true'}, 1), (503, {'error': 'not JSON'}, 1),
                 (503, {**transient, 'code': 'MCP_TOOL_NOT_READ_ONLY'}, 1), (403, transient, 1)]
        for status, error, attempts in cases:
            events = MagicMock()
            events.inspect_public_customer_mcp_capabilities.side_effect = launcher.ApiException(
                status=status, body=json.dumps(error))
            with self.subTest(status=status, error=error), \
                    patch.object(launcher, 'SimulationEventsApi', return_value=events), \
                    patch.object(launcher, 'bank_request') as bank, \
                    patch.object(launcher, 'AgentCatalogApi') as catalog, \
                    patch.object(launcher.time, 'sleep') as pause, self.assertRaises(launcher.ApiException):
                launcher.main(['--output', str(self.output)])
            bank.assert_not_called()
            self.assertEqual(attempts, events.inspect_public_customer_mcp_capabilities.call_count)
            self.assertEqual(attempts - 1, pause.call_count)
            if attempts == 3:
                first, second = [call.args[0] for call in pause.call_args_list]
                self.assertTrue(0 < first <= 5 < second <= 10)
            catalog.assert_not_called()
            self.assertFalse(any(self.output.iterdir()))

    def test_bound_quarter_preflights_before_bank_seed_and_keeps_the_pin_out_of_customer_inputs(self):
        pin = dict(scenario=dict(id="monthly-statement-review", revision="1"),
                   profile=dict(id="statement-policy", version="1"),
                   profileDigest="sha256:" + "b" * 64, bindingRef="statements-4")
        options = ["--prepare-only", "--output", str(self.output)]
        with patch.dict(os.environ, ASTRAFORM_EVALUATION_TOKEN="launcher",
                        ASTRAFORM_EVALUATION_BINDING=json.dumps(pin), BANKING_SAMPLE_FILE=str(DIRECTORY / "scenario.json")), \
                patch.object(launcher, "bank_request", return_value={"seeded": True}) as bank, \
                patch.object(launcher, "SimulationEventsApi") as events, patch.object(launcher, "AgentCatalogApi") as catalog:
            with patch.object(launcher.AgentJourneyLaunchRequest, "model_fields", {}):
                with self.assertRaisesRegex(ValueError, "customer image"):
                    launcher.main(options)
                bank.assert_not_called()
            from astraform_platform_client.models.journey_evaluation_binding import JourneyEvaluationBinding
            with patch("astraform_platform_client.api.journey_evaluations_api.JourneyEvaluationsApi.get_journey_evaluation_binding"
                       ) as preflight:
                preflight.return_value = JourneyEvaluationBinding.from_dict(pin | {"profileDigest": "sha256:" + "c" * 64})
                with self.assertRaisesRegex(ValueError, "differs"):
                    launcher.main(options)
                events.assert_not_called()
                catalog.assert_not_called()
                bank.assert_not_called()
                preflight.return_value = JourneyEvaluationBinding.from_dict(pin)
                events.return_value.inspect_public_customer_mcp_capabilities.return_value = document(self.prepare_capabilities())
                self.assertEqual(0, launcher.main(options))
                prepared = json.loads((self.output / "prepared-scenario.json").read_text())
                self.assertEqual(pin, prepared["launch"]["evaluationBinding"])
                self.assertNotIn("evaluationBinding", json.dumps(prepared["catalog"]))
                self.assertNotIn("evaluationBinding", json.dumps(bank.call_args.args[2]))
                self.assertNotIn("launcher", (self.output / "session.json").read_text())

    def test_prepare_only_emits_java_scenario_with_exact_grants_and_no_catalog_or_journey_writes(self):
        sample = legacy_scenario()
        sample['catalogDraftRequest']['draft']['tools'][0]['maxCalls'] = 3
        sample['launchRequestTemplate']['completionPolicy']['requireCustomerFinish'] = True
        selected = self.output.parent / 'monthly.json'
        selected.write_text(json.dumps(sample))
        capabilities = self.prepare_capabilities('banking-scoped')
        events = MagicMock()
        events.inspect_public_customer_mcp_capabilities.return_value = document(capabilities)
        def seed(method, url, body):
            session = json.loads((self.output / 'session.json').read_text())
            self.assertEqual(sample['bankCustomerSeed'], body)
            self.assertTrue(session['scenario']['catalogDraftRequest']['requestId'])
            self.assertTrue(session['scenario']['launchRequestTemplate']['requestId'])
            self.assertEqual('PUT', method)
            self.assertTrue(url.endswith('/contexts/prepared%2Fcontext/customers/customer-z'))
            return {'seeded': True}
        with patch.dict(os.environ, {'BANKING_SAMPLE_FILE': str(selected),
                                    'BANKING_CUSTOMER_BINDING_KEY': 'banking-scoped',
                                    'BANKING_DOMAIN_BINDING_KEY': 'banking-native',
                                    'BANKING_CONTEXT_REF': 'prepared/context',
                                    'BANKING_SUBJECT_REF': 'customer-z',
                                    'BANKING_PARTNER_TARGET_AGENT_KEY': 'banking-adviser'}), \
                patch.object(launcher, 'SimulationEventsApi', return_value=events), \
                patch.object(launcher, 'AgentCatalogApi') as catalog, \
                patch.object(launcher, 'AgentJourneysApi') as journeys, \
                patch.object(launcher, 'bank_request', side_effect=seed) as bank:
            self.assertEqual(0, launcher.main(['--prepare-only', '--output', str(self.output)]))
            saved = (self.output / 'prepared-scenario.json').read_bytes()
            with self.assertRaisesRegex(ValueError, 'not empty'):
                launcher.main(['--prepare-only', '--output', str(self.output)])
        bank.assert_called_once()
        self.assertEqual('banking-scoped', events.inspect_public_customer_mcp_capabilities.call_args.args[0])
        catalog.assert_not_called()
        journeys.assert_not_called()
        prepared = json.loads(saved)
        self.assertEqual({'catalog', 'launch'}, set(prepared))
        grant = prepared['catalog']['draft']['tools'][0]
        descriptor = capabilities['tools'][0]
        self.assertEqual({'kind': 'MCP', 'toolName': 'get_customer_accounts', 'maxCalls': 3,
                          **{key: capabilities[key] for key in ('bindingKey', 'bindingRevision', 'bindingDigest')},
                          **{key: descriptor[key] for key in ('descriptorDigest', 'inputSchemaDigest', 'outputSchemaDigest',
                                                            'effectClass', 'scope')}}, grant)
        launch = prepared['launch']
        self.assertEqual([{'bindingKey': 'banking-scoped', 'contextRef': 'prepared/context',
                           'subjectRef': 'customer-z'}], launch['toolContexts'])
        for key in ('contextRef', 'subjectRef'):
            self.assertNotIn(launch['toolContexts'][0][key], self.stdout.getvalue())
        self.assertEqual('banking-native', launch['domain']['bindingKey'])
        self.assertEqual('banking-scoped', launch['domain']['toolContextBindingKey'])
        self.assertEqual('banking-adviser', launch['partnerTargetAgentKey'])
        expected_policy = sample['launchRequestTemplate']['completionPolicy']
        for condition in expected_policy['partnerResponseConditions']:
            if condition['pointer'] == '/bankingContext/subjectRef':
                condition['oneOf'] = ['customer-z']
        self.assertEqual(expected_policy, launch['completionPolicy'])
        self.assertIs(True, launch['completionPolicy']['requireCustomerFinish'])
        self.assertEqual({**sample['launchRequestTemplate']['facts'], 'customerName': 'Avery'}, launch['facts'])
        self.assertEqual(sample['launchRequestTemplate']['logicalTimeEpochMs'], launch['logicalTimeEpochMs'])
        self.assertTrue(launch['catalogAgentId'].startswith('<'))
        session = json.loads((self.output / 'session.json').read_text())
        self.assertEqual(session['scenario']['catalogDraftRequest']['requestId'], prepared['catalog']['requestId'])
        self.assertEqual(session['scenario']['launchRequestTemplate']['requestId'], launch['requestId'])
        self.assertEqual({'seeded': True}, json.loads((self.output / 'bank-seed-response.json').read_text()))
        self.assertEqual(capabilities, json.loads((self.output / 'capabilities.json').read_text()))
        self.assertEqual(saved, (self.output / 'prepared-scenario.json').read_bytes())
        self.assertFalse(any((self.output / name).exists() for name in
                             ('create-request.json', 'created.json', 'publish-request.json', 'published.json',
                              'launch-request.json', 'launch.json', 'manifest.json')))

    def test_prepare_only_uses_the_local_scenario_when_no_override_is_selected(self):
        events = MagicMock()
        events.inspect_public_customer_mcp_capabilities.return_value = document(self.prepare_capabilities())
        with patch.dict(os.environ, {'ASTRAFORM_API_BASE': 'http://platform:8084'}, clear=True), \
                patch.object(launcher, 'bank_request', return_value={'seeded': True}) as bank, \
                patch.object(launcher, 'SimulationEventsApi', return_value=events), \
                patch.object(launcher, 'AgentCatalogApi') as catalog, \
                patch.object(launcher, 'AgentJourneysApi') as journeys:
            self.assertEqual(0, launcher.main(['--prepare-only', '--output', str(self.output)]))
        catalog.assert_not_called()
        journeys.assert_not_called()
        scenario = json.loads((DIRECTORY / 'scenario.json').read_text())
        self.assertEqual(scenario['bankCustomerSeed'], bank.call_args.args[2])
        prepared = json.loads((self.output / 'prepared-scenario.json').read_text())
        self.assertEqual({**scenario['launchRequestTemplate']['facts'], 'customerName': 'Avery'}, prepared['launch']['facts'])
        self.assertEqual({'scheduleId': 'check-in', 'firstOccurrenceEpochMs': 1770940800000,
                          'intervalMs': 2419200000, 'maxOccurrences': 2}, prepared['launch']['decisionSchedule'])
        self.assertEqual('THROUGH_HORIZON', prepared['launch']['participationPolicy'])
        self.assertEqual('banking-reference', prepared['launch']['domain']['bindingKey'])
        policy = prepared['launch']['completionPolicy']
        self.assertIs(True, policy['requireCustomerFinish'])
        conditions = {rule['pointer']: rule['oneOf'] for rule in policy['partnerResponseConditions']}
        self.assertEqual({
            '/schemaVersion': ['banking.statement-advice.response.v1'],
            '/decision': ['payment_due'],
            '/bankingContext/subjectRef': ['customer-a'],
            '/statement/accountId': ['customer-a-credit'],
            '/statement/statementEndDate': ['2026-03-31'],
            '/statement/currency': ['AUD'],
            '/statement/dueDate': ['2026-04-14'],
        }, conditions)

    def test_profiles_change_priorities_but_keep_the_same_bank_and_customer_capabilities(self):
        events = MagicMock()
        events.inspect_public_customer_mcp_capabilities.return_value = document(self.prepare_capabilities())
        profiles = json.loads((DIRECTORY / 'customers.json').read_text())
        scenario = legacy_scenario()
        self.assertEqual(['avery', 'casey', 'sam', 'morgan', 'riley'], list(profiles))
        self.assertIs(scenario['bankCustomerSeed']['quarterActivity'], True)
        goals, contexts = set(), set()
        with patch.object(launcher, 'bank_request', return_value={}) as bank, \
                patch.object(launcher, 'SimulationEventsApi', return_value=events):
            for name, person in profiles.items():
                directory = self.output / name
                with self.subTest(profile=name):
                    launcher.main(['--prepare-only', '--profile', name, '--output', str(directory)])
                    self.assertEqual(scenario['bankCustomerSeed'], bank.call_args.args[2])
                    prepared = json.loads((directory / 'prepared-scenario.json').read_text())
                    launch = prepared['launch']
                    draft = prepared['catalog']['draft']
                    self.assertEqual(f"My name is {person['name']}. {scenario['catalogDraftRequest']['draft']['role']} "
                                     f"{person['persona']}", draft['role'])
                    instructions = draft['additionalInstructions']
                    self.assertIn("I can ask the bank's AI in chat", instructions)
                    self.assertIn('make a credit card payment', instructions)
                    self.assertIn('my separate confirmation', instructions)
                    self.assertIn('I decide whether to request or confirm', instructions)
                    goal_index = launch['completionPolicy']['goalIndex']
                    self.assertEqual(scenario['catalogDraftRequest']['draft']['goals'][goal_index],
                                     draft['goals'][goal_index])
                    self.assertEqual(person['goal'], draft['goals'][-1])
                    goals.add(draft['goals'][-1])
                    self.assertEqual(person['tone'], launch['initialAgentState']['preferences']['tone'])
                    self.assertEqual(person['name'], launch['facts']['customerName'])
                    self.assertEqual(['get_customer_accounts'], [t['toolName'] for t in draft['tools']])
                    self.assertEqual('READ_ONLY', draft['tools'][0]['effectClass'])
                    self.assertEqual(scenario['launchRequestTemplate']['completionPolicy'], launch['completionPolicy'])
                    contexts.add(launch['toolContexts'][0]['contextRef'])
                    session = json.loads((directory / 'session.json').read_text())['scenario']
                    self.assertEqual(name, session['profile'])
                    self.assertNotIn('customerProfiles', session)
        self.assertEqual(len(profiles), len(contexts))
        self.assertEqual(len(profiles), len(goals))

    def test_customers_beside_the_scenario_supply_the_default_without_exposing_other_people(self):
        path = self.sample.with_name('customers.json')
        roster = {'lee-wong': {'persona': 'I track each $1 spent.', 'goal': 'Understand the next bill.'},
                  'abc': {'persona': 'I check everything.', 'goal': 'Reconcile my records.'}}
        path.write_text(json.dumps(roster))
        profiles, digest = launcher.customers.load_customers(path)
        self.assertEqual(sha256(path.read_bytes()).hexdigest(), digest)
        self.assertEqual({**roster['lee-wong'], 'name': 'Lee-Wong', 'tone': 'neutral'}, profiles['lee-wong'])
        events = MagicMock()
        events.inspect_public_customer_mcp_capabilities.return_value = document(self.prepare_capabilities())
        with patch.object(launcher, 'bank_request', return_value={}), \
                patch.object(launcher, 'SimulationEventsApi', return_value=events):
            launcher.main(['--prepare-only', '--output', str(self.output)])
        session = json.loads((self.output / 'session.json').read_text())['scenario']
        self.assertEqual('lee-wong', session['profile'])
        self.assertEqual('Lee-Wong', session['launchRequestTemplate']['facts']['customerName'])
        self.assertIn(roster['lee-wong']['persona'], session['catalogDraftRequest']['draft']['role'])
        self.assertNotIn(roster['abc']['goal'], json.dumps(session))

    def test_invalid_customer_file_aborts_before_anyone_is_seeded(self):
        path = self.sample.with_name('customers.json')
        valid = {'persona': 'Practical', 'goal': 'Understand the next bill.'}
        invalid = [None, {}, [], {'all': valid}, {'A': valid}, {'x/y': valid}, {'-foo': valid},
                   {'x' * 116: valid}, {'x': {}}, {'x': {'persona': 'Friendly'}},
                   {'x': {**valid, 'query': 'balance'}}, {'x': {**valid, 'persona': ' '}},
                   {'x': {**valid, 'goal': None}}, {'x': {**valid, 'goal': 'x' * 1001}},
                   {'x': {**valid, 'name': 'A\nB'}}, {'x': {**valid, 'tone': False}},
                   {'x': {**valid, 'tone': 'x' * 256}}, {'x': {**valid, 'name': 'Lee', 'persona': 'x' * 211}},
                   {'ok': valid, 'bad': {**valid, 'goal': '\x00'}}]
        duplicate = ['{"a":%s,"a":%s}' % (json.dumps(valid), json.dumps(valid)),
                     '{"a":{"persona":"Practical","goal":"One","goal":"Two"}}']
        with patch.object(launcher, 'bank_request') as bank:
            for data in [json.dumps(record) for record in invalid] + duplicate:
                path.write_text(data)
                with self.subTest(data=data), self.assertRaises(ValueError):
                    launcher.main(['--prepare-only', '--output', str(self.output)])
            bank.assert_not_called()
            self.assertFalse(self.output.exists())

    def test_managed_run_uses_only_the_original_selection_and_checks_the_scenario_before_seeding(self):
        person = {'id': 'lee', 'name': 'Lee', 'tone': 'calm', 'persona': 'I track my $50 budget.',
                  'goal': 'Understand the minimum payment.'}
        command = ['--prepare-only', '--output', str(self.output), '--profile', 'lee', '--check-ins', 'off']
        digest = sha256(self.sample.read_bytes()).hexdigest()
        encoded = json.dumps(person).replace('$', r'\u0024')
        events = MagicMock()
        events.inspect_public_customer_mcp_capabilities.return_value = document(self.prepare_capabilities())
        with patch.object(launcher, 'bank_request', return_value={}) as bank, \
                patch.object(launcher, 'SimulationEventsApi', return_value=events), \
                patch.object(launcher.customers, 'load_customers', side_effect=AssertionError('Read entire customer file')):
            for record, expected in [(encoded, ''), ('', digest), (encoded, '0' * 64),
                                     (json.dumps({**person, 'id': 'alex'}), digest),
                                     (json.dumps({**person, 'name': ''}), digest)]:
                with self.subTest(record=record, expected=expected), self.assertRaises(ValueError), \
                        patch.dict(os.environ, {'BANKING_CUSTOMER_JSON': record, 'BANKING_SCENARIO_SHA256': expected}):
                    launcher.main(command)
            bank.assert_not_called()
            self.assertFalse(self.output.exists())
            with patch.dict(os.environ, {'BANKING_CUSTOMER_JSON': encoded, 'BANKING_SCENARIO_SHA256': digest}):
                launcher.main(command)
            bank.assert_called_once()
        prepared = json.loads((self.output / 'prepared-scenario.json').read_text())
        draft = prepared['catalog']['draft']
        self.assertIn(person['persona'], draft['role'])
        self.assertEqual(person['goal'], draft['goals'][-1])
        self.assertEqual('Lee', prepared['launch']['facts']['customerName'])
        self.assertNotIn('decisionSchedule', prepared['launch'])

    def test_customers_do_not_start_with_bills_or_payment_outcomes(self):
        profiles, _ = launcher.customers.load_customers(DIRECTORY / 'customers.json')
        cases = [('scenario.json', profile) for profile in profiles] + [('sample-configuration.json', None)]
        for path, profile in cases:
            with self.subTest(path=path, profile=profile):
                sample = launcher._load_scenario(DIRECTORY / path, profile, None)
                launch = sample['launchRequestTemplate']
                self.assertEqual([], sample['bankCustomerSeed']['statements'])
                visible = json.dumps([sample['catalogDraftRequest']['draft'], launch['instruction'],
                                      launch['facts'], launch['initialAgentState']])
                for private in ('payment_due', 'repayment_posted', 'I confirm payment of AUD',
                                '2026-02-14', '2026-03-14', '2026-04-14'):
                    self.assertNotIn(private, visible)
                # Opening balance and limit, future purchases, minimum and calculation rule.
                self.assertNotRegex(visible.replace(',', ''), r'\b(?:1200|3000|150|250|48)\b|\b4\s*%')

    def test_check_ins_are_optional_and_never_send_actions(self):
        scenario = legacy_scenario()
        profiles, _ = launcher.customers.load_customers(DIRECTORY / 'customers.json')
        scenario['checkInDaysBeforeDue'] = None
        launcher.customers.configure_quarter(scenario, 'sam', None, profiles)
        self.assertEqual('Sam', scenario['launchRequestTemplate']['facts']['customerName'])
        self.assertNotIn('decisionSchedule', scenario['launchRequestTemplate'])
        baseline = scenario['launchRequestTemplate']
        for days in ('off', '1', '7', '12'):
            scenario = legacy_scenario()
            launcher.customers.configure_quarter(scenario, 'sam', days, profiles)
            launch = scenario['launchRequestTemplate']
            schedule = launch.pop('decisionSchedule', None)
            self.assertEqual(launch, baseline)
            if days == 'off':
                self.assertIsNone(schedule)
            else:
                self.assertEqual({'scheduleId': 'check-in', 'maxOccurrences': 2, 'intervalMs': 2419200000,
                                  'firstOccurrenceEpochMs': 1771027200000 - int(days) * 86400000}, schedule)

    def test_invalid_options_fail_before_seeding_and_cannot_change_existing_runs(self):
        with patch.object(launcher, 'bank_request') as bank:
            for args in (['--profile', 'other'], ['--check-ins', '0'], ['--check-ins', '13'],
                         ['--check-ins', 'off', '--resume-launch'], ['--profile', 'casey', '--inspect', 'abc']):
                with self.subTest(args=args), self.assertRaises((ValueError, SystemExit)):
                    launcher.main([*args, '--output', str(self.output)])
            for days in (True, 0, 13, 1.5):
                self.sample.write_text(json.dumps({**legacy_scenario(), 'checkInDaysBeforeDue': days}))
                with self.assertRaisesRegex(ValueError, 'checkInDaysBeforeDue'):
                    launcher.main(['--output', str(self.output)])
            bank.assert_not_called()
            self.assertFalse(self.output.exists())

    def test_prepare_only_cli_rejects_missing_output_wait_and_inspect_before_any_client(self):
        for arguments in (['--prepare-only'], ['--prepare-only', '--wait', '--output', str(self.output)],
                          ['--prepare-only', '--inspect', 'run-1', '--output', str(self.output)]):
            with self.subTest(arguments=arguments), patch.object(launcher, 'ApiClient') as client, \
                    patch.object(launcher, 'bank_request') as bank:
                with self.assertRaises(SystemExit) as raised:
                    launcher.main(arguments)
                self.assertEqual(2, raised.exception.code)
                client.assert_not_called()
                bank.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_prepare_only_requires_native_strict_support_before_any_effect(self):
        policy = legacy_scenario()['launchRequestTemplate']['completionPolicy']
        policy.pop('requireCustomerFinish')
        unsupported = AgentJourneyGoalCompletionPolicy.from_dict(policy)
        with patch.object(launcher.AgentJourneyGoalCompletionPolicy, 'from_dict', return_value=unsupported), \
                patch.object(launcher, 'SimulationEventsApi') as events, \
                patch.object(launcher, 'AgentCatalogApi') as catalog, \
                patch.object(launcher, 'AgentJourneysApi') as journeys, \
                patch.object(launcher, 'bank_request') as bank:
            with self.assertRaisesRegex(ValueError, 'cannot preserve completionPolicy.requireCustomerFinish'):
                launcher.main(['--prepare-only', '--output', str(self.output)])
        bank.assert_not_called()
        events.assert_not_called()
        catalog.assert_not_called()
        journeys.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_prepare_only_preserves_uncertain_seed_and_refuses_another_attempt(self):
        discovery = MagicMock()
        discovery.inspect_public_customer_mcp_capabilities.return_value = document(self.prepare_capabilities())
        with patch.object(launcher, 'bank_request', side_effect=launcher.URLError('response unknown')) as bank, \
                patch.object(launcher, 'SimulationEventsApi', return_value=discovery), \
                patch.object(launcher, 'AgentCatalogApi') as catalog, \
                patch.object(launcher, 'AgentJourneysApi') as journeys:
            with self.assertRaises(launcher.URLError):
                launcher.main(['--prepare-only', '--output', str(self.output)])
            session = (self.output / 'session.json').read_bytes()
            seed_request = (self.output / 'bank-seed-request.json').read_bytes()
            with self.assertRaisesRegex(ValueError, 'not empty'):
                launcher.main(['--prepare-only', '--output', str(self.output)])
        bank.assert_called_once()
        discovery.inspect_public_customer_mcp_capabilities.assert_called_once()
        catalog.assert_not_called()
        journeys.assert_not_called()
        self.assertEqual(session, (self.output / 'session.json').read_bytes())
        self.assertEqual(seed_request, (self.output / 'bank-seed-request.json').read_bytes())
        self.assertFalse((self.output / 'prepared-scenario.json').exists())

    def test_prepare_only_rejects_untrusted_or_ambiguous_mcp_grant_without_platform_writes(self):
        variants = []
        for key, value in (('effectClass', 'STATE_WRITE'), ('scope', 'GLOBAL'), ('descriptorDigest', '<unresolved>')):
            capabilities = self.prepare_capabilities()
            capabilities['tools'][0][key] = value
            variants.append(capabilities)
        duplicate = self.prepare_capabilities()
        duplicate['tools'].append(dict(duplicate['tools'][0]))
        variants.append(duplicate)
        variants.append(self.prepare_capabilities('other-binding'))
        for index, capabilities in enumerate(variants):
            output = self.output.parent / ('invalid-grant-' + str(index))
            events = MagicMock()
            events.inspect_public_customer_mcp_capabilities.return_value = document(capabilities)
            with self.subTest(capabilities=capabilities), \
                    patch.object(launcher, 'bank_request') as bank, \
                    patch.object(launcher, 'SimulationEventsApi', return_value=events), \
                    patch.object(launcher, 'AgentCatalogApi') as catalog, \
                    patch.object(launcher, 'AgentJourneysApi') as journeys:
                with self.assertRaises(ValueError):
                    launcher.main(['--prepare-only', '--output', str(output)])
            bank.assert_not_called()
            catalog.assert_not_called()
            journeys.assert_not_called()
            self.assertFalse((output / 'prepared-scenario.json').exists())
            self.assertFalse(any(output.iterdir()))



@contextlib.contextmanager
def journey_http_fixture(status=202, preflight_errors=(), replayed=False):
    """Owned loopback HTTP boundary; no platform, bank or model service is used."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers['Content-Length']))
            request = json.loads(raw)
            requests.append({'path': self.path, 'headers': dict(self.headers),
                             'body': request, 'raw': raw})
            response_status = status
            if len(requests) <= len(preflight_errors):
                response_status = 503
                error = preflight_errors[len(requests) - 1]
                response = error if isinstance(error, dict) else {'code': error, 'message': 'private-error'}
            elif status == 202:
                response = {
                    'schemaVersion': 'agent_journey_launch.v2',
                    'requestId': request['requestId'],
                    'runId': '02a6f6e0-d3ab-4af3-ab57-a12b6430f90d',
                    'agentId': 'c89179bc-01cc-4e83-97b2-1c72a752bb80',
                    'catalogAgentId': request['catalogAgentId'],
                    'catalogRevisionId': request['catalogRevisionId'],
                    'catalogDefinitionDigest': request['catalogDefinitionDigest'],
                    'displayName': 'Avery', 'modelBindingKey': 'local-customer',
                    'systemInstructionDigest': 'sha256:' + 'b' * 64,
                    'status': 'QUEUED', 'executionProfile': 'AGENT_DEFINITION_V1',
                    'replayed': replayed,
                    'ledgerUrl': '/api/simulation-runs/fixture/ledger',
                    'exportUrl': '/api/simulation-runs/fixture/evidence.zip'}
            else:
                response = {'code': 'INVALID_REQUEST',
                            'message': 'This fixture represents an unsupported completion policy'}
            body = json.dumps(response).encode()
            self.send_response(response_status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', requests
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


class JourneyLaunchTransportTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.stdout = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.stderr = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def supports_finish_policy(self):
        """Read the selected real SDK's serializer; never mock model capability."""
        policy = legacy_scenario()['launchRequestTemplate']['completionPolicy']
        return all(AgentJourneyGoalCompletionPolicy.from_dict(
            {**policy, 'requireCustomerFinish': value}).to_dict().get('requireCustomerFinish') is value
            for value in (False, True))

    @contextlib.contextmanager
    def launch_inputs(self, finish='omitted', invalid_budget=False, domain_id='omitted'):
        scenario = legacy_scenario()
        if finish == 'omitted':
            scenario['launchRequestTemplate']['completionPolicy'].pop('requireCustomerFinish')
        else:
            scenario['launchRequestTemplate']['completionPolicy']['requireCustomerFinish'] = finish
        if domain_id != 'omitted':
            scenario['launchRequestTemplate']['domainId'] = domain_id
        if invalid_budget:
            scenario['launchRequestTemplate']['completionPolicy']['maxCustomerDecisions'] = 0
        selected = self.directory / 'scenario.json'
        selected.write_text(json.dumps(scenario))
        with self.launch_file(selected) as inputs:
            yield inputs

    @contextlib.contextmanager
    def launch_file(self, selected):
        output = self.directory / 'run'
        digest = 'sha256:' + 'a' * 64
        capabilities = {'bindingKey': 'banking', 'bindingRevision': 'v1', 'bindingDigest': digest,
                        'tools': [{'name': 'get_customer_accounts', 'descriptorDigest': digest,
                                   'inputSchemaDigest': digest, 'outputSchemaDigest': digest,
                                   'effectClass': 'READ_ONLY', 'scope': 'CUSTOMER_CONTEXT'}]}
        catalog = MagicMock()
        catalog.create_agent_definition.return_value = document({'definition': {
            'catalogAgentId': '8587236c-2854-462b-9fc5-d3c1d9128422',
            'draftVersion': 0, 'draftSpecDigest': digest}})
        catalog.publish_agent_definition.return_value = document({'revision': {
            'catalogRevisionId': 'd1d5e648-a161-416a-9db2-89e7b88b7425', 'catalogDefinitionDigest': digest}})
        events = MagicMock()
        events.inspect_public_customer_mcp_capabilities.return_value = document(capabilities)
        with patch.dict(os.environ, {'BANKING_SAMPLE_FILE': str(selected)}), \
                patch.object(launcher, 'AgentCatalogApi', return_value=catalog), \
                patch.object(launcher, 'SimulationEventsApi', return_value=events), \
                patch.object(launcher, 'bank_request', return_value={}) as bank:
            yield output, catalog, events, bank

    def assert_native_launch_body(self, requests, output, result, finish='omitted'):
        self.assertEqual(1, len(requests))
        self.assertEqual('/api/agent-journeys', requests[0]['path'])
        self.assertEqual('application/json', requests[0]['headers']['Content-Type'])
        saved = json.loads((output / 'launch-request.json').read_text())
        self.assertEqual(saved, requests[0]['body'])
        with launcher.ApiClient() as client:
            self.assertEqual(client.sanitize_for_serialization(
                launcher.AgentJourneyLaunchRequest.from_dict(saved)), requests[0]['body'])
        self.assertEqual(saved['requestId'], result['requestId'])
        self.assertEqual('QUEUED', result['status'])
        self.assertEqual(saved['requestId'], json.loads((output / 'session.json').read_text())['scenario']['launchRequestTemplate']['requestId'])
        if finish == 'omitted':
            self.assertNotIn('requireCustomerFinish', requests[0]['body']['completionPolicy'])
        else:
            self.assertIs(finish, requests[0]['body']['completionPolicy']['requireCustomerFinish'])

    def assert_unsupported_before_mutations(self, output, catalog, events, bank, requests):
        bank.assert_not_called()
        events.inspect_public_customer_mcp_capabilities.assert_not_called()
        catalog.create_agent_definition.assert_not_called()
        catalog.publish_agent_definition.assert_not_called()
        self.assertFalse(output.exists())
        self.assertEqual([], requests)

    def test_declared_domain_uses_native_sdk_http_or_rejects_before_bank_and_catalog_writes(self):
        for domain_id in ('banking', 'banking-python'):
            with self.subTest(domain_id=domain_id), \
                    self.launch_inputs(domain_id=domain_id) as (output, catalog, events, bank), \
                    journey_http_fixture() as (host, requests), \
                    launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
                if 'domain_id' in launcher.AgentJourneyLaunchRequest.model_fields:
                    result = launcher.launch(client, host, output)
                    self.assert_native_launch_body(requests, output, result)
                    self.assertEqual(domain_id, requests[0]['body']['domainId'])
                    # Each subcase starts a distinct intentional launch in an empty directory.
                    import shutil
                    shutil.rmtree(output)
                else:
                    with self.assertRaisesRegex(ValueError, 'cannot preserve launch.domainId'):
                        launcher.launch(client, host, output)
                    self.assert_unsupported_before_mutations(output, catalog, events, bank, requests)

    def test_invalid_declared_domain_fails_before_bank_or_platform_writes(self):
        for domain_id in (None, True, '', 'Banking', 'banking/team', 'a' * 129):
            with self.subTest(domain_id=domain_id), \
                    self.launch_inputs(domain_id=domain_id) as (output, catalog, events, bank), \
                    journey_http_fixture() as (host, requests), \
                    launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
                with self.assertRaisesRegex(ValueError, 'launch.domainId must be'):
                    launcher.launch(client, host, output)
                self.assert_unsupported_before_mutations(output, catalog, events, bank, requests)

    def test_quarterly_policy_reaches_the_native_sdk_or_fails_before_mutations(self):
        with self.launch_file(DIRECTORY / 'scenario.json') as (output, catalog, events, bank), \
                journey_http_fixture() as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            if self.supports_finish_policy():
                result = launcher.launch(client, host, output)
                self.assert_native_launch_body(requests, output, result, True)
                scenario = json.loads((DIRECTORY / 'scenario.json').read_text())
                template = scenario['launchRequestTemplate']
                created = client.sanitize_for_serialization(catalog.create_agent_definition.call_args.args[0])
                self.assertEqual(scenario['catalogDraftRequest']['draft']['additionalInstructions'],
                                 created['draft']['additionalInstructions'])
                self.assertEqual(template['completionPolicy'], requests[0]['body']['completionPolicy'])
                self.assertEqual('THROUGH_HORIZON', requests[0]['body']['participationPolicy'])
                bank.assert_called_once()
            else:
                with self.assertRaisesRegex(ValueError, 'requireCustomerFinish'):
                    launcher.launch(client, host, output)
                self.assert_unsupported_before_mutations(output, catalog, events, bank, requests)

    def test_explicit_false_uses_capable_native_sdk_or_fails_before_mutations(self):
        with self.launch_inputs(False) as (output, catalog, events, bank), \
                journey_http_fixture() as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            if self.supports_finish_policy():
                result = launcher.launch(client, host, output)
                self.assert_native_launch_body(requests, output, result, False)
                bank.assert_called_once()
            else:
                with self.assertRaisesRegex(ValueError, 'requireCustomerFinish'):
                    launcher.launch(client, host, output)
                self.assert_unsupported_before_mutations(output, catalog, events, bank, requests)

    def test_single_statement_omission_preserves_native_http_compatibility(self):
        with self.launch_file(DIRECTORY / 'sample-configuration.json') as (output, catalog, events, bank), \
                journey_http_fixture() as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            result = launcher.launch(client, host, output)
            created = client.sanitize_for_serialization(catalog.create_agent_definition.call_args.args[0])
            self.assertNotIn('make a credit card payment', created['draft']['additionalInstructions'])
        self.assert_native_launch_body(requests, output, result)
        self.assertNotIn('participationPolicy', requests[0]['body'])
        policy = requests[0]['body']['completionPolicy']
        self.assertNotIn('/statement/statementEndDate', [c['pointer'] for c in policy['partnerResponseConditions']])
        bank.assert_called_once()
        self.assertEqual(result, json.loads((output / 'launch.json').read_text()))
        manifest = json.loads((output / 'manifest.json').read_text())
        self.assertEqual(result['runId'], manifest['runId'])
        stdout = self.stdout.getvalue()
        self.assertEqual({'requestId': manifest['launchRequestId'], 'runId': manifest['runId']},
                         json.loads(stdout)['launch'])
        self.assertNotIn(requests[0]['body']['toolContexts'][0]['contextRef'], stdout)
        self.assertNotIn(result['displayName'], stdout)

    def test_uncertain_launch_without_output_retains_request_id_and_omits_instruction(self):
        journeys = MagicMock()
        journeys.launch_agent_journey.side_effect = ReadTimeoutError(None, '/launch', 'response unknown')
        with self.launch_inputs(), patch.object(launcher, 'AgentJourneysApi', return_value=journeys):
            with self.assertRaises(ReadTimeoutError):
                launcher.main([])
        request = journeys.launch_agent_journey.call_args.args[0]
        self.assertIn(str(request.request_id), self.stderr.getvalue())
        self.assertNotIn(request.instruction, self.stdout.getvalue() + self.stderr.getvalue())

    def test_cold_start_recovers_without_repeating_bank_or_catalog_writes(self):
        with self.launch_inputs() as (output, catalog, events, bank), \
                journey_http_fixture(preflight_errors=['NATIVE_DOMAIN_PROVIDER_UNAVAILABLE']) as (host, requests), \
                patch.dict(os.environ, {'ASTRAFORM_API_BASE': host}), patch.object(launcher.time, 'sleep'):
            discovery = events.inspect_public_customer_mcp_capabilities
            detail = {'code': 'MCP_CAPABILITIES_UNAVAILABLE', 'retryable': True, 'message': 'private-error'}
            capacity = {**detail, 'code': 'MCP_TOOL_CAPACITY_UNAVAILABLE'}
            discovery.side_effect = [
                launcher.ApiException(status=503, body=json.dumps({'error': json.dumps(detail)})),
                launcher.ApiException(status=503, body=json.dumps(capacity)),
                discovery.return_value,
            ]
            self.assertEqual(0, launcher.main(['--output', str(output)]))
        self.assertEqual(3, discovery.call_count)
        bank.assert_called_once()
        catalog.create_agent_definition.assert_called_once()
        catalog.publish_agent_definition.assert_called_once()
        self.assertEqual(requests[0]['raw'], requests[1]['raw'])
        saved = json.loads((output / 'launch-request.json').read_text())
        self.assertEqual(saved, requests[0]['body'])
        self.assertEqual(saved['requestId'], json.loads((output / 'launch.json').read_text())['requestId'])
        self.assertNotIn('private-error', self.stderr.getvalue())

    def test_capacity_preflight_retries_only_the_identical_saved_journey(self):
        wrapped = {'error': json.dumps({'code': 'MCP_TOOL_CAPACITY_UNAVAILABLE', 'retryable': True})}
        with self.launch_inputs() as (output, catalog, events, bank), \
                journey_http_fixture(preflight_errors=['NATIVE_DOMAIN_CAPACITY_UNAVAILABLE', wrapped]) as (host, requests), \
                patch.dict(os.environ, {'ASTRAFORM_API_BASE': host}), patch.object(launcher.time, 'sleep') as pause:
            self.assertEqual(0, launcher.main(['--output', str(output)]))
        self.assertEqual(3, len(requests))
        self.assertEqual(2, pause.call_count)
        self.assertEqual(1, len({request['raw'] for request in requests}))
        self.assertEqual(json.loads((output / 'launch-request.json').read_text()), requests[0]['body'])
        self.assertEqual(json.loads((output / 'launch.json').read_text())['requestId'],
                         requests[0]['body']['requestId'])
        bank.assert_called_once()
        events.inspect_public_customer_mcp_capabilities.assert_called_once()
        catalog.create_agent_definition.assert_called_once()
        catalog.publish_agent_definition.assert_called_once()

    def test_exhausted_preflight_can_resume_only_the_original_unconfirmed_request(self):
        failures = ['MCP_CAPABILITIES_UNAVAILABLE'] * 3
        with self.launch_inputs() as (output, catalog, events, bank), \
                journey_http_fixture(preflight_errors=failures, replayed=True) as (host, requests), \
                patch.dict(os.environ, {'ASTRAFORM_API_BASE': host}), patch.object(launcher.time, 'sleep'):
            with self.assertRaises(launcher.ApiException):
                launcher.main(['--output', str(output), '--profile', 'riley', '--check-ins', '7'])
            resume = ['--resume-launch', '--output', str(output)]
            path = output / 'launch-request.json'
            saved = path.read_bytes()
            self.assertEqual('Riley', json.loads(saved)['facts']['customerName'])
            self.assertEqual(1770422400000, json.loads(saved)['decisionSchedule']['firstOccurrenceEpochMs'])
            for changed in ({'requestId': '00000000-0000-4000-8000-000000000000'}, {'instruction': 'different'}):
                path.write_text(json.dumps(json.loads(saved) | changed))
                with self.assertRaises(ValueError):
                    launcher.main(resume)
            path.write_bytes(saved)
            with patch.dict(os.environ, {'BANKING_BACKEND_URL': 'http://other-bank'}), self.assertRaises(ValueError):
                launcher.main(resume)
            self.assertEqual(len(failures), len(requests))
            self.assertEqual(0, launcher.main(resume))
            with self.assertRaisesRegex(ValueError, '--inspect'):
                launcher.main(resume)
            self.assertEqual(saved, path.read_bytes())
        bank.assert_called_once()
        catalog.create_agent_definition.assert_called_once()
        catalog.publish_agent_definition.assert_called_once()
        events.inspect_public_customer_mcp_capabilities.assert_called_once()
        self.assertEqual(len(failures) + 1, len(requests))
        self.assertEqual(1, len({request['raw'] for request in requests}))
        result = json.loads((output / 'launch.json').read_text())
        self.assertTrue(result['replayed'])
        self.assertEqual(result['runId'], json.loads((output / 'manifest.json').read_text())['runId'])

    def test_unrelated_or_nonretryable_503_does_not_trigger_automatic_launch_replay(self):
        refused = {'code': 'NATIVE_DOMAIN_CAPACITY_UNAVAILABLE', 'message': 'private', 'retryable': False}
        errors = ['CONNECTION_REGISTRY_DISABLED', 'AGENT_RUNTIME_LAUNCH_RECEIPT_AMBIGUOUS',
                  refused, {'error': json.dumps(refused)}, {'error': 'not JSON'}]
        with self.launch_inputs() as (output, *_), journey_http_fixture(preflight_errors=errors) as (host, requests), \
                patch.dict(os.environ, {'ASTRAFORM_API_BASE': host}), patch.object(launcher.time, 'sleep') as pause:
            for index, error in enumerate(errors):
                directory = output / str(index)
                with self.subTest(error=error), self.assertRaises(launcher.ApiException):
                    launcher.main(['--output', str(directory)])
                self.assertEqual(index + 1, len(requests))
                self.assertFalse((directory / 'launch.json').exists())
            pause.assert_not_called()

    def test_existing_generated_validation_is_retained_before_journey_http(self):
        with self.launch_inputs(invalid_budget=True) as (output, catalog, events, bank), \
                journey_http_fixture() as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            with self.assertRaises(ValueError):
                launcher.launch(client, host, output)
        self.assertEqual([], requests)

    def test_server_rejection_preserves_error_without_retry_or_downgrade(self):
        finish = True if self.supports_finish_policy() else 'omitted'
        with self.launch_inputs(finish) as (output, catalog, events, bank), \
                journey_http_fixture(status=400) as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            with self.assertRaises(launcher.ApiException) as raised:
                launcher.launch(client, host, output)
        self.assertEqual(400, raised.exception.status)
        self.assertEqual('INVALID_REQUEST', raised.exception.data.code)
        self.assertEqual(1, len(requests))
        self.assertEqual(json.loads((output / 'launch-request.json').read_text()), requests[0]['body'])
        self.assertFalse((output / 'launch.json').exists())
        if finish is True:
            self.assertIs(True, requests[0]['body']['completionPolicy']['requireCustomerFinish'])


if __name__ == '__main__':
    unittest.main()
