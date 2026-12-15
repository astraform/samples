import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "ci.yml"
PROMOTION_SCRIPT = ROOT / "scripts" / "promote-immutable-image.sh"


IMAGES = {
    "publish_java_image": "samples-java-spring-banking",
    "publish_python_image": "samples-banking-starter-bank",
    "publish_banking_advice_image": "samples-banking-starter-advice",
    "publish_marketing_image": "samples-marketing-ops-remote",
    "publish_creative_agency_image": "samples-marketing-ops-creative-agency",
    "publish_monthly_bank_image": "samples-monthly-statement-review-bank",
    "publish_monthly_advice_image": "samples-monthly-statement-review-advice",
    "publish_retail_tools_image": "samples-retail-returns-tools",
    "publish_campaign_tools_image": "samples-campaign-launch-readiness-tools",
}


class SamplesCiWorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
        cls.steps = workflow["jobs"]["docker"]["steps"] + workflow["jobs"]["publish-images"]["steps"]
        # PyYAML can parse an unquoted "on" key as True.
        cls.inputs = workflow.get("on", workflow.get(True))["workflow_dispatch"]["inputs"]

    def step(self, name):
        return next(step for step in self.steps if step.get("name") == name)

    def run_step(self, name, environment):
        with tempfile.NamedTemporaryFile() as output:
            process_environment = os.environ.copy()
            process_environment.update(environment)
            process_environment["GITHUB_OUTPUT"] = output.name
            result = subprocess.run(
                ["bash", "-c", self.step(name)["run"]],
                check=False,
                capture_output=True,
                text=True,
                env=process_environment,
            )
            output.seek(0)
            return result, output.read().decode("utf-8")

    def test_manual_publication_uses_an_exact_source_identity(self):
        tag_result, tag_output = self.run_step(
            "Resolve image tag",
            {
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_REF": "refs/tags/v0.2.0",
                "GITHUB_REF_NAME": "v0.2.0",
            },
        )
        self.assertEqual(tag_result.returncode, 0, tag_result.stderr)
        self.assertEqual(tag_output, "tag=v0.2.0\n")
        branch_result, branch_output = self.run_step(
            "Resolve image tag",
            {
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_REF": "refs/heads/main",
                "GITHUB_REF_NAME": "main",
                "GITHUB_SHA": "a" * 40,
            },
        )
        self.assertEqual(branch_result.returncode, 0, branch_result.stderr)
        self.assertEqual(branch_output, "tag=sha-" + "a" * 40 + "\n")
        other_branch, _ = self.run_step("Resolve image tag", {
            "GITHUB_REF": "refs/heads/feature/example", "GITHUB_REF_NAME": "feature/example",
            "GITHUB_SHA": "a" * 40,
        })
        self.assertNotEqual(other_branch.returncode, 0)

    def selection(self, inputs, event="workflow_dispatch"):
        result, output = self.run_step("Resolve image selection", {
            "GITHUB_EVENT_NAME": event, "SELECTION": json.dumps(inputs),
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        values = {key: json.loads(value) for key, value in
                  (line.split("=", 1) for line in output.splitlines())}
        return values["builds"], values["publish"]["include"]

    def test_each_input_selects_one_distinct_build(self):
        self.assertEqual(set(self.inputs), {*IMAGES, "publish_images"})
        self.assertTrue(all(field["default"] is False for field in self.inputs.values()))
        for key, image in IMAGES.items():
            with self.subTest(key=key):
                builds, selected = self.selection({"publish_images": True, key: True})
                self.assertEqual([entry["image"] for entry in selected], [image])
                self.assertIn(selected[0], builds)
                self.assertTrue((ROOT / selected[0]["file"]).is_file())
        self.assertEqual(len({entry["file"] for entry in builds}), len(IMAGES))
        _, selected = self.selection({"publish_images": True, "publish_banking_advice_image": True,
                                      "publish_python_image": True})
        self.assertEqual({entry["image"] for entry in selected},
                         {"samples-banking-starter-advice", "samples-banking-starter-bank"})

    def test_empty_publish_is_rejected_and_dry_runs_never_select_images(self):
        empty, _ = self.run_step("Resolve image selection", {
            "GITHUB_EVENT_NAME": "workflow_dispatch", "SELECTION": '{"publish_images":true}',
        })
        self.assertNotEqual(empty.returncode, 0)
        for event, enabled in (("push", True), ("pull_request", True), ("workflow_dispatch", False)):
            with self.subTest(event=event):
                builds, selected = self.selection({"publish_images": enabled, "publish_java_image": True}, event)
                self.assertEqual({entry["image"] for entry in builds}, set(IMAGES.values()))
                self.assertEqual(selected, [])

    def test_promotion_never_moves_latest_and_rejects_non_release_tags(self):
        syntax = subprocess.run(
            ["bash", "-n", str(PROMOTION_SCRIPT)],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        rejected = subprocess.run(
            [
                "bash",
                str(PROMOTION_SCRIPT),
                "samples-marketing-ops-creative-agency",
                "latest",
                "ghcr.io/astraform/samples-marketing-ops-creative-agency@sha256:"
                + ("0" * 64),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("vMAJOR.MINOR.PATCH", rejected.stderr)

        wrong_repository = subprocess.run(
            [
                "bash",
                str(PROMOTION_SCRIPT),
                "samples-marketing-ops-creative-agency",
                "v0.2.0",
                "ghcr.io/astraform/samples-marketing-ops-remote@sha256:" + ("0" * 64),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(wrong_repository.returncode, 0)
        self.assertIn("digest for samples-marketing-ops-creative-agency", wrong_repository.stderr)

    def test_promotion_is_idempotent_and_fails_closed(self):
        source_digest = "c" * 64
        source_reference = (
            "ghcr.io/astraform/samples-marketing-ops-creative-agency@sha256:"
            + source_digest
        )
        scenarios = {
            "absent": 0,
            "existing-same": 0,
            "existing-different": 1,
            "registry-error": 1,
            "final-mismatch": 1,
        }
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            fake_docker = directory_path / "docker"
            fake_docker.write_text(
                """#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
log_path = os.environ["FAKE_DOCKER_LOG"]
with open(log_path, "a", encoding="utf-8") as log:
    log.write(" ".join(args) + "\\n")
scenario = os.environ["FAKE_DOCKER_SCENARIO"]
reference = args[-1]
same = {"manifests": [{"digest": "sha256:" + ("a" * 64)}, {"digest": "sha256:" + ("b" * 64)}]}
different = {"manifests": [{"digest": "sha256:" + ("d" * 64)}]}
if args[:3] == ["buildx", "imagetools", "create"]:
    raise SystemExit(0)
if "@sha256:" in reference:
    print(json.dumps(same))
    raise SystemExit(0)
created = "imagetools create" in open(log_path, encoding="utf-8").read()
if scenario == "registry-error":
    print("registry unavailable", file=sys.stderr)
    raise SystemExit(1)
if scenario in {"absent", "final-mismatch"} and not created:
    print("manifest unknown", file=sys.stderr)
    raise SystemExit(1)
if scenario in {"existing-different", "final-mismatch"}:
    print(json.dumps(different))
else:
    print(json.dumps(same))
""",
                encoding="utf-8",
            )
            fake_docker.chmod(0o755)

            for scenario, expected_success in scenarios.items():
                with self.subTest(scenario=scenario):
                    log_path = directory_path / f"{scenario}.log"
                    environment = os.environ.copy()
                    environment["PATH"] = f"{directory}:{environment['PATH']}"
                    environment["FAKE_DOCKER_LOG"] = str(log_path)
                    environment["FAKE_DOCKER_SCENARIO"] = scenario
                    result = subprocess.run(
                        [
                            "bash",
                            str(PROMOTION_SCRIPT),
                            "samples-marketing-ops-creative-agency",
                            "v0.2.0",
                            source_reference,
                        ],
                        check=False,
                        capture_output=True,
                        text=True,
                        env=environment,
                    )
                    self.assertEqual(result.returncode == 0, expected_success == 0)
                    log = log_path.read_text(encoding="utf-8")
                    self.assertNotIn(":latest", log)
                    create_count = log.count("buildx imagetools create")
                    if scenario in {"absent", "final-mismatch"}:
                        self.assertEqual(create_count, 1)
                    else:
                        self.assertEqual(create_count, 0)

            scripts = directory_path / "scripts"
            scripts.mkdir()
            shutil.copyfile(PROMOTION_SCRIPT, scripts / PROMOTION_SCRIPT.name)
            (scripts / "smoke-candidate-image.sh").write_text(
                'echo "smoke $1 $2" >> "$FAKE_DOCKER_LOG"\nexit "$SMOKE_STATUS"\n'
            )
            for image in IMAGES.values():
                with self.subTest(image=image):
                    coordinates, output = self.run_step(
                        "Resolve candidate coordinates",
                        {"IMAGE": image, "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1"},
                    )
                    self.assertEqual(coordinates.returncode, 0, coordinates.stderr)
                    values = dict(line.split("=", 1) for line in output.splitlines())
                    self.assertEqual(values["tag"], f"ghcr.io/astraform/{image}:candidate-123-1")
                    log_path = directory_path / f"{image}.log"
                    environment = os.environ.copy()
                    environment.update(
                        PATH=f"{directory}:{environment['PATH']}",
                        FAKE_DOCKER_LOG=str(log_path),
                        FAKE_DOCKER_SCENARIO="absent",
                        DIGEST=f"sha256:{source_digest}",
                        IMAGE=image,
                        REPOSITORY=values["repository"],
                        TAG="sha-" + "a" * 40,
                        GITHUB_STEP_SUMMARY=str(directory_path / "summary"),
                    )
                    command = ["bash", "-c", self.step("Smoke and promote immutable manifest")["run"]]
                    expected_smoke = f"smoke {image} ghcr.io/astraform/{image}@sha256:{source_digest}"
                    failed = subprocess.run(command, cwd=directory_path, capture_output=True,
                                            env={**environment, "SMOKE_STATUS": "1"})
                    self.assertNotEqual(failed.returncode, 0)
                    self.assertEqual(log_path.read_text().splitlines(), [expected_smoke])
                    result = subprocess.run(command, cwd=directory_path, capture_output=True, text=True,
                                            env={**environment, "SMOKE_STATUS": "0"})
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(
                        f"imagetools create --tag ghcr.io/astraform/{image}:sha-{'a' * 40} "
                        f"ghcr.io/astraform/{image}@sha256:{source_digest}",
                        log_path.read_text(encoding="utf-8"),
                    )


if __name__ == "__main__":
    unittest.main()
