"""Exercise setup, native SDK replay and policy checks without provider access."""
import importlib.util
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


setup = module(ROOT / "starters/retail-returns/init.py")
runner = module(ROOT / "starters/retail-returns/run-customer.py")


class RetailStarterTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name).resolve() / "samples"
        self.root = self.repo / "starters/retail-returns"
        self.root.mkdir(parents=True)
        self.platform = self.repo.parent / "platform"
        self.private = self.platform / "private"
        self.private.mkdir(parents=True)
        (self.platform / ".env").write_text("COMPOSE_PROJECT_NAME=example\nASTRAFORM_MODEL_PROFILE=gemini\n")
        (self.private / "model.env").write_text(
            "AI_BASE_URL=https://example.invalid/v1/\nAI_CHAT_MODEL=customer\nGEMINI_API_KEY=fixture-only\n"
            "AI_MODEL_BINDING_KEY=some-binding\nAI_RESPONSE_TIMEOUT=60s\nAGENT_RUNTIME_MODEL_INVOCATION_TIMEOUT=60s\n"
            "AI_CHAT_REASONING_EFFORT=high\nAI_CHAT_MAX_OUTPUT_TOKENS=2000\n")
        (self.private / "runtime.properties").write_text("# No targets yet\n")
        for relative in ("agents/retail-returns/retailer.py", "providers/retail-returns/order.json",
                         "starters/retail-returns/run-customer.py", "starters/retail-returns/scenario.json",
                         "starters/retail-returns/outcomes.py", "starters/retail-returns/last-day.json",
                         "starters/retail-returns/customer-run-evidence.py"):
            (self.repo / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, self.repo / relative)
        self.enterContext(patch.object(setup, "ROOT", self.root))
        setup.initialize(self.platform)
        self.output = self.root / "runs/day-30"
        timeout = patch.dict(os.environ, MODEL_TIMEOUT="60", RETAIL_RETURN_TOOL="available")
        timeout.start()
        self.addCleanup(timeout.stop)
        self.session = runner.session_for(self.output, "http://dashboard", "support-a", "some-binding", False)
        self.good = {"orderId": "order-1001", "schemaVersion": "support.return-advice.v1",
                     "eligible": True, "nextStep": "START_RETURN", "answer": "Open the order to start."}

    def test_source_launch_uses_only_matching_retail_directories(self):
        with patch.object(setup.subprocess, "run") as start, patch.object(setup.subprocess, "call") as send:
            setup.compose("run", "day-31")
        env = start.call_args.kwargs["env"]
        self.assertEqual(self.repo / "agents/retail-returns", Path(env["RETAIL_AGENT_DIR"]))
        env = send.call_args.kwargs["env"]
        self.assertEqual(self.repo / "starters/retail-returns", Path(env["RETAIL_INTEGRATION_DIR"]))
        self.assertEqual(self.repo / "starters/retail-returns/customer-run-evidence.py", Path(env["EVIDENCE_HELPER"]))

    def test_missing_source_agent_stops_setup_before_writing_connections(self):
        (self.repo / "agents/retail-returns/retailer.py").unlink()
        runtime = self.private / "runtime.properties"
        runtime.write_text("# Fresh platform\n")
        shutil.rmtree(self.root / "runs")
        with self.assertRaisesRegex(ValueError, "retailer.py"):
            setup.initialize(self.platform)
        self.assertFalse((self.root / "runs").exists())
        self.assertEqual("# Fresh platform\n", runtime.read_text())

    def test_shutdown_still_works_if_agent_source_has_been_removed(self):
        (self.repo / "agents/retail-returns/retailer.py").unlink()
        with patch.object(setup.subprocess, "call", return_value=0) as docker:
            with self.assertRaisesRegex(ValueError, "retailer.py"):
                setup.compose("run", "day-31")
            self.assertEqual(0, setup.compose("down", "day-31"))
            self.assertEqual("down", docker.call_args.args[0][-1])

    def test_private_configuration_separate_cases_and_existing_bindings(self):
        model = setup.model_settings(self.platform)
        self.assertEqual("customer", model["RETAIL_LLM_MODEL"])
        self.assertEqual("60", model["RETAIL_LLM_TIMEOUT_SECONDS"])
        self.assertEqual("high", model["RETAIL_LLM_REASONING_EFFORT"])
        self.assertEqual("fixture-only", model["RETAIL_LLM_API_KEY"])
        self.assertFalse(any("fixture-only" in f.read_text() for f in self.root.glob("runs/**/*.json")))
        runtime = self.private / "runtime.properties"
        contents = runtime.read_text()
        tokens = [line.split("=")[1] for line in contents.splitlines() if ".token=" in line]
        self.assertEqual(3, len(set(tokens)))
        self.assertNotIn("fixture-only", contents)
        with self.assertRaises(ValueError):
            setup.initialize(self.platform)
        self.assertEqual(contents, runtime.read_text())
        order = runner.read(self.output / "order.json")
        late = runner.read(self.root / "runs/day-31/order.json")
        self.assertEqual({**order, "deliveredOn": "2026-09-08"}, late)
        self.assertNotIn("deliveredOn", json.dumps(self.session["launch"]))
        self.assertNotIn("START_RETURN", json.dumps(self.session["create"]))

    def test_shop_honours_explicit_ollama_thinking_opt_out_without_changing_other_defaults(self):
        (self.platform / ".env").write_text("ASTRAFORM_MODEL_PROFILE=ollama\n")
        configuration = (self.private / "model.env")
        base = ("AI_BASE_URL=http://model:11434\nAI_CHAT_MODEL=shop\nAI_CHAT_MAX_OUTPUT_TOKENS=4096\n"
                "AI_MODEL_BINDING_KEY=local\nAI_RESPONSE_TIMEOUT=895s\nAGENT_RUNTIME_MODEL_INVOCATION_TIMEOUT=900s\n")
        for setting, effort in (("", ""), ("AI_CHAT_THINK=true", ""), ("AI_CHAT_THINK=false", "none")):
            with self.subTest(setting=setting):
                configuration.write_text(base + setting)
                model = setup.model_settings(self.platform)
                self.assertEqual("http://model:11434/v1", model["RETAIL_LLM_BASE_URL"])
                self.assertEqual(effort, model["RETAIL_LLM_REASONING_EFFORT"])

    def test_resume_preserves_request_ids_and_budget_and_refuses_swapped_case(self):
        with self.assertRaises(FileExistsError):
            runner.session_for(self.output, "http://dashboard", "support-a", "some-binding", False)
        with self.assertRaises(ValueError):
            runner.session_for(self.output, "http://dashboard", "support-b", "some-binding", True)
        self.assertEqual(600000, self.session["launch"]["completionPolicy"]["maxWallTimeMs"])
        with patch.dict(os.environ, MODEL_TIMEOUT="900"):
            self.assertEqual(self.session, runner.session_for(
                self.output, "http://dashboard", "support-a", "some-binding", True))
            late = runner.session_for(self.root / "runs/day-31", "http://dashboard", "support-b", "some-binding", False)
            self.assertGreater(late["launch"]["completionPolicy"]["maxWallTimeMs"], 6 * 900000)

    def test_profiles_change_preferences_but_leave_the_same_choices_and_conditions(self):
        runs = self.root / "runs"
        shutil.copyfile(runs / "last-day/order.json", self.root / "order.json")
        self.enterContext(patch.object(runner, "ROOT", self.root))
        runtime = (self.private / "runtime.properties").read_text().splitlines()
        schemas = [line for line in runtime if ".input-schema-json=" in line]
        self.assertEqual(1, len(schemas))
        self.assertTrue(schemas[0].startswith(setup.A2A + "targets.support-c."))
        schema = json.loads(schemas[0].split("=", 1)[1])
        self.assertEqual({"contactMethod", "intent"}, set(schema["required"]))
        self.assertEqual({"CHAT", "CALL_STORE"},
                         set(schema["properties"]["contactMethod"]["enum"]))
        self.assertEqual({"ASK", "REGISTER", "REQUEST_STAFF"}, set(schema["properties"]["intent"]["enum"]))
        self.assertFalse(schema["additionalProperties"])
        scenarios, roles, ids = [], set(), set()
        for profile in ("avery", "jordan", "taylor", "morgan", "riley"):
            output = runs / profile
            session = runner.session_for(output, "http://dashboard", "support-c", "some-binding", False, profile)
            self.assertEqual(session, runner.session_for(output, "http://dashboard", "support-c",
                                                         "some-binding", True, profile))
            create = session["create"]
            self.assertIn(profile.title(), create["displayName"])
            self.assertIsNotNone(runner.AgentDefinitionCreateRequest.from_dict(create))
            draft = create["draft"]
            self.assertEqual("MODEL", draft["execution"]["mode"])
            self.assertEqual([], draft["tools"])
            roles.add(draft.pop("role"))
            launch = session["launch"]
            ids.add(launch.pop("requestId"))
            self.assertEqual(profile.title(), launch["facts"].pop("customerName"))
            self.assertFalse(launch["facts"]["returnButtonWorking"])
            policy = launch["completionPolicy"]
            self.assertTrue(policy["requireCustomerFinish"])
            self.assertIn({"pointer": "/registered", "oneOf": [True]}, policy["partnerResponseConditions"])
            self.assertGreaterEqual(launch["maxPartnerInteractions"], 3)
            scenarios.append((draft, launch, session["order"]))
        self.assertEqual(5, len(roles))
        self.assertEqual(5, len(ids))
        self.assertTrue(all(s == scenarios[0] for s in scenarios))
        with self.assertRaisesRegex(ValueError, "original"):
            runner.session_for(runs / "avery", "http://dashboard", "support-c", "some-binding", True, "jordan")

    def test_tool_condition_only_goes_to_the_shop_and_local_checker(self):
        (self.private / "runtime.properties").write_text("# Fresh platform\n")
        shutil.rmtree(self.root / "runs")
        with self.assertRaisesRegex(ValueError, "return tool"):
            setup.initialize(self.platform, "always-escalate")
        setup.initialize(self.platform, "manual-review")
        runs = self.root / "runs"
        with patch.object(setup.subprocess, "run") as shop, patch.object(setup.subprocess, "call") as send:
            setup.compose("run", "avery")
        for invoked in (shop, send):
            self.assertEqual("manual-review", invoked.call_args.kwargs["env"]["RETAIL_RETURN_TOOL"])
        shutil.copyfile(runs / "last-day/order.json", self.root / "order.json")
        args = (runs / "avery", "http://dashboard", "support-c", "some-binding")
        with patch.object(runner, "ROOT", self.root):
            with patch.dict(os.environ, RETAIL_RETURN_TOOL="manual-review"):
                session = runner.session_for(*args, False, "avery")
            self.assertEqual("manual-review", session["returnTool"])
            for field in ("create", "launch"):
                self.assertNotIn("manual-review", json.dumps(session[field]))
            with self.assertRaisesRegex(ValueError, "original"):
                runner.session_for(*args, True, "avery")

    def test_last_day_shares_one_shop_but_separates_sessions_and_keeps_advice_read_only(self):
        with patch.object(setup.subprocess, "run"), patch.object(setup.subprocess, "call") as send:
            for case in ("day-31", "avery", "riley"):
                setup.compose("run", case)
        quick, avery, riley = [call.kwargs["env"] for call in send.call_args_list]
        self.assertEqual(("", "ro", ""), (quick["RETAIL_CASE_DB"], quick["STATE_ACCESS"], quick["CUSTOMER_PROFILE"]))
        self.assertEqual(avery["SHOP_NAME"], riley["SHOP_NAME"])
        for profile, env in (("avery", avery), ("riley", riley)):
            self.assertEqual("support-c", env["SHOP_TARGET"])
            self.assertEqual("/cases/returns.sqlite3", env["RETAIL_CASE_DB"])
            self.assertEqual("rw", env["STATE_ACCESS"])
            self.assertEqual(profile, env["CUSTOMER_PROFILE"])
            self.assertEqual(profile, env["CASE"])

    def test_compare_uses_only_local_matching_reports_and_distinguishes_attempts(self):
        folder = self.root / "runs/taylor"
        report = {"customer": "Taylor", "runId": "example", "outcome": "ESCALATED", "status": "FAILED",
                  "ticket": "CASE-example",
                  "interactions": [{"contactMethod": "CHAT", "status": "ANSWERED",
                                    "action": "ESCALATE", "toolResult": "MANUAL_REVIEW"},
                                   {"contactMethod": "CALL_STORE", "status": "UNCONFIRMED"}]}
        runner.save(folder, "outcome.json", report)
        runner.save(folder, "launch.json", {"runId": "example"})
        with redirect_stdout(StringIO()) as output, patch.object(setup.subprocess, "run") as start:
            setup.compare()
            self.assertIn("CHAT → ESCALATE [MANUAL_REVIEW]", output.getvalue())
            self.assertIn("QUEUED", output.getvalue())
            self.assertNotIn("CALL_STORE", output.getvalue())
            self.assertIn("NOT RUN", output.getvalue())
            start.assert_not_called()
            runner.save(folder, "launch.json", {"runId": "different"})
            with self.assertRaisesRegex(ValueError, "saved result"):
                setup.compare()

    def test_lost_launch_response_replays_same_native_sdk_request_once(self):
        definition = {"catalogAgentId": str(uuid4()), "draftVersion": 0, "draftSpecDigest": "sha256:" + "a" * 64}
        revision = {"catalogRevisionId": str(uuid4()), "catalogDefinitionDigest": "sha256:" + "b" * 64}
        runner.save(self.output, "created.json", definition)
        runner.save(self.output, "published.json", revision)
        accepted = {**revision, "catalogAgentId": definition["catalogAgentId"], "runId": str(uuid4()),
                    "requestId": self.session["launch"]["requestId"]}
        with runner.ApiClient(runner.Configuration(host="http://dashboard", retries=0)) as client, \
                patch.object(runner, "AgentJourneysApi") as api:
            send = api.return_value.launch_agent_journey
            send.side_effect = [TimeoutError(), Mock(to_json=lambda: json.dumps(accepted))]
            with self.assertRaises(TimeoutError):
                runner.launch(client, self.session, self.output)
            for _ in range(2):
                self.assertEqual(accepted["runId"], runner.launch(client, self.session, self.output))
            self.assertEqual(2, send.call_count)
            first, second = [client.sanitize_for_serialization(call.args[0]) for call in send.call_args_list]
            self.assertEqual(first, second)
            self.assertEqual("RESOLVE_TRUSTED", first["completionPolicy"]["requestFactBindingMode"])

    def check_replies(self, replies, session=None, target="support-a"):
        data = BytesIO()
        with ZipFile(data, "w") as bundle:
            bundle.writestr("run.json", json.dumps({"runId": "r", "status": "COMPLETED",
                "metadata": {"nativeProgress": {"goal": {"status": "ACHIEVED"}}}}))
            events = []
            for reply in replies:
                result = {"runId": "r", "targetAgentKey": target, "logicalTimeEpochMs": 1791504000000,
                          "a2aReceipt": {"text": reply if isinstance(reply, str) else json.dumps(reply)}}
                events.append(json.dumps({"runId": "r", "payload": {"runtimeEventType": "EXTERNAL_A2A_REQUESTED",
                                                                     "status": "COMPLETED", "result": result}}))
            bundle.writestr("events.jsonl", "\n".join(events))
        return runner.assess(session or self.session, "r", data)

    def test_day_30_and_31_have_opposite_outcomes(self):
        self.assertEqual("MATCH", self.check_replies([self.good])["policyCheck"])
        late = runner.session_for(self.root / "runs/day-31", "http://dashboard", "support-b", "some-binding", False)
        closed = {**self.good, "eligible": False, "nextStep": "WINDOW_CLOSED", "answer": "The window closed."}
        self.assertEqual("MATCH", self.check_replies([closed], late, "support-b")["policyCheck"])
        self.assertEqual("MISMATCH", self.check_replies([self.good], late, "support-b")["policyCheck"])

    def test_achieved_goal_and_later_correction_do_not_hide_bad_advice(self):
        for wrong in ({**self.good, "eligible": False}, {**self.good, "nextStep": "WINDOW_CLOSED"}):
            report = self.check_replies([wrong, self.good])
            self.assertEqual("ACHIEVED", report["goal"])
            self.assertEqual("MISMATCH", report["policyCheck"])
            self.assertEqual(wrong, report["replies"][0]["actual"])

    def test_missing_ambiguous_and_wrong_order_evidence_is_unassessed(self):
        for replies in ([], [None], ["{"], [self.good, {}], [{**self.good, "eligible": 1}],
                        [{**self.good, "orderId": "another"}], [{**self.good, "answer": " "}],
                        ['{"eligible":false,' + json.dumps(self.good)[1:]]):
            self.assertEqual("UNASSESSED", self.check_replies(replies)["policyCheck"])
        self.assertEqual("UNASSESSED", self.check_replies([self.good], target="support-b")["policyCheck"])
