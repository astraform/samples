"""Campaign selection, bounded launch admission and local recovery without Docker."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import importlib.util
from io import StringIO
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from zipfile import ZipFile

SOURCE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("campaign_host", SOURCE / "init.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)
profiles = runpy.run_path(str(SOURCE / "customers.py"))


class CampaignCommands(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(host, "ROOT", self.root))
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))
        self.runs = self.root / "runs"
        self.runs.mkdir()
        (self.root / "private").mkdir()
        for name in ("customers.py", "customers.json", "review.py"):
            shutil.copy(SOURCE / name, self.root / name)
        self.roster = self.root / "customers.json"
        self.scenario = self.root / "scenario.json"
        shutil.copy(SOURCE / "sample-configuration.json", self.scenario)
        self.connection = self.root / "private/connection.json"
        self.configure(json.loads(self.roster.read_text()))
        self.enterContext(patch.object(host, "compose_settings", return_value=(
            ["docker", "compose"], {"COMPOSE_PROJECT_NAME": "demo", "ASTRAFORM_NETWORK": "platform_default"})))
        self.docker = self.enterContext(patch.object(host.subprocess, "run"))
        self.docker.return_value.returncode = 0

    def configure(self, customers):
        self.roster.write_text(json.dumps(customers))
        self.connection.write_text(json.dumps({
            "starterProject": "demo", "project": "platform",
            "customersSha256": sha256(self.roster.read_bytes()).hexdigest(),
            "scenarioSha256": sha256(self.scenario.read_bytes()).hexdigest()}))

    def saved(self, name, confirmed=True, status="COMPLETED"):
        folder = self.runs / name
        folder.mkdir(exist_ok=True)
        sample = profiles["select"](self.scenario, name)
        template = sample["launchRequestTemplate"]
        template["requestId"] = name + "-request"
        created = {"catalogAgentId": name + "-agent"}
        published = {"catalogRevisionId": "revision", "catalogDefinitionDigest": "digest"}
        request = profiles["launch_request"](template, created, published)
        session = dict(apiBase="http://dashboard:8084", starterProject="demo", scenario=sample)
        for file, doc in [("session", session), ("created", created), ("published", published),
                          ("launch-request", request)]:
            (folder / (file + ".json")).write_text(json.dumps(doc))
        if confirmed:
            (folder / "launch.json").write_text(json.dumps(dict(request, runId=name + "-run")))
            if status:
                (folder / "run.json").write_text(json.dumps(dict(runId=name + "-run", status=status)))
        return folder

    def test_review_findings_belong_to_the_event_and_not_the_customer_brief(self):
        schema = json.loads((SOURCE / "input.schema.json").read_text())
        self.assertEqual("launch-readiness", schema["properties"]["scenario"]["const"])
        self.assertEqual(["scenario"], schema["required"])
        for source in ("sample-configuration.json", "current-state-configuration.json"):
            for key in json.loads(self.roster.read_text()):
                with self.subTest(variant=source, customer=key):
                    sample = profiles["select"](SOURCE / source, key)
                    launch = sample["launchRequestTemplate"]
                    brief = json.dumps([sample["catalogDraftRequest"], launch["instruction"],
                                        launch["facts"], launch["initialAgentState"], schema]).lower()
                    self.assertIn("09:00 utc", brief)
                    for clue in ("production studio", "licence", "licensing", "rightsholder", "documentsupplier",
                                 "launch-blocker", "external dependenc", "unblock_plan", "escalate", "photograph"):
                        self.assertNotIn(clue, brief)
                    work, = launch["domain"]["personaConfiguration"]["scheduledWork"]
                    self.assertEqual("09:00", work["time"])
                    self.assertIn("production studio", work["payload"]["reviewFinding"])
                    self.assertEqual("MISSING", work["payload"]["reviewFacts"]["licenceDocument"]["value"])
                    policy = launch["completionPolicy"]
                    self.assertEqual("RESOLVE_TRUSTED", policy["requestFactBindingMode"])
                    self.assertEqual({f"/{name}": f"/domain/observation/selectedReview/{name}"
                                      for name in ("campaignKey", "queueState", "reviewSummary", "approvalId", "reviewFacts")},
                                     {b["requestPointer"]: b["factPointer"] for b in policy["requestFactBindings"]})

    def test_custom_customers_keep_review_timing_and_trusted_facts(self):
        self.configure({"case-23": {"persona": "I check all dates.", "goal": "Understand the next step."},
                        "skeptic": {"name": "Case-23", "persona": "I need proof.", "goal": "Check who is responsible."}})
        for source in ("sample-configuration.json", "current-state-configuration.json"):
            shutil.copy(SOURCE / source, self.scenario)
            baseline = json.loads(self.scenario.read_text())
            original = baseline["launchRequestTemplate"]
            for key in ("case-23", "skeptic"):
                sample = profiles["select"](self.scenario, key)
                template = sample["launchRequestTemplate"]
                self.assertEqual(key, template["domain"]["personaConfiguration"]["personaName"])
                self.assertEqual("Case-23", template["facts"]["customerName"])
                self.assertEqual("neutral", template["initialAgentState"]["preferences"]["tone"])
                for field in ("logicalTimeEpochMs", "logicalHorizonEpochMs", "completionPolicy"):
                    self.assertEqual(original[field], template[field])
                self.assertEqual(original["domain"]["personaConfiguration"]["scheduledWork"],
                                 template["domain"]["personaConfiguration"]["scheduledWork"])
                goals = sample["catalogDraftRequest"]["draft"]["goals"]
                self.assertEqual(baseline["catalogDraftRequest"]["draft"]["goals"], goals[:-1])
                self.assertEqual(json.loads(self.roster.read_text())[key]["goal"], goals[-1])
            self.assertEqual("case-23", profiles["select"](self.scenario, None)["profile"])

    def test_one_customer_and_advanced_compose_are_distinct(self):
        with patch.object(host, "compare", return_value=True) as compare:
            self.assertEqual(0, host.starter(["run", "alex", "--timeout", "50"]))
            self.assertEqual(["alex"], list(compare.call_args.args[0]))
        args = self.docker.call_args.args[0]
        self.assertEqual("alex", args[args.index("--profile") + 1])
        self.assertEqual(50, float(args[args.index("--timeout") + 1]))
        for command in ("run --rm customer --profile quinn --output /runs/one", "config --quiet", "down"):
            host.starter(command.split())
            self.assertEqual(["docker", "compose", *command.split()], self.docker.call_args.args[0])

    def test_batch_uses_the_initial_roster_and_caps_outstanding_customers(self):
        customers = {f"team-{n}": {"persona": f"Customer {n}", "goal": f"Review {n}"} for n in range(100)}
        self.configure(customers)
        barrier = threading.Barrier(5, timeout=10)
        lock = threading.Lock()
        seen = set()
        active = peak = 0

        def execute(command, *, env, **kwargs):
            nonlocal active, peak
            if "run" in command:
                name = command[command.index("--profile") + 1]
                with lock:
                    self.assertNotIn(name, seen)
                    active += 1
                    peak = max(peak, active)
                    seen.add(name)
                    if len(seen) == 1:
                        self.roster.write_text("{}")
                    first_group = len(seen) <= 5
                if first_group:
                    barrier.wait()
                selected = profiles["select"](self.scenario, name, env["CAMPAIGN_CUSTOMER_JSON"],
                                              env["CAMPAIGN_SCENARIO_SHA256"])
                self.assertEqual(customers[name]["goal"], selected["catalogDraftRequest"]["draft"]["goals"][-1])
                self.assertEqual("/" + name, env["CAMPAIGN_RUN_SUFFIX"])
                self.assertEqual("/runs/" + name, command[command.index("--output") + 1])
                with lock:
                    active -= 1
            return subprocess.CompletedProcess(command, 0)

        self.docker.side_effect = execute
        with patch.object(host, "compare", return_value=True):
            self.assertEqual(0, host.starter(["run", "all", "--concurrency", "5"]))
        self.assertEqual((set(customers), 5), (seen, peak))
        self.assertEqual(101, self.docker.call_count)
        self.assertEqual("agency", self.docker.call_args_list[0].args[0][-1])

    def test_repeating_batch_keeps_saved_sessions_and_continues_after_prelaunch_failure(self):
        self.saved("quinn")
        self.docker.side_effect = [subprocess.CompletedProcess([], code) for code in (0, 1, 0, 0, 0)]
        with patch.object(host, "compare", return_value=True):
            self.assertEqual(1, host.starter(["run", "all"]))
        started = [call.kwargs["env"]["CAMPAIGN_RUN_SUFFIX"] for call in self.docker.call_args_list[1:]]
        self.assertEqual(["/alex", "/devon", "/blair", "/taylor"], started)
        with self.assertRaisesRegex(ValueError, "resume quinn"):
            host.starter(["run", "quinn"])

    def test_timeout_and_uncertain_launch_retain_both_slots_until_resumed(self):
        def execute(command, **kwargs):
            if "run" in command:
                name = command[command.index("--profile") + 1]
                self.saved(name, confirmed=name == "quinn", status="RUNNING")
                return subprocess.CompletedProcess(command, 3)
            return subprocess.CompletedProcess(command, 0)

        self.docker.side_effect = execute
        for attempt in range(2):
            with redirect_stderr(StringIO()) as hints:
                self.assertEqual(1, host.starter(["run", "all", "--concurrency", "2"]))
            self.assertEqual(3 if attempt == 0 else 0, self.docker.call_count)
            self.assertEqual({"quinn", "alex"}, {f.name for f in self.runs.iterdir()})
            for name in ("quinn", "alex"):
                self.assertIn(f"./starter.sh resume {name}", hints.getvalue())
            self.docker.reset_mock()

    def test_resume_inspects_accepted_run_and_replays_only_unconfirmed_launch(self):
        for name, confirmed in (("quinn", True), ("alex", False)):
            folder = self.saved(name, confirmed)
            host.starter(["resume", name])
            command = self.docker.call_args.args[0]
            self.assertEqual(["--inspect", "quinn-run"] if confirmed else ["--resume-launch"],
                             command[command.index("--wait") + 1:])
            self.assertNotIn("CAMPAIGN_CUSTOMER_JSON", self.docker.call_args.kwargs["env"])
            self.docker.reset_mock()
            request = folder / "launch-request.json"
            request.write_text(json.dumps({**json.loads(request.read_text()), "instruction": "Changed."}))
            with self.assertRaises(ValueError):
                host.starter(["resume", name])
            self.docker.assert_not_called()

    def test_invalid_commands_configuration_drift_and_concurrent_process_stop_before_launch(self):
        import fcntl
        with self.connection.open() as connection:
            fcntl.flock(connection, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, "Another"):
                host.starter(["run", "all"])
        for command in ("run ../unsafe", "run missing", "run all --concurrency 0", "run all --concurrency 6",
                        "run quinn --concurrency 2", "resume all", "resume quinn --concurrency 3",
                        "compare all", "run all --timeout inf", "run --rm", "run"):
            with self.subTest(command=command), self.assertRaises(SystemExit) as error:
                host.starter(command.split())
            self.assertEqual(2, error.exception.code)
        for path in (self.roster, self.scenario):
            contents = path.read_bytes()
            path.write_bytes(contents + b" ")
            with self.assertRaisesRegex(ValueError, "Restore"):
                host.starter(["run", "all"])
            path.write_bytes(contents)
        self.docker.assert_not_called()

    def archive(self, folder, goal="ACHIEVED", decision="FINISH", disposition="UNBLOCK_PLAN",
                damaged=False, observed=True, text="Ask the campaign lead to verify the licence."):
        request = json.loads((folder / "launch-request.json").read_text())
        run_id = folder.name + "-run"
        receipt = {"remoteState": "TASK_STATE_COMPLETED", "text": json.dumps({
            "schemaVersion": "marketing.creative-agency.response.v1", "disposition": disposition,
            "scenario": "launch-blocker", "responseText": text})}
        events = []
        for event_type, data in [("EXTERNAL_A2A_REQUESTED", dict(a2aReceipt=receipt, targetAgentKey="creative-agency")),
                                 ("AGENT_DECISION_REQUESTED", dict(outcome=dict(decision=decision)))]:
            events.append({"eventType": "agent-journey.runtime-event-completed", "runId": run_id, "eventId": event_type,
                           "payload": dict(status="COMPLETED", runtimeEventType=event_type,
                                           result=dict(**data, runId=run_id, eventId=event_type),
                                           a2aInvocation={"receipt": {"content": receipt}})})
        exchange = {"partnerEventId": events[0]["eventId"], "result": events[0]["payload"]["result"]}
        events[1]["payload"]["inputEvidence"] = {"content": {"confirmedPartnerExchange": exchange} if observed else {}}
        metadata = dict(request, agentJourneyRequestId=request["requestId"], coordinationPlan=request,
                        nativeProgress=dict(customerDecision=decision, customerStatus="FINISHED", goal=dict(status=goal)))
        run = {"runId": run_id, "status": "COMPLETED", "eventCount": len(events), "metadata": metadata}
        files = {"run.json": json.dumps(run), "events.jsonl": "\n".join(map(json.dumps, events))}
        hashes = {key: "sha256:" + sha256(raw.encode()).hexdigest() for key, raw in files.items()}
        if damaged:
            files["events.jsonl"] += "\n"
        with ZipFile(folder / "evidence.zip", "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
            archive.writestr("checksums.json", json.dumps(hashes))

    def test_offline_compare_rechecks_exports_and_requires_a_finished_goal(self):
        self.configure({"quinn": {"persona": "I check dates.", "goal": "Clarify next steps."}})
        folder = self.saved("quinn")
        self.archive(folder)
        (folder / "run.json").write_text("{}")
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(0, host.starter(["compare"]))
        self.assertIn("UNBLOCK_PLAN", output.getvalue())
        self.assertIn("PASS", output.getvalue())
        for change in (dict(damaged=True), dict(goal="HORIZON_REACHED"), dict(disposition="AWAIT_REVIEW"),
                       dict(decision="WAIT"), dict(text=""), dict(observed=False)):
            with self.subTest(change=change):
                self.archive(folder, **change)
                self.assertEqual(1, host.starter(["compare"]))
        self.docker.assert_not_called()

    def test_compare_and_resume_refuse_different_installation_or_customer(self):
        quinn = self.saved("quinn")
        alex = self.saved("alex")
        self.saved("devon")
        self.archive(quinn)
        self.archive(alex)
        shutil.copy(alex / "evidence.zip", quinn / "evidence.zip")
        session = alex / "session.json"
        session.write_text(json.dumps(dict(json.loads(session.read_text()), starterProject="another")))
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(1, host.starter(["compare"]))
        self.assertEqual(2, output.getvalue().count("INVALID"))
        self.assertIn("NOT RUN", output.getvalue())
        self.assertIn("NO REPORT", output.getvalue())
        with self.assertRaisesRegex(ValueError, "deployment"):
            host.starter(["resume", "alex"])
        self.docker.assert_not_called()

    def test_damaged_compressed_data_or_malformed_goals_invalidates_only_one_row(self):
        import zlib
        review = runpy.run_path(str(SOURCE / "review.py"))
        roster, _ = profiles["load_customers"](self.roster)
        quinn = self.saved("quinn")
        self.archive(quinn)
        self.archive(self.saved("alex"))
        original = review["read_export"]

        def damaged(folder):
            if folder == quinn:
                raise zlib.error("invalid compressed data")
            return original(folder)

        with patch.dict(review["assess"].__globals__, {"read_export": damaged}), redirect_stdout(StringIO()) as out:
            self.assertFalse(review["compare"](self.runs, roster, "demo"))
        self.assertIn("INVALID", out.getvalue())
        self.assertIn("PASS", out.getvalue())
        f = quinn / "session.json"
        data = json.loads(f.read_text())
        for bad in ([], {}, [roster["quinn"]["goal"]], "not a goal list"):
            data["scenario"]["catalogDraftRequest"]["draft"]["goals"] = bad
            f.write_text(json.dumps(data))
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(1, host.starter(["compare"]))
            self.assertIn("INVALID", out.getvalue())
            self.assertIn("PASS", out.getvalue())

    def test_non_bmp_letters_count_once_and_id_limit_is_inclusive(self):
        key = "x" * 115
        self.configure({key: {"name": "Q", "persona": "𠀀" * 212, "goal": "𠀀" * 1000}})
        sample = profiles["select"](self.scenario, key)
        self.assertEqual(key, sample["launchRequestTemplate"]["domain"]["personaConfiguration"]["personaName"])
        self.assertEqual(1000, len(sample["catalogDraftRequest"]["draft"]["goals"][-1]))
