"""Persist marketing identities and resume reads without replacement launches."""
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
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from urllib3.exceptions import ReadTimeoutError
from astraform_platform_client.models.agent_journey_goal_completion_policy import AgentJourneyGoalCompletionPolicy

DIRECTORY = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("marketing_customer_launcher", DIRECTORY / "run-customer.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


def document(value):
    return SimpleNamespace(to_json=lambda: json.dumps(value))


@contextlib.contextmanager
def journey_http_fixture():
    """Owned SDK HTTP boundary; no platform or model service is used."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers['Content-Length']))
            request = json.loads(raw)
            requests.append({'path': self.path, 'headers': dict(self.headers),
                             'body': request, 'raw': raw})
            response = {
                'schemaVersion': 'agent_journey_launch.v2',
                'requestId': request['requestId'],
                'runId': '02a6f6e0-d3ab-4af3-ab57-a12b6430f90d',
                'agentId': 'c89179bc-01cc-4e83-97b2-1c72a752bb80',
                'catalogAgentId': request['catalogAgentId'],
                'catalogRevisionId': request['catalogRevisionId'],
                'catalogDefinitionDigest': request['catalogDefinitionDigest'],
                'displayName': 'Jordan', 'modelBindingKey': 'local-customer',
                'systemInstructionDigest': 'sha256:' + 'b' * 64,
                'status': 'QUEUED', 'executionProfile': 'AGENT_DEFINITION_V1',
                'replayed': False,
                'ledgerUrl': '/api/simulation-runs/fixture/ledger',
                'exportUrl': '/api/simulation-runs/fixture/evidence.zip'}
            body = json.dumps(response).encode()
            self.send_response(202)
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


class MarketingCustomerLauncherTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name) / "run"
        # Preserve receipt-only transport/recovery coverage as an explicit custom scenario.
        receipt_only = json.loads((DIRECTORY / "sample-configuration.json").read_text())
        receipt_only["launchRequestTemplate"].pop("domainId", None)
        receipt_only["launchRequestTemplate"]["completionPolicy"].pop("requireCustomerFinish", None)
        receipt_only["launchRequestTemplate"]["completionPolicy"].pop("requestFactBindingMode", None)
        self.receipt_only_sample = self.output.parent / "receipt-only.json"
        self.receipt_only_sample.write_text(json.dumps(receipt_only))
        self.enterContext(patch.dict(os.environ, {"ASTRAFORM_API_BASE": "http://platform:8084",
            "MARKETING_SAMPLE_FILE": str(DIRECTORY / "sample-configuration.json")}))
        self.stdout = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.stderr = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.evidence = launcher.evidence

    def catalog(self):
        client = MagicMock()
        client.create_agent_definition.return_value = document({"definition": {"catalogAgentId": "00000000-0000-4000-8000-000000000001", "draftVersion": 1, "draftSpecDigest": "sha256:" + "a" * 64}})
        client.publish_agent_definition.return_value = document({"revision": {"catalogRevisionId": "00000000-0000-4000-8000-000000000002", "catalogDefinitionDigest": "sha256:" + "b" * 64}})
        return client

    def test_uncertain_launch_keeps_exact_operation_ids_and_refuses_a_second_launch(self):
        self.enterContext(patch.dict(os.environ, {"MARKETING_SAMPLE_FILE": str(self.receipt_only_sample)}))
        catalog = self.catalog()
        journeys = MagicMock()
        def uncertain(request, *, _request_timeout):
            self.assertIsInstance(request, launcher.AgentJourneyLaunchRequest)
            with launcher.ApiClient() as client:
                self.assertEqual(client.sanitize_for_serialization(request), json.loads((self.output / "launch-request.json").read_text()))
            self.assertEqual(str(request.request_id), json.loads((self.output / "session.json").read_text())["scenario"]["launchRequestTemplate"]["requestId"])
            raise ReadTimeoutError(None, "/api/agent-journeys", "uncertain response")
        journeys.launch_agent_journey.side_effect = uncertain
        with patch.object(launcher, "AgentCatalogApi", return_value=catalog), patch.object(launcher, "AgentJourneysApi", return_value=journeys):
            with self.assertRaises(ReadTimeoutError):
                launcher.main(["--output", str(self.output), "--wait"])
            before = {file.name: file.read_bytes() for file in self.output.iterdir()}
            with self.assertRaisesRegex(ValueError, "not empty"):
                launcher.main(["--output", str(self.output)])
        self.assertEqual(1, catalog.create_agent_definition.call_count)
        self.assertEqual(1, catalog.publish_agent_definition.call_count)
        self.assertEqual(1, journeys.launch_agent_journey.call_count)
        self.assertEqual(before, {file.name: file.read_bytes() for file in self.output.iterdir()})
        self.assertFalse((self.output / "launch.json").exists())

    def test_uncertain_launch_replays_same_sdk_request_without_a_second_catalog_write(self):
        catalog = self.catalog()
        journeys = MagicMock()
        attempts = []

        def launch(request, **kwargs):
            with launcher.ApiClient() as client:
                body = client.sanitize_for_serialization(request)
            attempts.append(body)
            if len(attempts) == 1:
                raise ReadTimeoutError(None, "/launch", "uncertain")
            return document({**body, "runId": "same-run"})

        journeys.launch_agent_journey.side_effect = launch
        with patch.object(launcher, "AgentCatalogApi", return_value=catalog), \
             patch.object(launcher, "AgentJourneysApi", return_value=journeys), \
             patch.dict(os.environ, {"CAMPAIGN_STARTER_PROJECT": "demo"}):
            args = ["--output", str(self.output)]
            with self.assertRaises(ReadTimeoutError):
                launcher.main(["--profile", "devon", *args])
            request = json.loads((self.output / "launch-request.json").read_bytes())
            self.assertEqual("Devon", request["facts"]["customerName"])
            with patch.dict(os.environ, {"CAMPAIGN_STARTER_PROJECT": "another"}), self.assertRaises(ValueError):
                launcher.main(["--resume-launch", *args])
            self.assertEqual(0, launcher.main(["--resume-launch", *args]))
            with self.assertRaisesRegex(ValueError, "accepted"):
                launcher.main(["--resume-launch", *args])
        self.assertEqual([request, request], attempts)
        catalog.create_agent_definition.assert_called_once()
        catalog.publish_agent_definition.assert_called_once()

    def test_busy_preflight_is_bounded_and_never_replaces_a_launch_request(self):
        for code, allowed, expected in [("NATIVE_DOMAIN_CAPACITY_UNAVAILABLE", True, 3),
                                        ("NATIVE_DOMAIN_CAPACITY_UNAVAILABLE", False, 1),
                                        ("UNKNOWN", True, 1)]:
            with self.subTest(code=code, allowed=allowed):
                catalog, journeys = self.catalog(), MagicMock()
                rejected = launcher.ApiException(status=503)
                rejected.body = json.dumps({"code": code, "retryable": allowed})
                journeys.launch_agent_journey.side_effect = rejected
                output = self.output.parent / (code + str(allowed))
                with patch.object(launcher, "AgentCatalogApi", return_value=catalog), \
                        patch.object(launcher, "AgentJourneysApi", return_value=journeys), \
                        patch.object(launcher.time, "sleep"), self.assertRaises(launcher.ApiException):
                    launcher.main(["--profile", "blair", "--output", str(output)])
                attempts = journeys.launch_agent_journey.call_args_list
                self.assertEqual(expected, len(attempts))
                self.assertTrue(all(call.args[0] is attempts[0].args[0] for call in attempts))
                self.assertFalse((output / "launch.json").exists())
                catalog.create_agent_definition.assert_called_once()
                catalog.publish_agent_definition.assert_called_once()

    def test_mismatched_profile_or_changed_scenario_stops_before_any_write(self):
        data = (DIRECTORY / "sample-configuration.json").read_bytes()
        payload = {"id": "alex", "persona": "I check dates.", "goal": "Understand the deadline."}
        for profile, digest in [("alex", "wrong"), ("devon", sha256(data).hexdigest())]:
            with self.subTest(profile=profile), patch.dict(os.environ, {
                    "CAMPAIGN_SCENARIO_SHA256": digest,
                    "CAMPAIGN_CUSTOMER_JSON": json.dumps(payload)}), \
                    patch.object(launcher, "AgentCatalogApi") as catalog, \
                    patch.object(launcher, "AgentJourneysApi") as journeys:
                with self.assertRaises(ValueError):
                    launcher.main(["--profile", profile, "--output", str(self.output)])
                self.assertFalse(self.output.exists())
                catalog.return_value.create_agent_definition.assert_not_called()
                journeys.assert_not_called()

    def test_uncertain_launch_without_output_retains_request_id_and_omits_instruction(self):
        journeys = MagicMock()
        journeys.launch_agent_journey.side_effect = ReadTimeoutError(None, "/launch", "response unknown")
        with patch.dict(os.environ, {"MARKETING_SAMPLE_FILE": str(self.receipt_only_sample)}), \
                patch.object(launcher, "AgentCatalogApi", return_value=self.catalog()), \
                patch.object(launcher, "AgentJourneysApi", return_value=journeys):
            with self.assertRaises(ReadTimeoutError):
                launcher.main([])
        request = journeys.launch_agent_journey.call_args.args[0]
        self.assertIn(str(request.request_id), self.stderr.getvalue())
        self.assertNotIn(request.instruction, self.stdout.getvalue() + self.stderr.getvalue())

    def test_launch_once_then_wait_inspects_the_accepted_run_and_saves_manifest(self):
        self.enterContext(patch.dict(os.environ, {"MARKETING_SAMPLE_FILE": str(self.receipt_only_sample)}))
        catalog = self.catalog()
        journeys = MagicMock()
        accepted = {"runId": "run-1", "displayName": "Private campaign owner"}
        def accept(request, **kwargs):
            with launcher.ApiClient() as client:
                body = client.sanitize_for_serialization(request)
            for key in ("requestId", "catalogAgentId", "catalogRevisionId", "catalogDefinitionDigest"):
                accepted[key] = body[key]
            return document(accepted)
        journeys.launch_agent_journey.side_effect = accept
        condition = {"pointer": "/campaign/id", "oneOf": ["private-campaign"]}
        goal = {"status": "ACHIEVED", "achievementEvidence": {
            "matchedConditions": [condition], "receiptDigest": "private-receipt"}}
        run = {"runId": accepted["runId"], "status": "COMPLETED", "metadata": {
            "nativeProgress": {"goal": goal, "stopReason": "GOAL_ACHIEVED"}}}
        ledger = {"events": [{"eventId": "private-campaign-event"}]}
        reads = MagicMock()
        reads.get_simulation_run.side_effect = [
            document({"runId": accepted["runId"], "status": "RUNNING"}), document(run)]
        reads.inspect_simulation_run_ledger.return_value = document(ledger)
        reads.get_simulation_run_evidence_export_readiness_with_http_info.return_value = SimpleNamespace(status_code=204)
        reads.export_simulation_run_evidence.return_value = b"completed-campaign-export"
        with patch.object(launcher, "AgentCatalogApi", return_value=catalog), \
                patch.object(launcher, "AgentJourneysApi", return_value=journeys), \
                patch.object(self.evidence, "SimulationRunsApi", return_value=reads), \
                patch.object(self.evidence.time, "sleep"):
            self.assertEqual(0, launcher.main(["--output", str(self.output), "--wait"]))
        journeys.launch_agent_journey.assert_called_once()
        request = journeys.launch_agent_journey.call_args.args[0]
        self.assertIsInstance(request, launcher.AgentJourneyLaunchRequest)
        with launcher.ApiClient() as client:
            self.assertEqual(client.sanitize_for_serialization(request), json.loads((self.output / "launch-request.json").read_text()))
        self.assertEqual(accepted["runId"], reads.get_simulation_run.call_args.args[0])
        manifest = json.loads((self.output / "manifest.json").read_text())
        self.assertEqual(accepted["runId"], manifest["runId"])
        self.assertEqual("http://platform:8084", manifest["apiBase"])
        saved = json.loads((self.output / "launch-request.json").read_text())
        self.assertEqual(manifest["launchRequestId"], saved["requestId"])
        self.assertEqual(accepted, json.loads((self.output / "launch.json").read_text()))
        self.assertEqual(run, json.loads((self.output / "run.json").read_text()))
        self.assertEqual(ledger, json.loads((self.output / "ledger.json").read_text()))
        self.assertEqual(b"completed-campaign-export", (self.output / "evidence.zip").read_bytes())
        stdout = self.stdout.getvalue()
        decoder = json.JSONDecoder()
        launch, end = decoder.raw_decode(stdout)
        summary, _ = decoder.raw_decode(stdout[end:].lstrip())
        self.assertEqual({"requestId": manifest["launchRequestId"], "runId": manifest["runId"]},
                         launch["launch"])
        self.assertEqual({"runId": accepted["runId"], "status": "COMPLETED",
                          "goal": {"status": "ACHIEVED"}, "stopReason": "GOAL_ACHIEVED"}, summary)
        for detail in (saved["instruction"], accepted["displayName"], condition["pointer"],
                       condition["oneOf"][0], "private-receipt", "private-campaign-event"):
            self.assertNotIn(detail, stdout + self.stderr.getvalue())

    def test_inspect_failed_run_retries_only_reads_and_exports_original_outcome(self):
        reads = MagicMock()
        run = {"runId": "run-1", "status": "FAILED"}
        reads.get_simulation_run.side_effect = [ReadTimeoutError(None, "/run", "temporary"), document(run)]
        reads.inspect_simulation_run_ledger.return_value = document({"events": [{"eventId": "event-1"}]})
        reads.get_simulation_run_evidence_export_readiness_with_http_info.return_value = SimpleNamespace(status_code=204)
        reads.export_simulation_run_evidence.return_value = b"actual-failed-goal-export"
        with patch.dict(os.environ, {"MARKETING_SAMPLE_FILE": str(self.output.parent / "not-needed.json")}), \
                patch.object(self.evidence, "SimulationRunsApi", return_value=reads), \
                patch.object(launcher, "launch") as launch, patch.object(self.evidence.time, "sleep"):
            self.assertEqual(0, launcher.main(["--inspect", "run-1", "--output", str(self.output)]))
        launch.assert_not_called()
        self.assertEqual(run, json.loads((self.output / "run.json").read_text()))
        self.assertEqual(b"actual-failed-goal-export", (self.output / "evidence.zip").read_bytes())
        summary, _ = json.JSONDecoder().raw_decode(self.stdout.getvalue().lstrip())
        self.assertEqual({"runId": run["runId"], "status": "FAILED", "goal": None, "stopReason": None}, summary)

    def test_read_inspection_cannot_mix_another_deployment_or_run_output(self):
        self.output.mkdir()
        (self.output / "manifest.json").write_text(json.dumps({"apiBase": "http://different:8084", "runId": "run-2"}))
        with patch.object(self.evidence, "SimulationRunsApi") as reads, patch.object(launcher, "launch") as launch:
            with self.assertRaisesRegex(ValueError, "another API deployment"):
                launcher.main(["--inspect", "run-1", "--output", str(self.output)])
        reads.assert_not_called()
        launch.assert_not_called()

    def test_observer_timeout_leaves_same_run_readable_and_never_relaunches(self):
        reads = MagicMock()
        reads.get_simulation_run.return_value = document({"runId": "run-1", "status": "RUNNING"})
        clock = [0.0]
        def advance(seconds):
            clock[0] += seconds
        with patch.object(self.evidence, "SimulationRunsApi", return_value=reads), patch.object(launcher, "launch") as launch, patch.object(self.evidence.time, "monotonic", side_effect=lambda: clock[0]), patch.object(self.evidence.time, "sleep", side_effect=advance):
            self.assertEqual(3, launcher.main(["--inspect", "run-1", "--output", str(self.output), "--wait", "--timeout", "5"]))
        launch.assert_not_called()
        self.assertEqual("run-1", json.loads((self.output / "manifest.json").read_text())["runId"])
        self.assertEqual("RUNNING", json.loads((self.output / "run.json").read_text())["status"])
        reads.export_simulation_run_evidence.assert_not_called()

    def test_non_finite_observer_limits_fail_before_any_mutation(self):
        for timeout in ("nan", "inf", "0", "-1"):
            with self.subTest(timeout=timeout), patch.object(launcher, "launch") as launch, self.assertRaises(SystemExit):
                launcher.main(["--timeout", timeout, "--output", str(self.output)])
            launch.assert_not_called()


    def supports_finish_policy(self):
        """Inspect the selected real SDK serializer without injecting capability."""
        policy = json.loads((DIRECTORY / 'sample-configuration.json').read_text())['launchRequestTemplate']['completionPolicy']
        return all(AgentJourneyGoalCompletionPolicy.from_dict(
            {**policy, 'requireCustomerFinish': value}).to_dict().get('requireCustomerFinish') is value
            for value in (False, True))

    def supports_binding_mode(self, value):
        policy = json.loads(self.receipt_only_sample.read_text())["launchRequestTemplate"]["completionPolicy"]
        policy["requestFactBindingMode"] = value
        return AgentJourneyGoalCompletionPolicy.from_dict(policy).to_dict().get("requestFactBindingMode") == value

    def assert_native_launch_body(self, client, requests, output, result):
        self.assertEqual(1, len(requests))
        self.assertEqual('/api/agent-journeys', requests[0]['path'])
        self.assertEqual('application/json', requests[0]['headers']['Content-Type'])
        saved = json.loads((output / 'launch-request.json').read_text())
        self.assertEqual(saved, requests[0]['body'])
        self.assertEqual(client.sanitize_for_serialization(
            launcher.AgentJourneyLaunchRequest.from_dict(saved)), requests[0]['body'])
        self.assertEqual(saved['requestId'], result['requestId'])
        self.assertEqual(saved['requestId'], json.loads((output / 'session.json').read_text())['scenario']['launchRequestTemplate']['requestId'])
        self.assertEqual('QUEUED', result['status'])

    def test_custom_finish_flags_use_capable_native_sdk_or_reject_before_writes(self):
        for value in (False, True):
            with self.subTest(requireCustomerFinish=value):
                scenario = json.loads(self.receipt_only_sample.read_text())
                scenario['launchRequestTemplate']['completionPolicy'].pop('requestFactBindingMode', None)
                scenario['launchRequestTemplate']['completionPolicy']['requireCustomerFinish'] = value
                selected = self.output.parent / ('strict-' + str(value) + '.json')
                selected.write_text(json.dumps(scenario))
                output = self.output.parent / ('strict-' + str(value))
                catalog = self.catalog()
                with patch.dict(os.environ, {'MARKETING_SAMPLE_FILE': str(selected)}), \
                        patch.object(launcher, 'AgentCatalogApi', return_value=catalog), \
                        journey_http_fixture() as (host, requests), \
                        launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
                    if self.supports_finish_policy():
                        result = launcher.launch(client, host, output)
                        self.assert_native_launch_body(client, requests, output, result)
                        self.assertIs(value, requests[0]['body']['completionPolicy']['requireCustomerFinish'])
                    else:
                        with self.assertRaisesRegex(ValueError, 'requireCustomerFinish'):
                            launcher.launch(client, host, output)
                        catalog.create_agent_definition.assert_not_called()
                        catalog.publish_agent_definition.assert_not_called()
                        self.assertFalse(output.exists())
                        self.assertEqual([], requests)

    def test_default_and_custom_scenario_use_native_sdk_or_reject_before_writes(self):
        for name, custom in (("sample-configuration.json", False),
                             ("current-state-configuration.json", True)):
            with self.subTest(custom=custom):
                selected = DIRECTORY / name
                scenario = json.loads(selected.read_text())
                policy = scenario["launchRequestTemplate"]["completionPolicy"]
                output = self.output.parent / ("default-" + selected.stem)
                catalog = self.catalog()
                with patch.dict(os.environ), \
                        patch.object(launcher, "AgentCatalogApi", return_value=catalog), \
                        journey_http_fixture() as (host, requests), \
                        launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
                    os.environ["ASTRAFORM_API_BASE"] = host
                    if custom:
                        os.environ["MARKETING_SAMPLE_FILE"] = str(selected)
                    else:
                        os.environ.pop("MARKETING_SAMPLE_FILE", None)
                    if self.supports_finish_policy() and self.supports_binding_mode(policy["requestFactBindingMode"]):
                        self.assertEqual(0, launcher.main(["--output", str(output)]))
                        result = json.loads((output / "launch.json").read_text())
                        self.assert_native_launch_body(client, requests, output, result)
                        created_draft = client.sanitize_for_serialization(
                            catalog.create_agent_definition.call_args.args[0])["draft"]
                        quinn = json.loads((DIRECTORY / "customers.json").read_text())["quinn"]
                        draft = scenario["catalogDraftRequest"]["draft"]
                        draft["role"] = f"My name is Quinn. {draft['role']} {quinn['persona']}"
                        draft["goals"].append(quinn["goal"])
                        self.assertEqual(draft, created_draft)
                        scenario["launchRequestTemplate"]["domain"]["personaConfiguration"]["personaName"] = "quinn"
                        self.assertEqual(scenario["launchRequestTemplate"]["domain"], requests[0]["body"]["domain"])
                        self.assertIs(True, requests[0]["body"]["completionPolicy"]["requireCustomerFinish"])
                        self.assertEqual(policy["requestFactBindingMode"], requests[0]["body"]["completionPolicy"]["requestFactBindingMode"])
                    else:
                        with self.assertRaisesRegex(ValueError, "requireCustomerFinish|requestFactBindingMode"):
                            launcher.main(["--output", str(output)])
                        catalog.create_agent_definition.assert_not_called()
                        catalog.publish_agent_definition.assert_not_called()
                        self.assertFalse(output.exists())
                        self.assertEqual([], requests)

    def test_declared_domain_uses_native_sdk_http_or_rejects_before_writes(self):
        scenario = json.loads(self.receipt_only_sample.read_text())
        scenario['launchRequestTemplate']['domainId'] = 'marketing-ops'
        selected = self.output.parent / 'declared-domain.json'
        selected.write_text(json.dumps(scenario))
        catalog = self.catalog()
        with patch.dict(os.environ, {'MARKETING_SAMPLE_FILE': str(selected)}), \
                patch.object(launcher, 'AgentCatalogApi', return_value=catalog), \
                journey_http_fixture() as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            if 'domain_id' in launcher.AgentJourneyLaunchRequest.model_fields:
                result = launcher.launch(client, host, self.output)
                self.assert_native_launch_body(client, requests, self.output, result)
                self.assertEqual('marketing-ops', requests[0]['body']['domainId'])
            else:
                with self.assertRaisesRegex(ValueError, 'cannot preserve launch.domainId'):
                    launcher.launch(client, host, self.output)
                catalog.create_agent_definition.assert_not_called()
                catalog.publish_agent_definition.assert_not_called()
                self.assertFalse(self.output.exists())
                self.assertEqual([], requests)

    def test_invalid_declared_domain_fails_before_catalog_output_or_http(self):
        with journey_http_fixture() as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            for domain_id in (None, True, '', 'Marketing', 'marketing/team', 'a' * 129):
                with self.subTest(domain_id=domain_id):
                    scenario = json.loads(self.receipt_only_sample.read_text())
                    scenario['launchRequestTemplate']['domainId'] = domain_id
                    selected = self.output.parent / 'invalid-domain.json'
                    selected.write_text(json.dumps(scenario))
                    catalog = self.catalog()
                    with patch.dict(os.environ, {'MARKETING_SAMPLE_FILE': str(selected)}), \
                            patch.object(launcher, 'AgentCatalogApi', return_value=catalog):
                        with self.assertRaisesRegex(ValueError, 'launch.domainId must be'):
                            launcher.launch(client, host, self.output)
                    catalog.create_agent_definition.assert_not_called()
                    catalog.publish_agent_definition.assert_not_called()
                    self.assertFalse(self.output.exists())
                    self.assertEqual([], requests)

    def test_explicit_binding_modes_use_native_sdk_http_or_reject_before_writes(self):
        for mode in ("VALIDATE", "RESOLVE_TRUSTED"):
            with self.subTest(mode=mode):
                scenario = json.loads(self.receipt_only_sample.read_text())
                scenario["launchRequestTemplate"]["completionPolicy"]["requestFactBindingMode"] = mode
                selected = self.output.parent / (mode + ".json")
                selected.write_text(json.dumps(scenario))
                output = self.output.parent / mode
                catalog = self.catalog()
                with patch.dict(os.environ, {"MARKETING_SAMPLE_FILE": str(selected)}), \
                        patch.object(launcher, "AgentCatalogApi", return_value=catalog), \
                        journey_http_fixture() as (host, requests), \
                        launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
                    if self.supports_binding_mode(mode):
                        result = launcher.launch(client, host, output)
                        self.assert_native_launch_body(client, requests, output, result)
                        self.assertEqual(mode, requests[0]["body"]["completionPolicy"]["requestFactBindingMode"])
                    else:
                        with self.assertRaisesRegex(ValueError, "requestFactBindingMode"):
                            launcher.launch(client, host, output)
                        catalog.create_agent_definition.assert_not_called()
                        catalog.publish_agent_definition.assert_not_called()
                        self.assertFalse(output.exists())
                        self.assertEqual([], requests)

    def test_invalid_binding_modes_fail_before_catalog_output_or_http(self):
        with journey_http_fixture() as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            for mode in (None, True, "resolve_trusted"):
                with self.subTest(mode=mode):
                    scenario = json.loads(self.receipt_only_sample.read_text())
                    scenario["launchRequestTemplate"]["completionPolicy"]["requestFactBindingMode"] = mode
                    selected = self.output.parent / "invalid-mode.json"
                    selected.write_text(json.dumps(scenario))
                    catalog = self.catalog()
                    with patch.dict(os.environ, {"MARKETING_SAMPLE_FILE": str(selected)}), \
                            patch.object(launcher, "AgentCatalogApi", return_value=catalog):
                        with self.assertRaisesRegex(ValueError, "requestFactBindingMode must be"):
                            launcher.launch(client, host, self.output)
                    catalog.create_agent_definition.assert_not_called()
                    catalog.publish_agent_definition.assert_not_called()
                    self.assertFalse(self.output.exists())
                    self.assertEqual([], requests)

    def test_omitted_finish_flag_uses_actual_native_sdk_http(self):
        self.enterContext(patch.dict(os.environ, {"MARKETING_SAMPLE_FILE": str(self.receipt_only_sample)}))
        catalog = self.catalog()
        with patch.object(launcher, 'AgentCatalogApi', return_value=catalog), \
                journey_http_fixture() as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            result = launcher.launch(client, host, self.output)
            self.assert_native_launch_body(client, requests, self.output, result)
        self.assertNotIn('requireCustomerFinish', requests[0]['body']['completionPolicy'])

    def test_invalid_custom_finish_values_fail_before_catalog_output_or_http(self):
        with journey_http_fixture() as (host, requests), \
                launcher.ApiClient(launcher.Configuration(host=host, retries=0)) as client:
            for value in (None, 'true', 'false', 1, 0, 1.0, [], {}, [True]):
                with self.subTest(value=value):
                    scenario = json.loads(self.receipt_only_sample.read_text())
                    scenario['launchRequestTemplate']['completionPolicy']['requireCustomerFinish'] = value
                    selected = self.output.parent / 'invalid.json'
                    selected.write_text(json.dumps(scenario))
                    catalog = self.catalog()
                    with patch.dict(os.environ, {'MARKETING_SAMPLE_FILE': str(selected)}), \
                            patch.object(launcher, 'AgentCatalogApi', return_value=catalog):
                        with self.assertRaisesRegex(ValueError, 'must be a Boolean'):
                            launcher.launch(client, host, self.output)
                    catalog.create_agent_definition.assert_not_called()
                    catalog.publish_agent_definition.assert_not_called()
                    self.assertFalse(self.output.exists())
                    self.assertEqual([], requests)


if __name__ == "__main__":
    unittest.main()
