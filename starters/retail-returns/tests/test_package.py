"""Exercise the standalone archive customers receive."""
import importlib.util
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]


SPEC = importlib.util.spec_from_file_location("retail_package", ROOT / "starters/retail-returns/package.py")
retail = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(retail)


class RetailPackagingTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.images = {"tools": "ghcr.io/astraform/samples-retail-returns-tools@sha256:" + "b" * 64}
        self.selection = {
            "name": "retail-returns", "packager": "starters/retail-returns/package.py",
            "packagingRevision": "c" * 40, "sourceRevision": "a" * 40,
            "scenario": "returns", "images": self.images, "archiveSha256": "d" * 64,
        }
        self.configuration = {"version": "v0.2.5", "platformRelease": "v0.5.2", "starters": [self.selection]}

    def test_missing_trusted_order_facts_stop_packaging_before_image_inspection(self):
        scenario = retail.FILES["scenario.json"]
        source = self.directory / scenario
        source.parent.mkdir(parents=True)
        selected = json.loads((ROOT / scenario).read_text())
        selected["launch"]["completionPolicy"]["requestFactBindings"].pop()
        retail.write_json(source, selected)
        with patch.object(retail, "ROOT", self.directory), patch.object(retail, "verify_images") as verify:
            with self.assertRaisesRegex(ValueError, "launch facts"):
                retail.package(self.configuration["version"], self.images, self.directory / "output",
                               source_revision=self.selection["sourceRevision"],
                               platform_release=self.configuration["platformRelease"])
            verify.assert_not_called()

    def test_no_hidden_order_or_extra_contact_fields_in_profile_runs(self):
        for name in ("scenario.json", "last-day.json"):
            path = self.directory / retail.FILES[name]
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / retail.FILES[name], path)
        for change in ("binding", "schema", "facts", "unverified", "wrong purchase", "wrong policy", "missing proof"):
            scenario = json.loads((ROOT / retail.FILES["last-day.json"]).read_text())
            if change == "binding":
                scenario["launch"]["completionPolicy"]["requestFactBindings"].append(
                    {"requestPointer": "/orderId", "factPointer": "/orderId"})
            elif change == "schema":
                scenario["contactSchema"]["properties"]["orderId"] = {"type": "string"}
            elif change == "unverified":
                scenario["launch"]["completionPolicy"]["partnerResponseConditions"][-1]["oneOf"] = [1]
            elif change in ("wrong purchase", "wrong policy", "missing proof"):
                goal, pointer, value = {
                    "wrong purchase": ("request-review", "/orderColour", "grey"),
                    "wrong policy": ("check-postage", "/policyTopic", "REFUND_METHOD"),
                    "missing proof": ("register-return", "/orderMatched", 1),
                }[change]
                rules = scenario["objectives"][goal]["partnerResponseConditions"]
                next(rule for rule in rules if rule["pointer"] == pointer)["oneOf"] = [value]
            else:
                scenario["launch"]["facts"]["orderId"] = "hidden"
            retail.write_json(path, scenario)
            with self.subTest(change=change), patch.object(retail, "ROOT", self.directory), \
                    patch.object(retail, "verify_images") as verify, self.assertRaisesRegex(ValueError, "last-day.json"):
                retail.package("v0.0.0-local", self.images, self.directory / "out", local_verification=True)
            verify.assert_not_called()

    def test_missing_or_mismatched_domain_stops_packaging_before_image_checks(self):
        for name in ("scenario.json", "last-day.json"):
            path = self.directory / retail.FILES[name]
            path.parent.mkdir(parents=True, exist_ok=True)
            original = json.loads((ROOT / retail.FILES[name]).read_text())
            for wrong in (None, "banking"):
                selected = json.loads(json.dumps(original))
                if wrong is None:
                    del selected["launch"]["domainId"]
                else:
                    selected["launch"]["domainId"] = wrong
                retail.write_json(path, selected)
                with self.subTest(name=name, wrong=wrong), patch.object(retail, "ROOT", self.directory), \
                        patch.object(retail, "verify_images") as verify, self.assertRaisesRegex(ValueError, "domainId"):
                    retail.package("v0.0.0-local", self.images, self.directory / "out", local_verification=True)
                verify.assert_not_called()
            retail.write_json(path, original)

    def test_rejects_early_completion_before_a_customer_can_follow_up(self):
        first = retail.FILES["scenario.json"]
        last = retail.FILES["last-day.json"]
        (self.directory / first).parent.mkdir(parents=True)
        shutil.copyfile(ROOT / first, self.directory / first)
        selected = json.loads((ROOT / last).read_text())
        selected["launch"]["completionPolicy"]["requireCustomerFinish"] = False
        retail.write_json(self.directory / last, selected)
        with patch.object(retail, "ROOT", self.directory), patch.object(retail, "verify_images") as verify:
            with self.assertRaisesRegex(ValueError, "last-day.json"):
                retail.package(self.configuration["version"], self.images, self.directory / "output",
                               source_revision=self.selection["sourceRevision"],
                               platform_release=self.configuration["platformRelease"])
            verify.assert_not_called()

    def test_unusable_customer_configuration_prevents_packaging_before_image_checks(self):
        for name in ("scenario.json", "last-day.json"):
            path = retail.FILES[name]
            (self.directory / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, self.directory / path)
        customers = self.directory / retail.FILES["customers.json"]
        with patch.object(retail, "ROOT", self.directory), patch.object(retail, "verify_images") as verify:
            for value in (None, {}, {"sam": {"persona": "Sam", "goal": "unknown"}}):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    if value is not None:
                        retail.write_json(customers, value)
                    retail.package("v0.0.0-local", self.images, self.directory / "out", local_verification=True)
            shutil.copyfile(ROOT / retail.FILES["customers.json"], customers)
            scenario = self.directory / retail.FILES["last-day.json"]
            shared = json.loads(scenario.read_text())
            del shared["objectives"]["request-review"]
            retail.write_json(scenario, shared)
            with self.assertRaisesRegex(ValueError, "request-review"):
                retail.package("v0.0.0-local", self.images, self.directory / "out", local_verification=True)
            verify.assert_not_called()
            self.assertFalse((self.directory / "out").exists())

    def test_reviewed_selector_builds_a_reproducible_standalone_archive(self):
        starter = self.selection
        arguments = ["--scenario", "returns", "--platform-release", self.configuration["platformRelease"]]
        filename = "astraform-retail-returns-starter-v0.2.5.tar.gz"
        source = self.directory / "source"
        for relative in retail.FILES.values():
            destination = source / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, destination)
        notes = source / f"docs/releases/{self.configuration['version']}.md"
        notes.parent.mkdir(parents=True)
        notes.write_text("Retail returns\n")
        (source / "starters/retail-returns/.env").write_text("LOCAL_ONLY=1\n")
        self.enterContext(patch.object(retail, "ROOT", source))
        platforms = [{"os": "linux", "architecture": arch} for arch in ("arm64", "amd64")]
        inspection = {"digest": self.images["tools"].split("@")[1], "platforms": platforms,
                      "configs": [{**p, "revision": starter["sourceRevision"]} for p in platforms]}
        inspect = self.enterContext(patch.object(retail, "inspect_public_image", return_value=inspection))
        lock = self.directory / "images.json"
        retail.write_json(lock, self.images)
        for target in ("first", "second"):
            output = self.directory / target
            with patch("sys.argv", [starter["packager"], "--version", self.configuration["version"],
                                     "--source-revision", starter["sourceRevision"], "--image-lock", str(lock),
                                     "--output", str(output), *arguments]):
                retail.main()
            self.assertEqual(inspect.call_args.args[0], self.images["tools"])
        archive = output / filename
        self.assertEqual(archive.read_bytes(), (self.directory / "first" / filename).read_bytes())
        self.assertEqual((output / (filename + ".sha256")).read_text().strip(),
                         f"{retail.file_hash(archive)}  {filename}")
        bundle = filename.removesuffix(".tar.gz")
        spec = importlib.util.spec_from_file_location("retail_init", output / bundle / "init.py")
        initializer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(initializer)
        shutil.rmtree(source)
        inputs = initializer.starter_inputs()
        customers, _ = initializer.load_customers(output / bundle / "customers.json")
        self.assertEqual(customers, json.loads((ROOT / retail.FILES["customers.json"]).read_text()))
        self.assertNotIn("profiles", json.loads((output / bundle / "last-day.json").read_text()))
        self.assertEqual(inputs["TOOLS_IMAGE"], self.images["tools"])
        self.assertEqual(Path(inputs["RETAIL_AGENT_DIR"]), output / bundle)
        self.assertEqual(Path(inputs["RETAIL_INTEGRATION_DIR"]), output / bundle)
        self.assertEqual(Path(inputs["EVIDENCE_HELPER"]), output / bundle / "customer-run-evidence.py")
        with tarfile.open(archive) as tar:
            def read(name):
                return tar.extractfile(f"{bundle}/{name}").read()

            manifest = json.loads(read("bundle-manifest.json"))
            self.assertEqual(manifest["sourceRevision"], starter["sourceRevision"])
            self.assertEqual(manifest["compatibility"]["platform"],
                             self.configuration["platformRelease"].removeprefix("v"))
            self.assertEqual(manifest["requiredPlatform"], {
                "release": self.configuration["platformRelease"],
                "domainId": "retail-returns",
                "completionPolicy.requestFactBindingMode": "RESOLVE_TRUSTED",
                "completionPolicy.requireCustomerFinish": True,
            })
            configuration = json.loads(read("starter-config.json"))
            for key in ("requiredCustomerSdkCapabilities", "requiredPlatformCapabilities"):
                self.assertIn("domainId", configuration[key])
            self.assertNotIn("localVerificationOnly", manifest)
            self.assertEqual(json.loads(read("image-lock.json")), self.images)
            self.assertEqual(read("release.env").decode().strip(), "TOOLS_IMAGE=" + self.images["tools"])
            self.assertTrue(tar.getmember(f"{bundle}/starter.sh").mode & 0o111)
            self.assertEqual({member.name for member in tar if member.isfile()},
                             {f"{bundle}/{name}" for name in (
                                 "LICENSE", "NOTICE", "README.md", "RELEASE-NOTES.md", "bundle-manifest.json",
                                 "starter-config.json", "image-lock.json", "release.env", "compose.yaml",
                                 "init.py", "starter.sh", "scenario.json", "order.json", "lookup.py", "retailer.py",
                                 "run-customer.py", "customer-run-evidence.py", "last-day.json", "customers.json",
                                 "outcomes.py", "shop-records.py", "evaluation/evaluation.json",
                                 "evaluation/previews.json", "evaluation/mappings.json")})
            for name, relative in retail.FILES.items():
                self.assertEqual(read(name), (ROOT / relative).read_bytes(), name)

    def test_tools_image_must_match_its_own_source_revision_on_both_architectures(self):
        platforms = [{"os": "linux", "architecture": arch} for arch in ("arm64", "amd64")]
        inspection = {"digest": self.images["tools"].split("@")[1], "platforms": platforms,
                      "configs": [{**platforms[0], "revision": self.selection["sourceRevision"]},
                                  {**platforms[1], "revision": self.selection["packagingRevision"]}]}
        with patch.object(retail, "inspect_public_image", return_value=inspection), \
                self.assertRaisesRegex(ValueError, "source revision"):
            retail.package(self.configuration["version"], self.images, self.directory / "output",
                           source_revision=self.selection["sourceRevision"],
                           platform_release=self.configuration["platformRelease"])
        self.assertFalse((self.directory / "output").exists())
