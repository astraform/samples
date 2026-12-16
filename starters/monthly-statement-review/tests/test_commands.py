"""Exercise the monthly host command boundary without starting services."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import importlib.util
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("monthly_host", SOURCE / "init.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


class MonthlyCommandTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(host, "ROOT", self.root))
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))
        self.runs = self.root / "runs"
        self.runs.mkdir()
        (self.root / "private").mkdir()
        for name in ("customers.py", "customers.json", "scenario.json", "review.py"):
            shutil.copy(SOURCE / name, self.root / name)
        self.roster = self.root / "customers.json"
        self.scenario = self.root / "scenario.json"
        self.connection = self.root / "private/connection.json"
        self.configure(json.loads(self.roster.read_text()))
        self.enterContext(patch.object(host, "compose_settings", return_value=(
            ["docker", "compose"], {"COMPOSE_PROJECT_NAME": "demo", "ASTRAFORM_NETWORK": "platform_default",
                                    "BANKING_SERVICE_PORT": "8094"})))
        self.docker = self.enterContext(patch.object(host.subprocess, "run"))
        self.docker.return_value.returncode = 0

    def configure(self, customers):
        self.roster.write_text(json.dumps(customers))
        self.connection.write_text(json.dumps({
            "starterProject": "demo", "project": "platform", "starterConfiguration": {"bankPort": 8094},
            "customersSha256": sha256(self.roster.read_bytes()).hexdigest(),
            "scenarioSha256": sha256(self.scenario.read_bytes()).hexdigest()}))

    def saved(self, name, confirmed=True, status="COMPLETED"):
        folder = self.runs / name
        folder.mkdir(exist_ok=True)
        request = dict(requestId=name + "-request", catalogAgentId=name + "-agent",
                       catalogRevisionId="revision", catalogDefinitionDigest="digest")
        template = dict(requestId=request["requestId"], facts={"customerName": name.title()})
        scenario = dict(profile=name, launchRequestTemplate=template)
        (folder / "session.json").write_text(json.dumps(dict(bankBase="http://demo-bank:8094", scenario=scenario)))
        (folder / "launch-request.json").write_text(json.dumps(request))
        if confirmed:
            (folder / "launch.json").write_text(json.dumps(dict(request, runId=name + "-run")))
            if status:
                (folder / "run.json").write_text(json.dumps(dict(runId=name + "-run", status=status)))
        return folder

    def test_single_customer_keeps_advanced_compose_options_separate(self):
        with patch.object(host, "compare", return_value=True) as compare:
            self.assertEqual(0, host.starter(["run", "avery", "--check-ins", "off", "--timeout", "50"]))
            self.assertEqual(["avery"], list(compare.call_args.args[0]))
        args = self.docker.call_args.args[0]
        self.assertEqual("avery", args[args.index("--profile") + 1])
        self.assertEqual("off", args[args.index("--check-ins") + 1])
        self.assertEqual(50, float(args[args.index("--timeout") + 1]))
        for command in ("run --rm customer --prepare-only --output /runs/java", "config --quiet", "down"):
            with self.subTest(command=command):
                host.starter(command.split())
                self.assertEqual(["docker", "compose", *command.split()], self.docker.call_args.args[0])

    def test_one_bank_and_bounded_isolated_launches_using_the_initial_roster(self):
        customers = {f"buyer-{n}": {"persona": f"Customer ${n}", "goal": f"Review {n}"} for n in range(100)}
        self.configure(customers)
        barrier = threading.Barrier(5, timeout=10)
        lock = threading.Lock()
        seen = {}
        active = peak = 0

        def execute(command, *, env, **kwargs):
            nonlocal active, peak
            if "run" in command:
                name = command[command.index("--profile") + 1]
                with lock:
                    self.assertNotIn(name, seen)
                    active += 1
                    peak = max(peak, active)
                    seen[name] = json.loads(env["BANKING_CUSTOMER_JSON"])
                    if len(seen) == 1:
                        self.roster.write_text("{}")
                    first_group = len(seen) <= 5
                if first_group:
                    barrier.wait()
                self.assertEqual(name, seen[name]["id"])
                self.assertEqual(customers[name]["persona"], seen[name]["persona"])
                self.assertEqual(customers[name]["goal"], seen[name]["goal"])
                self.assertEqual("/" + name, env["MONTHLY_RUN_SUFFIX"])
                self.assertEqual("/runs/" + name, command[command.index("--output") + 1])
                self.assertEqual(sha256(self.scenario.read_bytes()).hexdigest(), env["BANKING_SCENARIO_SHA256"])
                self.saved(name)
                with lock:
                    active -= 1
            return subprocess.CompletedProcess(command, 0)

        self.docker.side_effect = execute
        with patch.object(host, "compare", return_value=True):
            self.assertEqual(0, host.starter(["run", "all", "--concurrency", "5"]))
            self.assertEqual((set(customers), 5), (set(seen), peak))
            self.assertEqual(101, self.docker.call_count)
            self.assertIn("up", self.docker.call_args_list[0].args[0])
            self.roster.write_text(json.dumps(customers))
            self.docker.reset_mock()
            self.assertEqual(0, host.starter(["run", "all"]))
            self.docker.assert_not_called()

    def test_batch_skips_saved_sessions_and_continues_after_a_partial_failure(self):
        self.saved("avery")
        self.docker.side_effect = [subprocess.CompletedProcess([], code) for code in (0, 1, 0, 0, 0)]
        with patch.object(host, "compare", return_value=True) as compare:
            self.assertEqual(1, host.starter(["run", "all"]))
            started = [call.kwargs["env"]["MONTHLY_RUN_SUFFIX"] for call in self.docker.call_args_list[1:]]
            self.assertEqual(["/casey", "/sam", "/morgan", "/riley"], started)
            self.assertEqual(5, len(compare.call_args.args[0]))
        with self.assertRaisesRegex(ValueError, "resume avery"):
            host.starter(["run", "avery"])

    def test_timeout_and_uncertain_launch_keep_both_slots_until_resumed(self):
        def execute(command, **kwargs):
            code = 0
            if "run" in command:
                name = command[command.index("--profile") + 1]
                self.saved(name, confirmed=name == "avery", status="RUNNING")
                code = 3 if name == "avery" else 1
            return subprocess.CompletedProcess(command, code)

        self.docker.side_effect = execute
        with patch.object(host, "compare", return_value=True):
            for attempt in range(2):
                with redirect_stderr(StringIO()) as hints:
                    self.assertEqual(1, host.starter(["run", "all", "--concurrency", "2"]))
                self.assertEqual(3 if attempt == 0 else 0, self.docker.call_count)
                self.assertEqual({"avery", "casey"}, {f.name for f in self.runs.iterdir()})
                for name in ("avery", "casey"):
                    self.assertIn(f"./starter.sh resume {name}", hints.getvalue())
                self.docker.reset_mock()

    def test_only_matching_terminal_observations_release_capacity(self):
        avery = self.saved("avery", status=None)
        self.saved("casey", status="FAILED")
        sam = self.saved("sam", status="CANCELLED")
        (avery / "run.json").write_bytes((sam / "run.json").read_bytes())
        with patch.object(host, "compare", return_value=True):
            self.assertEqual(1, host.starter(["run", "all"]))
            self.docker.assert_not_called()
            # One free slot can still be used, even while Avery's run is uncertain.
            self.assertEqual(1, host.starter(["run", "all", "--concurrency", "2"]))
            started = [call.kwargs["env"]["MONTHLY_RUN_SUFFIX"] for call in self.docker.call_args_list[1:]]
            self.assertEqual(["/morgan", "/riley"], started)

    def test_export_timeout_after_terminal_observation_allows_next_customer(self):
        def execute(command, **kwargs):
            if "run" in command:
                self.saved(command[command.index("--profile") + 1])
                return subprocess.CompletedProcess(command, 3)
            return subprocess.CompletedProcess(command, 0)

        self.docker.side_effect = execute
        self.assertEqual(1, host.starter(["run", "all"]))
        self.assertEqual(6, self.docker.call_count)

    def test_resume_inspects_accepted_run_and_replays_only_unconfirmed_launch(self):
        for name, confirmed in (("avery", True), ("casey", False)):
            self.saved(name, confirmed)
            with self.subTest(name=name), patch.object(host, "compare", return_value=True):
                self.assertEqual(0, host.starter(["resume", name]))
                command = self.docker.call_args.args[0]
                self.assertEqual(["--inspect", "avery-run"] if confirmed else ["--resume-launch"],
                                 command[command.index("--wait") + 1:])
                self.assertNotIn("--profile", command)
                self.assertNotIn("BANKING_CUSTOMER_JSON", self.docker.call_args.kwargs["env"])

    def test_resume_refuses_mixed_and_prelaunch_sessions_before_starting_services(self):
        avery = self.saved("avery")
        casey = self.saved("casey")
        shutil.copy(casey / "launch.json", avery / "launch.json")
        (casey / "launch-request.json").unlink()
        for name in ("avery", "casey", "sam"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                host.starter(["resume", name])
        with self.assertRaisesRegex(ValueError, "without a saved launch request"):
            host.starter(["run", "casey"])
        self.docker.assert_not_called()

    def test_invalid_commands_and_stale_configuration_stop_before_any_launch(self):
        for command in ("run ../unsafe", "run missing", "run all --concurrency 0", "run all --concurrency 6",
                        "run avery --concurrency 2", "run sam --check-ins 13", "resume all", "resume avery --check-ins 2",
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
        other = self.runs / "sam"
        other.mkdir()
        (other / "notes").touch()
        with self.assertRaisesRegex(ValueError, "without a session"):
            host.starter(["run", "all"])
        self.docker.assert_not_called()

    def test_two_invocations_cannot_race_or_replay_each_other(self):
        import fcntl
        with self.connection.open() as connection:
            fcntl.flock(connection, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, "Another"):
                host.starter(["run", "all"])
        self.docker.assert_not_called()

    def test_compare_without_docker_reports_incomplete_results_and_fails(self):
        self.saved("sam")
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(1, host.starter(["compare"]))
        self.assertIn("NO REPORT", output.getvalue())
        self.assertIn("NOT RUN", output.getvalue())
        self.docker.assert_not_called()
