"""Exercise setup, native SDK replay and policy checks without provider access."""
import importlib.util
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]
VERIFIED = (("CLEAR", "Checked customer"), ("MATCH", "Checked shop"))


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
                         "providers/retail-returns/lookup.py",
                         "starters/retail-returns/run-customer.py", "starters/retail-returns/scenario.json",
                         "starters/retail-returns/outcomes.py", "starters/retail-returns/last-day.json",
                         "starters/retail-returns/shop-records.py",
                         "starters/retail-returns/customers.json", "starters/retail-returns/customer-run-evidence.py"):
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
        for target in setup.SHOPS.values():
            self.assertIn(f"{setup.A2A}targets.{target}.customer-reply-pointer=/answer", contents.splitlines())
        tokens = [line.split("=")[1] for line in contents.splitlines() if ".token=" in line]
        self.assertEqual(3, len(set(tokens)))
        self.assertNotIn("fixture-only", contents)
        with self.assertRaises(ValueError):
            setup.initialize(self.platform)
        self.assertEqual(contents, runtime.read_text())
        order = runner.read(self.output / "order.json")
        late = runner.read(self.root / "runs/day-31/order.json")
        self.assertEqual({**order, "deliveredOn": "2026-09-08"}, late)

    def test_advice_cases_start_avery_with_the_same_facts_without_the_delivery_date_or_verdict(self):
        late = runner.session_for(self.root / "runs/day-31", "http://dashboard", "support-b", "some-binding", False)
        self.assertNotEqual(self.session["order"], late["order"])
        self.assertEqual(self.session["create"]["draft"], late["create"]["draft"])
        self.assertEqual(self.session["launch"]["instruction"], late["launch"]["instruction"])
        for session in (self.session, late):
            launch = session["launch"]
            self.assertEqual("retail-returns", launch["domainId"])
            self.assertNotIn("deliveredOn", json.dumps(launch))
            self.assertEqual({"orderId": "order-1001", "itemCondition": "unopened", "customerName": "Avery"},
                             launch["facts"])
            brief = json.dumps([session["create"], launch["instruction"]])
            self.assertNotIn(session["order"]["deliveredOn"], brief)
            self.assertNotRegex(brief, r"START_RETURN|WINDOW_CLOSED|\b(?:30|31)\b")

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

    def profile_env(self, profile):
        customers = runner.read(self.root / "customers.json")
        return patch.dict(os.environ, setup.customer_settings({}, profile, customers[profile]))

    def assert_customer_knowledge(self, session, name, observations=None):
        launch = session["launch"]
        self.assertEqual({"itemCondition": "unopened", "customerName": name},
                         launch["facts"])
        for observation in observations or []:
            self.assertIn(observation, session["create"]["draft"]["additionalInstructions"])
        self.assertEqual([], launch["completionPolicy"]["requestFactBindings"])
        brief = json.dumps([session["create"], launch["instruction"], launch["facts"]])
        self.assertNotIn(session["order"]["orderId"], brief)
        self.assertNotRegex(brief, r"(?i)\b(eligible|(?:last|final)[ -]day|ticket|callback|shop AI)\b")
        self.assertNotRegex(brief, r"toolResult|ESCALATE|MANUAL_REVIEW|UNAVAILABLE|support\.return-")

    def test_profiles_keep_private_situations_and_share_the_same_shop_and_choices(self):
        runs = self.root / "runs"
        shutil.copyfile(runs / "last-day/order.json", self.root / "order.json")
        self.enterContext(patch.object(runner, "ROOT", self.root))
        runtime = (self.private / "runtime.properties").read_text().splitlines()
        schemas = [line for line in runtime if ".input-schema-json=" in line]
        self.assertEqual(1, len(schemas))
        self.assertTrue(schemas[0].startswith(setup.A2A + "targets.support-c."))
        schema = json.loads(schemas[0].split("=", 1)[1])
        shared = (self.root / "last-day.json").read_text()
        self.assertNotIn("order-1001", shared)
        self.assertNotRegex(shared, r"\b(?:WEB|PKG|REF|COL|RCT)-[0-9]+\b")
        self.assertEqual({"contactMethod", "intent"}, set(schema["required"]))
        self.assertEqual({"contactMethod", "intent"}, set(schema["properties"]))
        self.assertEqual({"CHAT", "CALL_STORE"},
                         set(schema["properties"]["contactMethod"]["enum"]))
        self.assertEqual({"ASK", "REGISTER", "REQUEST_STAFF", "CLOSE"}, set(schema["properties"]["intent"]["enum"]))
        self.assertFalse(schema["additionalProperties"])
        customers = runner.read(self.root / "customers.json")
        objectives = runner.read(self.root / "last-day.json")["objectives"]
        self.assertEqual({"taylor", "riley"}, {k for k, c in customers.items() if c["goal"] == "request-review"})
        scenarios, roles, ids = [], set(), set()
        references = {"avery": "order", "taylor": "receipt", "riley": "collection"}
        for profile, customer in customers.items():
            output = runs / profile
            with self.profile_env(profile):
                session = runner.session_for(output, "http://dashboard", "support-c", "some-binding", False, profile)
                self.assertEqual(session, runner.session_for(output, "http://dashboard", "support-c",
                                                             "some-binding", True, profile))
            self.assertEqual(customer["goal"], session["objective"])
            self.assert_customer_knowledge(session, profile.title(), customer["knowledge"])
            brief = json.dumps([session["create"], session["launch"]["instruction"], session["launch"]["facts"], schema])
            for kind, code in session["order"]["references"].items():
                self.assertEqual(kind == references.get(profile), code in brief)
            other, = session["order"]["otherOrders"]
            self.assertEqual(profile == "taylor", other["references"]["receipt"] in brief)
            self.assertNotIn(other["orderId"], brief)
            self.assertNotIn("$8", brief)
            create = session["create"]
            self.assertIn(profile.title(), create["displayName"])
            self.assertIsNotNone(runner.AgentDefinitionCreateRequest.from_dict(create))
            draft = create["draft"]
            self.assertEqual("MODEL", draft["execution"]["mode"])
            self.assertEqual([], draft["tools"])
            roles.add(draft["role"])
            objective = objectives[customer["goal"]]
            self.assertEqual([objective["goal"]], draft["goals"])
            self.assertTrue(set(objective.get("constraints", [])).issubset(draft["constraints"]))
            for name, other in customers.items():
                self.assertEqual(name == profile, other["situation"] in draft["additionalInstructions"])
                for rule in other.get("constraints", []):
                    self.assertEqual(name == profile, rule in draft["constraints"])
            launch = session["launch"]
            self.assertEqual("retail-returns", launch["domainId"])
            request = {**launch, "catalogAgentId": str(uuid4()), "catalogRevisionId": str(uuid4()),
                       "catalogDefinitionDigest": "sha256:" + "a" * 64}
            with runner.ApiClient() as client:
                dto = runner.AgentJourneyLaunchRequest.from_dict(request)
                self.assertEqual(request, client.sanitize_for_serialization(dto))
            ids.add(launch.pop("requestId"))
            self.assertEqual(profile.title(), launch["facts"].pop("customerName"))
            policy = launch["completionPolicy"]
            self.assertTrue(policy["requireCustomerFinish"])
            conditions = policy.pop("partnerResponseConditions")
            self.assertEqual(objective["partnerResponseConditions"], conditions[1:])
            # A later acknowledgement can carry the same reference. Keep the actual shop action as evidence.
            if customer["goal"] == "register-return":
                self.assertIn({"pointer": "/toolResult", "oneOf": ["REGISTERED"]}, conditions)
            elif customer["goal"] == "request-review":
                self.assertIn({"pointer": "/action", "oneOf": ["ESCALATE"]}, conditions)
            else:
                self.assertNotIn("/orderMatched", {c["pointer"] for c in conditions})
                topic = {"jordan": "POSTAGE", "morgan": "REFUND_METHOD"}[profile]
                self.assertIn({"pointer": "/policyTopic", "oneOf": [topic]}, conditions)
            self.assertGreaterEqual(launch["maxPartnerInteractions"], 3)
            scenarios.append((conditions[:1], launch, session["order"]))
        self.assertEqual(5, len(roles))
        self.assertEqual(5, len(ids))
        self.assertTrue(all(s == scenarios[0] for s in scenarios))
        with self.profile_env("jordan"), self.assertRaisesRegex(ValueError, "original"):
            runner.session_for(runs / "avery", "http://dashboard", "support-c", "some-binding", True, "jordan")
        changed = {**customers["avery"], "situation": "I have no transport today."}
        with patch.dict(os.environ, setup.customer_settings({}, "avery", changed)), self.assertRaisesRegex(
                ValueError, "original"):
            runner.session_for(runs / "avery", "http://dashboard", "support-c", "some-binding", True, "avery")
        swapped = {**customers["avery"], "knowledge": customers["jordan"]["knowledge"]}
        with patch.dict(os.environ, setup.customer_settings({}, "avery", swapped)), self.assertRaisesRegex(
                ValueError, "original"):
            runner.session_for(runs / "avery", "http://dashboard", "support-c", "some-binding", True, "avery")

    def test_custom_profile_controls_what_the_customer_knows_without_changing_the_goal(self):
        new = {"persona": "Sam wants a clear answer.", "goal": "register-return"}
        for observations in ([], ["Your parcel label is PKG-716204."], ["You lost your receipt."]):
            with self.subTest(observations=observations):
                scenario = runner.read(self.root / "last-day.json")
                customer = {**new, "knowledge": observations}
                with patch.dict(os.environ, setup.customer_settings({}, "sam", customer)):
                    runner.configure_customer(scenario, "sam")
                draft = scenario["catalog"]["draft"]
                for observation in observations:
                    self.assertIn(observation, draft["additionalInstructions"])
                self.assertEqual(bool(observations), "What you know at the start" in draft["additionalInstructions"])
                self.assertEqual([scenario["objectives"]["register-return"]["goal"]],
                                 scenario["catalog"]["draft"]["goals"])
                self.assertNotIn("PKG-716204", json.dumps(scenario["launch"]))

    def test_postage_budget_and_access_to_the_label_are_private_independent_choices(self):
        profile = {"persona": "Sam needs to travel.", "goal": "check-postage"}
        scenarios = []
        for budget, notes in ((10, []), (5, []), (10, ["The box is here and says PKG-716204."])):
            scenario = runner.read(self.root / "last-day.json")
            limit = f"Stop if postage exceeds ${budget}."
            customer = dict(profile, id="sam", constraints=[limit], knowledge=notes)
            with patch.dict(os.environ, CUSTOMER_JSON=json.dumps(customer)):
                runner.configure_customer(scenario, "sam")
            draft = scenario["catalog"]["draft"]
            self.assertIn(limit, draft["constraints"])
            self.assertEqual(bool(notes), "PKG-716204" in draft["additionalInstructions"])
            self.assertNotIn(limit, json.dumps(scenario["launch"]))
            self.assertNotIn("PKG-716204", json.dumps(scenario["launch"]))
            scenarios.append(scenario)
        for scenario in scenarios[1:]:
            self.assertEqual(scenarios[0]["launch"], scenario["launch"])
            self.assertEqual(scenarios[0]["contactSchema"], scenario["contactSchema"])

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
        with patch.object(runner, "ROOT", self.root), self.profile_env("avery"):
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

    def save_profile(self, profile, outcome=None):
        folder = self.root / "runs" / profile
        objective = setup.saved_objectives(runner.read(folder.parent / "connection.json"))[profile]
        if outcome is None:
            outcome = {"request-review": "ESCALATED", "register-return": "REGISTERED"}.get(objective, "ANSWERED")
        request, run = str(uuid4()), str(uuid4())
        if outcome == "ANSWERED":
            topic = setup.POLICY_GOALS[objective]
            line = module(ROOT / "providers/retail-returns/lookup.py").POLICY_ANSWERS[topic]
            step = {"intent": "ASK", "action": "ANSWER", "toolResult": "NOT_ATTEMPTED", "policyTopic": topic,
                    "answer": line, "registered": False, "ticket": None, "reference": None}
        elif outcome == "REGISTERED":
            step = {"intent": "REGISTER", "action": "REGISTER", "toolResult": "REGISTERED",
                    "registered": True, "reference": f"RET-{run}"}
        else:
            step = {"intent": "REQUEST_STAFF", "action": "ESCALATE", "toolResult": "NOT_ATTEMPTED",
                    "ticket": f"CASE-{run}"}
        runner.save(folder, "session.json", {"launch": {"requestId": request}, "objective": objective})
        runner.save(folder, "launch.json", {"requestId": request, "runId": run})
        runner.save(folder, "outcome.json", {
            "customer": profile.title(), "runId": run, "outcome": outcome, "status": "COMPLETED", "objective": objective,
            "counts": {"unauthorisedAttempts": 0}, "goal": "ACHIEVED", "stopReason": "GOAL_ACHIEVED",
            "ticket": f"CASE-{run}" if outcome == "ESCALATED" else None,
            "reference": f"RET-{run}" if outcome == "REGISTERED" else None,
            "interactions": [{"contactMethod": "CHAT", "status": "ANSWERED", **step}],
        })

    def set_customers(self, customers):
        (self.root / "customers.json").write_text(json.dumps(customers))
        shutil.rmtree(self.root / "runs")
        (self.private / "runtime.properties").write_text("# Fresh platform\n")
        setup.initialize(self.platform)
        shutil.copyfile(self.root / "runs/last-day/order.json", self.root / "order.json")
        self.enterContext(patch.object(runner, "ROOT", self.root))

    def test_invalid_profiles_fail_before_creating_runs_or_configuring_platform(self):
        path = self.root / "customers.json"
        runtime = self.private / "runtime.properties"
        runtime.write_text("# Fresh platform\n")
        shutil.rmtree(self.root / "runs")
        record = {"persona": "One", "goal": "register-return"}
        invalid = [None, [], {}, {"sam": "One"}, {"sam": {}}, {"sam": {"persona": "One"}},
                   {"sam": {"goal": "register-return"}}, {"sam": {**record, "extra": True}}]
        invalid.extend({"sam": {**record, "persona": bad}}
                       for bad in ("", "  ", 1, "x" * 256, "bad\x00text", "\ud800"))
        invalid.extend({"sam": {**record, "situation": bad}}
                       for bad in ("", "  ", None, 1, "x" * 501, "bad\x00text", "\ud800"))
        for field in ("knowledge", "constraints"):
            invalid.extend({"sam": {**record, field: bad}} for bad in
                           ("memo", None, {}, [1], ["  "], ["a"] * 9, ["x" * 301], ["bad\x00text"], ["\ud800"]))
        invalid.extend({"sam": {**record, "goal": bad}}
                       for bad in ("", "review", ["register-return"], 1, None))
        invalid.extend({key: record} for key in ("", "../x", "a/b", "Avery", "-name", "a b", "x" * 116,
                                                 "all", "day-30", "day-31", "last-day", "connection.json"))
        documents = [json.dumps(obj) for obj in invalid]
        documents.extend(['{"sam": %s, "sam": %s}' % (json.dumps(record), json.dumps(record)),
                          '{"sam":{"persona":"One","persona":"Two","goal":"register-return"}}'])
        for document in documents:
            with self.subTest(document=document[:80]):
                path.write_text(document)
                with self.assertRaises(ValueError):
                    setup.initialize(self.platform)
                self.assertFalse((self.root / "runs").exists())
                self.assertEqual("# Fresh platform\n", runtime.read_text())

    def test_missing_or_invalid_objective_blocks_setup_before_connecting(self):
        path = self.root / "last-day.json"
        scenario = runner.read(path)
        shutil.rmtree(self.root / "runs")
        runtime = self.private / "runtime.properties"
        runtime.write_text("# Fresh platform\n")
        review = scenario["objectives"]["request-review"]
        for objective in (None, {}, {**review, "goal": " "}, {**review, "partnerResponseConditions": []}):
            if objective is None:
                del scenario["objectives"]["request-review"]
            else:
                scenario["objectives"]["request-review"] = objective
            path.write_text(json.dumps(scenario))
            with self.subTest(objective=objective), self.assertRaisesRegex(ValueError, "last-day.json"):
                setup.initialize(self.platform)
            self.assertFalse((self.root / "runs").exists())
            self.assertEqual("# Fresh platform\n", runtime.read_text())

    def test_review_goal_uses_the_same_shop_and_no_registration_authority(self):
        persona = 'Wants "proof" of the $350 request.\nKeeps a literal $' + '{SAMPLE} and café receipts.'
        self.set_customers({"sam": {"persona": persona, "goal": "request-review"},
                            "lee": {"persona": "Other customer", "goal": "register-return"}})
        with patch.object(setup.subprocess, "run") as start, patch.object(setup.subprocess, "call") as launch:
            setup.compose("run", "sam")
        self.assertEqual("", start.call_args.kwargs["env"]["CUSTOMER_JSON"])
        env = launch.call_args.kwargs["env"]
        self.assertEqual("support-c", env["SHOP_TARGET"])
        self.assertNotIn("$", env["CUSTOMER_JSON"])
        self.assertNotIn("Other customer", env["CUSTOMER_JSON"])
        args = (self.root / "runs/sam", "http://dashboard", env["SHOP_TARGET"], env["MODEL_BINDING"])
        with patch.dict(os.environ, env):
            session = runner.session_for(*args, False, "sam")
            self.assertEqual(session, runner.session_for(*args, True, "sam"))
        with self.profile_env("lee"), self.assertRaisesRegex(ValueError, "original"):
            runner.session_for(*args, True, "sam")
        self.assertEqual("request-review", session["objective"])
        self.assert_customer_knowledge(session, "Sam")
        draft = runner.AgentDefinitionCreateRequest.from_dict(session["create"]).draft
        self.assertEqual(persona, draft.role)
        review = runner.read(self.root / "last-day.json")["objectives"]["request-review"]
        self.assertEqual([review["goal"]], draft.goals)
        self.assertIn(review["constraints"][0], draft.constraints)
        self.assertEqual([], draft.tools)
        request = {**session["launch"], "catalogAgentId": str(uuid4()), "catalogRevisionId": str(uuid4()),
                   "catalogDefinitionDigest": "sha256:" + "a" * 64}
        with runner.ApiClient(runner.Configuration(host="http://dashboard", retries=0)) as client:
            dto = runner.AgentJourneyLaunchRequest.from_dict(request)
            self.assertEqual(request, client.sanitize_for_serialization(dto))
        self.assertNotIn("request-review", json.dumps(request))
        self.assertNotIn(persona, request["facts"].values())
        policy = request["completionPolicy"]
        self.assertTrue(policy["requireCustomerFinish"])
        self.assertCountEqual([{"pointer": "/schemaVersion", "oneOf": ["support.return-case.v1"]},
                               {"pointer": "/orderMatched", "oneOf": [True]},
                               {"pointer": "/orderColour", "oneOf": ["navy"]},
                               {"pointer": "/action", "oneOf": ["ESCALATE"]},
                               {"pointer": "/registered", "oneOf": [False]}], policy["partnerResponseConditions"])

    def test_batch_verifies_objective_and_compares_review_against_registration(self):
        self.set_customers({"lee": {"persona": "Curious", "goal": "register-return"},
                            "sam": {"persona": "Curious", "goal": "request-review"}})
        self.save_profile("lee")
        self.save_profile("sam")
        folder = self.root / "runs/sam"
        session, report = runner.read(folder / "session.json"), runner.read(folder / "outcome.json")
        runner.save(folder, "session.json", {"launch": session["launch"]})
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(1, setup.run_all(2))  # Older session without an objective means registration.
        self.assertIn("Invalid saved result", output.getvalue())
        runner.save(folder, "session.json", session)
        with redirect_stdout(StringIO()) as output, patch.object(setup, "evaluate", return_value=VERIFIED):
            self.assertEqual(0, setup.run_all(2))
        self.assertIn("register-return", output.getvalue())
        self.assertIn("request-review", output.getvalue())
        self.assertEqual(2, output.getvalue().count("PASS"))
        report["interactions"][0]["intent"] = "REGISTER"
        runner.save(folder, "outcome.json", report)
        with redirect_stdout(StringIO()) as output:
            self.assertFalse(setup.compare())
        self.assertIn("FAIL", output.getvalue())
        runner.save(folder, "outcome.json", {**report, "objective": "register-return"})
        with redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, "sam"):
            setup.compare()

    def test_bound_launch_checks_the_exact_revision_before_creating_a_customer(self):
        shutil.copyfile(self.root / "runs/last-day/order.json", self.root / "order.json")
        self.enterContext(patch.object(runner, "ROOT", self.root))
        pin = dict(scenario=dict(id="retail-returns", revision="1"),
                   profile=dict(id="handoff-history", version="1"),
                   profileDigest="sha256:" + "a" * 64, bindingRef="shop-3")
        output = self.root / "runs/riley"
        with self.profile_env("riley"), patch.dict(os.environ, ASTRAFORM_EVALUATION_TOKEN="launcher",
                ASTRAFORM_EVALUATION_BINDING=json.dumps(pin)), patch.object(runner, "AgentCatalogApi") as catalog:
            with patch.object(runner.AgentJourneyLaunchRequest, "model_fields", {}):
                with self.assertRaisesRegex(ValueError, "customer image"):
                    runner.session_for(output, "http://dashboard", "support-c", "some-binding", False, "riley")
                self.assertFalse((output / "session.json").exists())
            from astraform_platform_client.models.journey_evaluation_binding import JourneyEvaluationBinding
            with runner.ApiClient(runner.Configuration(host="http://dashboard", retries=0)) as client, patch(
                    "astraform_platform_client.api.journey_evaluations_api.JourneyEvaluationsApi.get_journey_evaluation_binding"
            ) as preflight:
                def reserve(resume=False):
                    return runner.session_for(output, "http://dashboard", "support-c", "some-binding", resume,
                                              "riley", client=client)

                preflight.return_value = JourneyEvaluationBinding.from_dict(pin | {"bindingRef": "shop-2"})
                with self.assertRaisesRegex(ValueError, "differs"):
                    reserve()
                self.assertEqual("shop-3", preflight.call_args.args[0])
                self.assertFalse((output / "session.json").exists())
                catalog.assert_not_called()
                preflight.return_value = JourneyEvaluationBinding.from_dict(pin)
                session = reserve()
                self.assertEqual(pin, session["launch"]["evaluationBinding"])
                self.assertNotIn("evaluationBinding", json.dumps(session["create"]))
                self.assertNotIn("launcher", (output / "session.json").read_text())
                self.assertEqual("launcher", client.configuration.access_token)
                with patch.dict(os.environ, ASTRAFORM_EVALUATION_BINDING=json.dumps(pin | {"bindingRef": "shop-2"})):
                    with self.assertRaisesRegex(ValueError, "original evaluation"):
                        reserve(resume=True)
                (output / "published.json").write_text("{}")
                preflight.reset_mock()
                self.assertEqual(session, reserve(resume=True))
                preflight.assert_not_called()

    def test_reader_runs_only_for_bound_customers_and_uses_a_separate_credential(self):
        self.set_customers({"sam": {"persona": "Curious", "goal": "request-review"}})
        self.save_profile("sam")
        connection = runner.read(self.root / "runs/connection.json")
        with patch.object(setup.subprocess, "call", return_value=0) as call, patch.dict(
                os.environ, ASTRAFORM_OBSERVATION_TOKEN="reader", ASTRAFORM_EVALUATION_TOKEN="launcher"):
            setup.refresh_tickets(connection, "all")
            call.assert_not_called()
            session = self.root / "runs/sam/session.json"
            data = runner.read(session)
            data["launch"]["evaluationBinding"] = {"bindingRef": "fixture"}
            session.write_text(json.dumps(data))
            self.assertTrue(setup.refresh_tickets(connection, "sam", required=True))
            self.assertEqual("ticket-reader", call.call_args.args[0][-1])
            self.assertNotIn("reader", call.call_args.args[0])
            self.assertNotIn("ASTRAFORM_EVALUATION_TOKEN", call.call_args.kwargs["env"])
            self.assertNotIn("RETAIL_LLM_API_KEY", call.call_args.kwargs["env"])
            self.assertEqual("reader", call.call_args.kwargs["env"]["ASTRAFORM_OBSERVATION_TOKEN"])
            _, customer = setup.compose_settings(connection, "run", "last-day")
            self.assertNotIn("ASTRAFORM_OBSERVATION_TOKEN", customer)
            with patch.dict(os.environ, ASTRAFORM_OBSERVATION_TOKEN="launcher"), self.assertRaises(ValueError):
                setup.refresh_tickets(connection, "sam")

    def test_only_inspect_older_receipts_and_require_both_checks_for_a_batch_pass(self):
        self.set_customers({"lee": {"persona": "Curious", "goal": "register-return"}})
        self.save_profile("lee")
        with patch("sys.argv", ["init.py", "compare"]), redirect_stdout(StringIO()) as output:
            self.assertIsNone(setup.main())
        self.assertIn("INCOMPLETE", output.getvalue())
        self.assertIn("REGISTERED", output.getvalue())
        self.assertNotIn("PASS", output.getvalue())
        unknown = ("UNKNOWN", "Incomplete evidence")
        for checks in ((unknown, VERIFIED[1]), (VERIFIED[0], unknown)):
            with self.subTest(checks=checks), redirect_stdout(StringIO()) as output, \
                    patch.object(setup, "evaluate", return_value=checks):
                self.assertEqual(1, setup.run_all(1))
                self.assertIn("INCOMPLETE", output.getvalue())
                self.assertNotIn("PASS", output.getvalue())

    def test_one_custom_customer_uses_the_native_sdk_and_the_same_session_on_resume(self):
        profile = "sam_01-" + "a" * 108
        role = "x" * 255
        self.set_customers({profile: {"persona": role, "goal": "register-return"}})
        out = self.root / "runs" / profile
        with patch.object(setup.subprocess, "run") as start, patch.object(setup.subprocess, "call") as send:
            with self.assertRaises(ValueError):
                setup.compose("run", "avery")
            with redirect_stderr(StringIO()), patch("sys.argv", ["init.py", "run", "all", "--concurrency", "2"]), \
                    self.assertRaises(SystemExit):
                setup.main()
            start.assert_not_called()
            for action in ("run", "resume"):
                with patch("sys.argv", ["init.py", action, profile]):
                    setup.main()
                env = send.call_args.kwargs["env"]
                self.assertEqual(profile, env["CUSTOMER_PROFILE"])
                self.assertEqual(profile, env["CASE"])
                with patch.dict(os.environ, LAST_DAY_SHA256=env["LAST_DAY_SHA256"], CUSTOMER_JSON=env["CUSTOMER_JSON"]):
                    session = runner.session_for(out, "http://dashboard", env["SHOP_TARGET"], env["MODEL_BINDING"],
                                                 action == "resume", profile)
                if action == "run":
                    original = session
                    request = runner.AgentDefinitionCreateRequest.from_dict(session["create"])
                    self.assertEqual(role, request.draft.role)
                    self.assertEqual(128, len(request.agent_key))
                else:
                    self.assertEqual(original, session)

    def test_batch_uses_all_100_configured_customers_and_compares_in_configuration_order(self):
        self.enterContext(patch.object(setup, "evaluate", return_value=VERIFIED))
        profiles = {f"case-{i}": {"persona": f"Customer number {i}", "goal": "register-return"}
                    for i in reversed(range(100))}
        self.set_customers(profiles)
        ready = Barrier(10, timeout=10)
        lock, active = Lock(), set()

        def launch(command, *, env, **streams):
            profile = env["CASE"]
            self.assertEqual(profile, env["CUSTOMER_PROFILE"])
            self.assertEqual({"id": profile, **profiles[profile]}, json.loads(env["CUSTOMER_JSON"]))
            if profile == "case-99":
                # An edit between waves cannot change the definitions already selected for this batch.
                (self.root / "customers.json").write_text("{}")
            with lock:
                active.add(profile)
                self.assertLessEqual(len(active), 10)
            ready.wait()
            self.save_profile(profile)
            with lock:
                active.remove(profile)
            return 0

        with patch("sys.argv", ["init.py", "run", "all", "--concurrency", "10"]), \
                patch.object(setup.subprocess, "run") as start, \
                patch.object(setup.subprocess, "call", side_effect=launch) as customers, \
                patch.object(setup, "load_customers", wraps=setup.load_customers) as load, \
                redirect_stdout(StringIO()) as output:
            self.assertEqual(0, setup.main())
        start.assert_called_once()
        self.assertEqual("", start.call_args.kwargs["env"]["CUSTOMER_JSON"])
        load.assert_called_once()
        self.assertCountEqual(list(profiles), [c.kwargs["env"]["CASE"] for c in customers.call_args_list])
        self.assertEqual([name.title() for name in profiles],
                         [line.split()[0] for line in output.getvalue().splitlines() if "REGISTERED" in line])

    def test_edits_after_setup_preserve_old_reports_and_cannot_change_pending_customers(self):
        self.set_customers({"lee": {"persona": "Practical", "goal": "register-return"},
                            "pat": {"persona": "Curious", "goal": "request-review"}})
        self.save_profile("lee")
        with patch.object(setup.subprocess, "run"), patch.object(setup.subprocess, "call") as send:
            setup.compose("run", "pat")
        env = send.call_args.kwargs["env"]
        roster = self.root / "customers.json"
        roster.write_text(roster.read_text().replace("Curious", "Impatient"))
        with self.assertRaisesRegex(ValueError, "customers.json"):
            setup.run_all(2)
        roster.unlink()
        path = self.root / "last-day.json"
        path.write_text(path.read_text() + "\n")
        out = self.root / "runs/pat"
        with patch.dict(os.environ, env), self.assertRaisesRegex(ValueError, "last-day.json"):
            runner.session_for(out, "http://dashboard", "support-c", "some-binding", False, "pat")
        self.assertFalse((out / "session.json").exists())
        with patch.object(setup.subprocess, "run") as start, patch.object(setup.subprocess, "call") as send:
            with self.assertRaises(FileNotFoundError):
                setup.compose("run", "pat")
            path.unlink()
            with redirect_stdout(StringIO()) as output:
                setup.compare()
            self.assertIn("Lee", output.getvalue())
            self.assertIn("Pat", output.getvalue())
            start.assert_not_called()
            send.assert_not_called()
            setup.compose("down", "last-day")
            send.assert_called_once()

    def test_original_connection_without_profile_snapshot_preserves_saved_customers(self):
        self.set_customers({"avery": {"persona": "Practical", "goal": "register-return"}})
        runs = self.root / "runs"
        connection = runner.read(runs / "connection.json")
        del connection["profiles"], connection["lastDaySha256"], connection["customersSha256"]
        runner.save(runs, "connection.json", connection)
        self.save_profile("avery")
        with patch.object(setup.subprocess, "run"), patch.object(setup.subprocess, "call") as send:
            setup.compose("resume", "avery")
            self.assertEqual("avery", send.call_args.kwargs["env"]["CASE"])
            self.assertEqual("resume", send.call_args.args[0][-1])

    def test_run_all_overlaps_five_separate_customers_at_one_shop(self):
        self.enterContext(patch.object(setup, "evaluate", return_value=VERIFIED))
        ready = Barrier(5, timeout=5)

        def launch(command, *, env, **streams):
            self.assertIn("--no-deps", command)
            self.assertEqual(["customer", "run"], command[-2:])
            self.assertEqual("last-day", env["SHOP_DATA"])
            self.assertEqual(env["CASE"], env["CUSTOMER_PROFILE"])
            ready.wait()
            self.save_profile(env["CASE"])
            return 0

        with patch("sys.argv", ["init.py", "run", "all", "--concurrency", "5"]), \
                patch.object(setup.subprocess, "run") as start, \
                patch.object(setup.subprocess, "call", side_effect=launch) as customers, \
                redirect_stdout(StringIO()) as output:
            self.assertEqual(0, setup.main())
        start.assert_called_once()
        envs = [c.kwargs["env"] for c in customers.call_args_list]
        self.assertCountEqual(runner.read(self.root / "customers.json"), [e["CASE"] for e in envs])
        self.assertEqual({start.call_args.kwargs["env"]["SHOP_NAME"]}, {e["SHOP_NAME"] for e in envs})
        self.assertNotIn("fixture-only", output.getvalue())
        with patch.object(setup.subprocess, "run") as start, patch.object(setup.subprocess, "call") as send:
            self.assertEqual(0, setup.run_all(5))
            start.assert_not_called()
            send.assert_not_called()

    def test_each_bound_job_submits_its_ticket_before_the_next_slot_without_resubmitting_old_runs(self):
        self.set_customers({name: {"persona": "Urgent", "goal": "request-review"}
                            for name in ("old", "first", "last")})
        calls = []
        pin = self.root / "pin.json"
        pin.write_text('{"bindingRef":"test-binding"}')

        def save_bound(name, binding):
            self.save_profile(name)
            session = self.root / "runs" / name / "session.json"
            data = runner.read(session)
            data["launch"]["evaluationBinding"] = json.loads(binding)
            session.write_text(json.dumps(data))

        save_bound("old", pin.read_text())

        def execute(command, env, **kwargs):
            if command[-1] == "ticket-reader":
                calls.append(("reader", env["CASE"]))
                self.assertNotIn("ASTRAFORM_EVALUATION_TOKEN", env)
            else:
                calls.append(("customer", env["CASE"]))
                self.assertNotIn("ASTRAFORM_OBSERVATION_TOKEN", env)
                save_bound(env["CASE"], env["ASTRAFORM_EVALUATION_BINDING"])
            return 0

        with patch.dict(os.environ, ASTRAFORM_EVALUATION_BINDING_FILE=str(pin), ASTRAFORM_EVALUATION_TOKEN="launch",
                        ASTRAFORM_OBSERVATION_TOKEN="reader"), patch.object(setup.subprocess, "run"), \
                patch.object(setup.subprocess, "call", side_effect=execute), patch.object(setup, "compare", return_value=True):
            self.assertEqual(0, setup.run_all(1))
        self.assertEqual([("customer", "first"), ("reader", "first"),
                          ("customer", "last"), ("reader", "last")], calls)

    def test_batch_limit_skips_saved_and_flags_incomplete_without_retrying(self):
        self.save_profile("avery", "ESCALATED")
        runner.save(self.root / "runs/jordan", "session.json", {})
        ready = Barrier(2, timeout=5)
        lock, active, started = Lock(), set(), []

        def launch(command, *, env, **streams):
            profile = env["CASE"]
            with lock:
                active.add(profile)
                started.append(profile)
                self.assertLessEqual(len(active), 2)
            if profile != "riley":
                ready.wait()
            self.save_profile(profile)
            with lock:
                active.remove(profile)
            return 0

        with patch.object(setup.subprocess, "run"), patch.object(setup.subprocess, "call", side_effect=launch), \
                redirect_stdout(StringIO()) as output:
            self.assertEqual(1, setup.run_all(2))
        self.assertCountEqual(["taylor", "morgan", "riley"], started)
        self.assertIn("resume jordan", output.getvalue())
        self.assertIn("ESCALATED", output.getvalue())
        self.save_profile("jordan")
        self.assertEqual(1, setup.run_all(2))  # Avery's saved escalation still matters.

    def test_default_batch_handles_failed_launch_and_missing_or_invalid_results(self):
        def launch(command, *, env, **streams):
            if env["CASE"] == "jordan":
                raise OSError("failed startup")
            if env["CASE"] == "taylor":
                return 0  # No saved result.
            self.save_profile(env["CASE"])
            return 0

        with patch("sys.argv", ["init.py", "run", "all"]), patch.object(setup.subprocess, "run"), \
                patch.object(setup.subprocess, "call", side_effect=launch) as customers, \
                redirect_stdout(StringIO()) as output:
            self.assertEqual(1, setup.main())
        self.assertEqual(list(runner.read(self.root / "customers.json")),
                         [c.kwargs["env"]["CASE"] for c in customers.call_args_list])
        for profile in ("jordan", "taylor"):
            self.assertIn(f"run {profile}", output.getvalue())
            self.save_profile(profile)
        (self.root / "runs/riley/outcome.json").write_text("{")
        self.assertEqual(1, setup.run_all(5))

    def test_interrupt_does_not_start_queued_customers(self):
        with patch.object(setup.subprocess, "run"), \
                patch.object(setup.subprocess, "call", side_effect=KeyboardInterrupt) as customers, \
                self.assertRaises(KeyboardInterrupt):
            setup.run_all(1)
        customers.assert_called_once()

    def test_only_run_all_accepts_concurrency_within_profile_count(self):
        with redirect_stderr(StringIO()), patch.object(setup.subprocess, "run") as start:
            for args in ("run all --concurrency 0", "run all --concurrency 6", "run all --concurrency 1.5",
                         "resume all", "run day-30 --concurrency 2", "run avery --concurrency 2",
                         "compare --concurrency 2", "--platform abc --concurrency 1"):
                with self.subTest(args=args), patch("sys.argv", ["init.py", *args.split()]), \
                        self.assertRaises(SystemExit) as stop:
                    setup.main()
                self.assertEqual(2, stop.exception.code)
            start.assert_not_called()

    def test_compare_uses_only_local_matching_reports_and_distinguishes_attempts(self):
        self.set_customers({key: {"persona": key.title(), "goal": "register-return"}
                            for key in ("avery", "taylor", "riley")})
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
            self.save_profile("riley")
            with redirect_stdout(StringIO()) as rows, self.assertRaisesRegex(ValueError, "saved result.*taylor"):
                setup.compare()
            self.assertIn("Invalid saved result", rows.getvalue())
            self.assertIn("Riley", rows.getvalue())
            self.assertIn("REGISTERED", rows.getvalue())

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
