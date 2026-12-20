import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

STARTER = Path(__file__).resolve().parents[1]
SCENARIO = "monthly"

SPEC = importlib.util.spec_from_file_location(
    "banking_starter_package", STARTER / "package.py")
packager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packager)


class BankingStarterPackageTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "source"
        self.files = {**packager.FILES, "RELEASE-NOTES.md": "docs/releases/v0.1.0.md"}
        for destination, relative in self.files.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(destination + "\n")
        shutil.copyfile(STARTER / "customers.json", self.root / packager.FILES["customers.json"])
        self.scenario = {"launchRequestTemplate": {"completionPolicy": {"mode": "GOAL"}}}
        (self.root / packager.FILES["scenario.json"]).write_text(json.dumps(self.scenario))
        (self.root / packager.FILES["scenario.json"]).with_name("private.env").write_text("DO_NOT_DISTRIBUTE=secret\n")
        self.root_patch = patch.object(packager, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.source_revision = "1" * 40
        self.docker_configuration = Path(self.temporary.name) / "docker"
        self.docker_configuration.mkdir()
        self.enterContext(patch.dict(os.environ, {"DOCKER_CONFIG": str(self.docker_configuration)}))
        self.output = Path(self.temporary.name) / "output"
        self.images = {key: f"registry.example/{key}@sha256:" + "a" * 64
                       for key in ("banking", "advice", "postgres")}

    def registry(self, command, **kwargs):
        configuration = Path(kwargs["env"]["DOCKER_CONFIG"])
        self.assertTrue(configuration.is_dir())
        self.assertEqual({"config.json"}, {path.name for path in configuration.iterdir()})
        self.assertEqual({"cliPluginsExtraDirs"}, set(json.loads((configuration / "config.json").read_text())))
        return json.dumps({
            "manifest": {"digest": "sha256:" + "a" * 64, "manifests": [
                {"platform": {"os": "linux", "architecture": arch}} for arch in ("amd64", "arm64")]},
            "configs": {f"linux/{arch}": {"os": "linux", "architecture": arch,
                        "config": {"Labels": {"org.opencontainers.image.revision": self.source_revision}}}
                        for arch in ("amd64", "arm64")},
        })

    def test_public_archive_contains_only_starter_files_and_verifiable_metadata(self):
        with patch.object(packager.subprocess, "check_output", side_effect=self.registry):
            bundle = packager.package("v0.1.0", self.images, self.output, source_revision=self.source_revision, platform_release="v0.3.0")
        manifest = json.loads((bundle / "bundle-manifest.json").read_text())
        self.assertNotIn("localVerificationOnly", manifest)
        self.assertEqual(self.source_revision, manifest["sourceRevision"])
        self.assertEqual(self.images, json.loads((bundle / "image-lock.json").read_text()))
        self.assertEqual(self.scenario, json.loads((bundle / "scenario.json").read_text()))
        self.assertEqual(set(self.files) | {"image-lock.json", "release.env", "starter-config.json"}, set(manifest["files"]))
        for name, metadata in manifest["files"].items():
            self.assertEqual(hashlib.sha256((bundle / name).read_bytes()).hexdigest(), metadata["sha256"])
        self.assertIn("BANKING_IMAGE=" + self.images["banking"], (bundle / "release.env").read_text())
        archive = self.output / (bundle.name + ".tar.gz")
        self.assertEqual(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n",
                         archive.with_name(archive.name + ".sha256").read_text())
        with tarfile.open(archive) as tar:
            files = {member.name.removeprefix(bundle.name + "/") for member in tar if member.isfile()}
            self.assertEqual(set(manifest["files"]) | {"bundle-manifest.json"}, files)
            self.assertEqual(0o755, tar.getmember(bundle.name + "/starter.sh").mode)
            self.assertEqual(0o644, tar.getmember(bundle.name + "/scenario.json").mode)

    def test_local_rehearsal_records_installed_image_ids_without_registry_calls(self):
        tags = {key: "astraform-test/" + key + ":review" for key in self.images}
        def inspect(command, **kwargs):
            self.assertEqual(["docker", "image", "inspect"], command[:3])
            return "sha256:" + "b" * 64 + "\n"
        with patch.object(packager.subprocess, "check_output", side_effect=inspect):
            bundle = packager.package("v0.1.0-local.1", tags, self.output, local_verification=True,
                                      source_revision=None)
        manifest = json.loads((bundle / "bundle-manifest.json").read_text())
        self.assertTrue(manifest["localVerificationOnly"])
        self.assertEqual({key: "sha256:" + "b" * 64 for key in tags}, manifest["localImageIds"])
        self.assertEqual(tags, manifest["images"])

        self.assertIsNone(manifest["sourceRevision"])
        self.assertNotIn("RELEASE-NOTES.md", manifest["files"])

    def test_local_archive_needs_only_the_scenario_sources(self):
        # Exercise the actual sources without a Git checkout, release notes or any other starter.
        root = Path(self.temporary.name) / "isolated"
        repository = STARTER.parents[1]
        for relative in packager.FILES.values():
            self.assertEqual(STARTER.name, Path(relative).parts[1])
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repository / relative, destination)
        with patch.object(packager, "ROOT", root), \
                patch.object(packager.subprocess, "check_output", return_value="sha256:" + "a" * 64):
            bundle = packager.package("v0.0.0-local", self.images, self.output, True, bank="java")
        self.assertEqual(json.loads((STARTER / "scenario.json").read_text()),
                         json.loads((bundle / "scenario.json").read_text()))
        self.assertFalse((bundle / "RELEASE-NOTES.md").exists())
        for name in ("review.py", "customers.py", "customers.json"):
            self.assertEqual((STARTER / name).read_bytes(), (bundle / name).read_bytes())
        self.assertNotIn("customerProfiles", json.loads((bundle / "scenario.json").read_text()))
        config = json.loads((bundle / "starter-config.json").read_text())
        self.assertIn("decisionSchedule", config["requiredCustomerSdkCapabilities"])
        self.assertIn("decisionSchedule", config["requiredPlatformCapabilities"])
        self.assertIn('BANKING_SIMULATED_REPAYMENTS: "true"', (bundle / "compose.yaml").read_text())
        result = subprocess.run([sys.executable, "-I", "review.py", "--help"],
                                cwd=bundle, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("--check-answers", result.stdout)

    def test_no_archive_or_image_checks_without_usable_customers(self):
        roster = self.root / packager.FILES["customers.json"]
        roster.unlink()
        with patch.object(packager.subprocess, "check_output") as docker:
            for value in (None, "{}", '{"sam":{"persona":"Curious"}}'):
                if value is not None:
                    roster.write_text(value)
                with self.subTest(value=value), self.assertRaises(ValueError):
                    packager.package("v0.0.0-local", self.images, self.output, True, bank="java")
            docker.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_other_scenarios_or_providers_are_refused_before_image_checks(self):
        with patch.object(packager.subprocess, "check_output") as docker:
            for bank, scenario in (("java", "issued"), ("python", "monthly")):
                with self.subTest(bank=bank, scenario=scenario), self.assertRaises(ValueError):
                    packager.package("v0.0.0-local", self.images, self.output, True, bank=bank, scenario=scenario)
            docker.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_archive_is_reproducible_across_source_mtime_and_permission_changes(self):
        with patch.object(packager.subprocess, "check_output", side_effect=self.registry):
            bundle = packager.package("v0.1.0", self.images, self.output, source_revision=self.source_revision, platform_release="v0.3.0")
            for relative in self.files.values():
                path = self.root / relative
                os.utime(path, (1800000000, 1800000000))
                path.chmod(0o600)
            other = self.output / "another"
            packager.package("v0.1.0", self.images, other, source_revision=self.source_revision, platform_release="v0.3.0")
        name = bundle.name + ".tar.gz"
        self.assertEqual((self.output / name).read_bytes(), (other / name).read_bytes())

    def test_invalid_lock_or_missing_source_fails_before_docker_and_output(self):
        cases = [
            {**self.images, "banking": "sample/bank:latest"},
            {**self.images, "unexpected": self.images["banking"]},
            {key: value for key, value in self.images.items() if key != "postgres"},
        ]
        with patch.object(packager.subprocess, "check_output") as docker:
            for revision in (None, "main", "123abc"):
                with self.subTest(revision=revision), self.assertRaisesRegex(ValueError, "full Git commit"):
                    packager.package("v0.1.0", self.images, self.output, source_revision=revision,
                                     platform_release="v0.3.0")
            for images in cases:
                with self.subTest(images=images), self.assertRaises(ValueError):
                    packager.package("v0.1.0", images, self.output, source_revision=self.source_revision, platform_release="v0.3.0")
            (self.root / packager.FILES["scenario.json"]).unlink()
            with self.assertRaisesRegex(ValueError, "Missing or unsafe"):
                packager.package("v0.1.0", self.images, self.output, source_revision=self.source_revision, platform_release="v0.3.0")
            docker.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_inaccessible_or_wrong_registry_images_do_not_create_an_archive(self):
        for fault in ("private", "wrong-digest", "missing-architecture", "missing-config", "wrong-source"):
            def inspect(command, **kwargs):
                if fault == "private":
                    raise subprocess.CalledProcessError(1, command, stderr="unauthorized")
                data = json.loads(self.registry(command, **kwargs))
                if fault == "wrong-digest":
                    data["manifest"]["digest"] = "sha256:" + "c" * 64
                elif fault == "missing-architecture":
                    data["manifest"]["manifests"].pop()
                elif fault == "missing-config":
                    data["configs"].pop("linux/arm64")
                elif fault == "wrong-source":
                    data["configs"]["linux/arm64"]["config"]["Labels"]["org.opencontainers.image.revision"] = "2" * 40
                return json.dumps(data)
            with self.subTest(fault=fault), patch.object(packager.subprocess, "check_output", side_effect=inspect):
                with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                    packager.package("v0.1.0", self.images, self.output, source_revision=self.source_revision, platform_release="v0.3.0")
                self.assertFalse(self.output.exists())

    def test_reuse_rechecks_application_source_even_for_a_previously_verified_database(self):
        staging = Path(self.temporary.name)
        image = self.images["postgres"]
        with patch.dict(os.environ, {"ASTRAFORM_RELEASE_STAGING": str(staging)}), \
                patch.object(packager.subprocess, "check_output", side_effect=self.registry) as docker:
            packager.verify_images({"postgres": image}, False, "2" * 40, staging)
            with self.assertRaisesRegex(ValueError, "source revision"):
                packager.verify_images({"tools": image}, False, "2" * 40, staging)
            docker.assert_called_once()

    def test_failed_inspections_and_unrelated_outputs_never_supply_cached_results(self):
        staging = Path(self.temporary.name)
        images = {"advice": self.images["advice"]}
        with patch.dict(os.environ, {"ASTRAFORM_RELEASE_STAGING": str(staging)}):
            with patch.object(packager.subprocess, "check_output", side_effect=subprocess.CalledProcessError(1, "docker")):
                with self.assertRaises(subprocess.CalledProcessError):
                    packager.verify_images(images, False, self.source_revision, staging)
            with patch.object(packager.subprocess, "check_output", side_effect=self.registry) as docker:
                packager.verify_images(images, False, self.source_revision, staging)
                packager.verify_images(images, False, self.source_revision, self.root)
                self.assertEqual(2, docker.call_count)

    def test_anonymous_registry_access_preserves_plugins_without_credentials(self):
        original = self.docker_configuration / "config.json"
        configured_plugin_directory = Path(self.temporary.name) / "extra-plugins"
        configured_plugin_directory.mkdir()
        original.write_text(json.dumps({
            "cliPluginsExtraDirs": [str(configured_plugin_directory)],
            "auths": {"registry.example": {"auth": "private-credential"}},
            "credsStore": "desktop", "credHelpers": {"ghcr.io": "private-helper"},
        }))
        before = original.read_bytes()
        def inspect(command, **kwargs):
            anonymous = Path(kwargs["env"]["DOCKER_CONFIG"])
            self.assertNotEqual(self.docker_configuration, anonymous)
            self.assertEqual({"cliPluginsExtraDirs": [str(configured_plugin_directory.resolve()),
                              str((self.docker_configuration / "cli-plugins").resolve())]},
                             json.loads((anonymous / "config.json").read_text()))
            return self.registry(command, **kwargs)
        with patch.object(packager.subprocess, "check_output", side_effect=inspect):
            packager.package("v0.1.0", self.images, self.output, source_revision=self.source_revision, platform_release="v0.3.0")
        self.assertEqual(before, original.read_bytes())

    def test_monthly_bundle_uses_native_java_bank(self):
        tags = {key: "astraform-test/" + key + ":review" for key in self.images}
        with patch.object(packager.subprocess, "check_output", return_value="sha256:" + "b" * 64):
            bundle = packager.package("v0.1.0", tags, self.output / "java", True, self.source_revision, "java")
            manifest = json.loads((bundle / "bundle-manifest.json").read_text())
            configuration = json.loads((bundle / "starter-config.json").read_text())
            self.assertTrue(manifest["localVerificationOnly"])
            self.assertEqual("java", configuration["bankImplementation"])
            self.assertEqual(SCENARIO, configuration["scenario"])
            self.assertEqual(8094, configuration["bankPort"])
            self.assertEqual("banking", configuration["domainId"])
            self.assertIs(configuration["nativeDomainEnabled"], True)

    def test_monthly_refuses_a_mismatched_provider_before_checking_images(self):
        self.scenario["launchRequestTemplate"]["domainId"] = "banking-python"
        (self.root / packager.FILES["scenario.json"]).write_text(json.dumps(self.scenario))
        with patch.object(packager.subprocess, "check_output") as docker:
            with self.assertRaisesRegex(ValueError, "domainId"):
                packager.package("v0.1.0", self.images, self.output, True)
            docker.assert_not_called()

    def test_monthly_archive_preserves_the_declared_banking_domain(self):
        self.scenario['launchRequestTemplate']['domainId'] = 'banking'
        (self.root / packager.FILES["scenario.json"]).write_text(json.dumps(self.scenario))
        with patch.object(packager.subprocess, 'check_output') as docker:
            with self.assertRaisesRegex(ValueError, 'domainId'):
                packager.package('v0.1.0', self.images, self.output / 'public',
                                  False, self.source_revision, platform_release='v0.3.0')
            docker.assert_not_called()
        self.assertFalse((self.output / 'public').exists())
        with patch.object(packager.subprocess, 'check_output', side_effect=self.registry):
            bundle = packager.package('v0.1.0', self.images, self.output / "java",
                                      False, self.source_revision, "java", SCENARIO, 'v0.4.0')
        configuration = json.loads((bundle / 'starter-config.json').read_text())
        scenario = json.loads((bundle / 'scenario.json').read_text())
        manifest = json.loads((bundle / 'bundle-manifest.json').read_text())
        self.assertEqual(configuration['domainId'], scenario['launchRequestTemplate']['domainId'])
        self.assertEqual(configuration['domainId'], manifest['requiredPlatform']['domainId'])
        self.assertFalse(configuration['requiresUnreleasedPlatform'])
        self.assertEqual('v0.4.0', manifest['requiredPlatform']['release'])
        self.assertFalse(configuration['requiresUnreleasedCustomerSdk'])
        self.assertIn('domainId', configuration['requiredPlatformCapabilities'])
        self.assertIn('domainId', configuration['requiredCustomerSdkCapabilities'])
        self.assertEqual(packager.file_hash(bundle / 'scenario.json'), manifest['files']['scenario.json']['sha256'])
        with tarfile.open(self.output / "java" / (bundle.name + '.tar.gz')) as archive:
            self.assertEqual(scenario, json.load(archive.extractfile(bundle.name + '/scenario.json')))
        # Variant selection must not rewrite the editable source scenario.
        self.assertEqual(self.scenario, json.loads((self.root / packager.FILES["scenario.json"]).read_text()))

    def test_public_variants_require_an_explicit_supporting_platform_release(self):
        with patch.object(packager.subprocess, "check_output") as docker:
            with self.assertRaisesRegex(ValueError, "platform-release"):
                packager.package("v0.1.0", self.images, self.output, False, self.source_revision, "java")
            self.scenario["launchRequestTemplate"]["completionPolicy"]["requireCustomerFinish"] = True
            (self.root / packager.FILES["scenario.json"]).write_text(json.dumps(self.scenario))
            with self.assertRaisesRegex(ValueError, "platform-release"):
                packager.package("v0.1.0", self.images, self.output, False, self.source_revision)
            docker.assert_not_called()
        self.assertFalse(self.output.exists())
        with patch.object(packager.subprocess, "check_output", return_value="sha256:" + "b" * 64 + "\n"):
            bundle = packager.package("v0.1.0", self.images, self.output, True, self.source_revision)
        manifest = json.loads((bundle / "bundle-manifest.json").read_text())
        self.assertTrue(manifest["requiredPlatform"]["completionPolicy.requireCustomerFinish"])
        self.assertTrue(json.loads((bundle / "starter-config.json").read_text())["requiresUnreleasedPlatform"])

    def test_any_explicit_finish_boolean_records_native_customer_sdk_requirement(self):
        for value in (False, True):
            with self.subTest(value=value):
                self.scenario["launchRequestTemplate"]["completionPolicy"]["requireCustomerFinish"] = value
                (self.root / packager.FILES["scenario.json"]).write_text(json.dumps(self.scenario))
                with patch.object(packager.subprocess, "check_output") as docker:
                    with self.assertRaisesRegex(ValueError, "platform-release"):
                        packager.package("v0.1.0", self.images, self.output / f"public-{value}", False, self.source_revision)
                    docker.assert_not_called()
                with patch.object(packager.subprocess, "check_output", return_value="sha256:" + "b" * 64 + "\n"):
                    bundle = packager.package("v0.1.0", self.images, self.output / str(value), True, self.source_revision)
                configuration = json.loads((bundle / "starter-config.json").read_text())
                manifest = json.loads((bundle / "bundle-manifest.json").read_text())
                self.assertFalse(configuration["requiresUnreleasedCustomerSdk"])
                self.assertEqual(["completionPolicy.requireCustomerFinish"], configuration["requiredCustomerSdkCapabilities"])
                self.assertTrue(configuration["requiresUnreleasedPlatform"])
                self.assertIs(value, manifest["requiredPlatform"]["completionPolicy.requireCustomerFinish"])
                self.assertEqual(self.scenario, json.loads((bundle / "scenario.json").read_text()))
                self.assertNotIn("customer-run-evidence.py", manifest["files"])

    def test_public_bank_variants_preserve_completion_and_native_scheduling_requirements(self):
        for finish in (False, True):
            selected = {"launchRequestTemplate": {"completionPolicy": {
                "mode": "GOAL", "requireCustomerFinish": finish}}}
            (self.root / packager.FILES["scenario.json"]).write_text(json.dumps(selected))
            with self.subTest(finish=finish), \
                 patch.object(packager.subprocess, "check_output", side_effect=self.registry):
                bundle = packager.package("v0.1.0", self.images,
                                          self.output / f"java-{finish}",
                                          False, self.source_revision, "java", SCENARIO, "v0.3.0")
            manifest = json.loads((bundle / "bundle-manifest.json").read_text())
            configuration = json.loads((bundle / "starter-config.json").read_text())
            self.assertNotIn("localVerificationOnly", manifest)
            self.assertNotIn("localImageIds", manifest)
            self.assertFalse(configuration["requiresUnreleasedPlatform"])
            self.assertFalse(configuration["requiresUnreleasedCustomerSdk"])
            self.assertEqual("v0.3.0", manifest["requiredPlatform"]["release"])
            self.assertIs(finish, manifest["requiredPlatform"]["completionPolicy.requireCustomerFinish"])
            self.assertEqual(["completionPolicy.requireCustomerFinish"], configuration["requiredCustomerSdkCapabilities"])
            capabilities = ["retainedParticipationSupported", "completionPolicy.requireCustomerFinish"]
            self.assertEqual(capabilities, configuration["requiredPlatformCapabilities"])
            self.assertIs(True, manifest["requiredPlatform"]["retainedParticipationSupported"])
            self.assertEqual(selected, json.loads((bundle / "scenario.json").read_text()))

    def test_public_platform_release_validation_and_local_mode_are_unambiguous(self):
        with patch.object(packager.subprocess, "check_output") as docker:
            for release in (None, "v0.2.0", "v0.2.99", "v1.0.0", "v0.3.0-SNAPSHOT", "0.3.0", "v00.3.0", "latest", True):
                with self.subTest(release=release), self.assertRaises(ValueError):
                    packager.package("v0.1.0", self.images, self.output,
                                     source_revision=self.source_revision, platform_release=release)
            with self.assertRaisesRegex(ValueError, "cannot be combined"):
                packager.package("v0.1.0", self.images, self.output, True, self.source_revision,
                                 platform_release="v0.3.0")
            docker.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_public_packaging_never_overwrites_a_prepared_archive(self):
        with patch.object(packager.subprocess, "check_output", side_effect=self.registry):
            bundle = packager.package("v0.1.0", self.images, self.output,
                                      source_revision=self.source_revision, platform_release="v0.3.0")
        archive = Path(str(bundle) + ".tar.gz")
        original = archive.read_bytes()
        with patch.object(packager.subprocess, "check_output") as docker:
            with self.assertRaisesRegex(ValueError, "already exists"):
                packager.package("v0.1.0", self.images, self.output,
                                 source_revision=self.source_revision, platform_release="v0.3.0")
            docker.assert_not_called()
        self.assertEqual(original, archive.read_bytes())

    def test_invalid_finish_value_fails_before_images_or_archive(self):
        for value in (None, "true", 0):
            with self.subTest(value=value):
                self.scenario["launchRequestTemplate"]["completionPolicy"]["requireCustomerFinish"] = value
                (self.root / packager.FILES["scenario.json"]).write_text(json.dumps(self.scenario))
                with patch.object(packager.subprocess, "check_output") as docker:
                    with self.assertRaisesRegex(ValueError, "must be a Boolean"):
                        packager.package("v0.1.0", self.images, self.output, True, self.source_revision)
                    docker.assert_not_called()
                self.assertFalse(self.output.exists())

    def test_image_customer_imports_with_only_its_local_evidence_reader(self):
        standalone = Path(self.temporary.name) / "standalone-image-files"
        standalone.mkdir()
        for name in ("run-customer.py", "customer-run-evidence.py", "customers.py", "review.py"):
            shutil.copyfile(STARTER / name, standalone / name)
        result = subprocess.run([sys.executable, "-B", "run-customer.py", "--help"],
                                cwd=standalone, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("--inspect", result.stdout)


class BankingStarterInitializationTest(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("banking_starter_init", STARTER / "init.py")
        self.initializer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.initializer)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "starter"
        (self.root / "models").mkdir(parents=True)
        for name in ("customers.py", "customers.json", "scenario.json"):
            shutil.copyfile(STARTER / name, self.root / name)
        self.platform = Path(temporary.name) / "platform"
        (self.platform / "private").mkdir(parents=True)
        (self.platform / ".env").write_text("COMPOSE_PROJECT_NAME=astraform-trial\n")
        self.runtime = self.platform / "private/runtime.properties"
        self.original = "# Existing connections\nexisting.setting=preserved\n"
        self.runtime.write_text(self.original)
        for name in ("release.env", "image-lock.json"):
            (self.root / name).write_text("{}\n")
        configuration = {
            "schemaVersion": "astraform.banking-starter.configuration.v1", "bankImplementation": "java",
            "scenario": SCENARIO, "bankPort": 8094, "domainId": "banking",
            "nativeDomainEnabled": True, "requiresUnreleasedPlatform": False,
        }
        (self.root / "starter-config.json").write_text(json.dumps(configuration))
        schema = packager.ROOT / packager.FILES["bank-backend.input.schema.json"]
        (self.root / schema.name).write_bytes(schema.read_bytes())
        for profile in ("gemini", "ollama"):
            template = STARTER / f"models/{profile}.env.example"
            (self.root / "models" / template.name).write_bytes(template.read_bytes())
        self.enterContext(patch.object(self.initializer, "ROOT", self.root))

    def test_single_statement_remains_available_through_advanced_compose(self):
        shutil.copyfile(STARTER / "sample-configuration.json", self.root / "scenario.json")
        self.initializer.initialize(self.platform, "ollama")
        with patch.object(self.initializer, "compose", return_value=0) as compose:
            with self.assertRaisesRegex(ValueError, "quarterly"):
                self.initializer.starter(["run", "all"])
            args = ["run", "--rm", "customer", "--output", "/runs/single", "--wait"]
            self.assertEqual(0, self.initializer.starter(args))
            compose.assert_called_once_with(args)

    def test_advanced_launch_passes_the_binding_and_only_the_name_of_the_token(self):
        pin = self.root / "binding.json"
        pin.write_text('{"bindingRef":"test-1"}')
        with patch.dict(os.environ, ASTRAFORM_EVALUATION_BINDING_FILE=str(pin), ASTRAFORM_EVALUATION_TOKEN="test-token"), \
                patch.object(self.initializer, "compose_settings", return_value=(["docker", "compose"], {})), \
                patch.object(self.initializer.subprocess, "run") as run:
            self.initializer.starter(["run", "--rm", "customer", "--wait"])
            args = run.call_args.args[0]
            self.assertNotIn("test-token", args)
            self.assertLess(args.index("ASTRAFORM_EVALUATION_TOKEN"), args.index("customer"))
            self.assertEqual(pin.read_text(), run.call_args.kwargs["env"]["ASTRAFORM_EVALUATION_BINDING"])

    def test_partner_request_schema_does_not_teach_bank_response_codes(self):
        self.initializer.initialize(self.platform, "ollama")
        bindings = self.initializer.env(self.runtime)
        schema = bindings["simulation.event.runtime.a2a.targets.banking-advice.input-schema-json"]
        source = packager.ROOT / packager.FILES["bank-backend.input.schema.json"]
        response = json.loads(source.with_name("output.schema.json").read_text())
        self.assertIn("customerMessage", schema)
        for decision in response["properties"]["decision"]["enum"]:
            self.assertNotIn(decision, schema)

    def test_initialization_preserves_runtime_file_and_refuses_duplicate_configuration(self):
        inode = self.runtime.stat().st_ino
        self.initializer.initialize(self.platform, "gemini")
        backup = self.root / "private/runtime.properties.before-starter"
        self.assertEqual(self.original, backup.read_text())
        self.assertEqual(inode, self.runtime.stat().st_ino)  # Existing bind mounts keep the same file.
        self.assertTrue(self.runtime.read_text().startswith(self.original))
        self.assertIn("simulation.event.runtime.a2a.targets.banking-advice.customer-reply-pointer=/message",
                      self.runtime.read_text().splitlines())
        self.assertEqual(0o600, (self.root / "private/partner.env").stat().st_mode & 0o777)
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        runtime = self.runtime.read_bytes()
        with self.assertRaisesRegex(ValueError, "already initialized"):
            self.initializer.initialize(self.platform, "ollama")
        self.assertEqual(runtime, self.runtime.read_bytes())
        self.assertEqual(before, {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()})

    def assert_selected_profile_wiring(self, selected, starter):
        partner = self.initializer.env(starter / "private/partner.env")
        bindings = self.initializer.env(starter / "private/runtime-bindings.properties")
        self.assertEqual(selected, partner)
        # Both outer deadlines need room for the model, the bounded bank read and the reply.
        deadlines = {}
        for key in ("request-timeout", "poll-timeout"):
            timeout = float(bindings["simulation.event.runtime.a2a." + key].removesuffix("s"))
            self.assertTrue(math.isfinite(timeout))
            self.assertGreater(timeout, 10 + float(selected["BANKING_LLM_TIMEOUT_SECONDS"]))
            self.assertLessEqual(timeout, 900)
            deadlines[key] = timeout
        for key in ("simulation.event.runtime.a2a.targets.banking-advice.binding-revision",
                    "simulation.event.runtime.mcp.bindings.banking.binding-revision"):
            self.assertEqual(selected["BANKING_LLM_BINDING_REVISION"], bindings[key])
        return deadlines

    def test_cli_inherits_platform_ollama_profile_and_outer_deadlines_cover_model_call(self):
        with (self.platform / ".env").open("a") as settings:
            settings.write("ASTRAFORM_MODEL_PROFILE=ollama\n")
        selected = self.initializer.env(self.root / "models/ollama.env.example")
        shutil.copyfile(self.initializer.__file__, self.root / "init.py")
        subprocess.run([sys.executable, "-B", "init.py", "--platform", str(self.platform)],
                       cwd=self.root, check=True, capture_output=True)
        self.assert_selected_profile_wiring(selected, self.root)

    def test_missing_profile_and_excessive_transport_budget_fail_before_writes(self):
        with self.assertRaisesRegex(ValueError, "--model"):
            self.initializer.initialize(self.platform)
        profile = self.root / "models/ollama.env.example"
        selected = self.initializer.env(profile)
        selected["BANKING_LLM_TIMEOUT_SECONDS"] = "840.1"
        profile.write_text("".join(f"{key}={value}\n" for key, value in selected.items()))
        with self.assertRaisesRegex(ValueError, "TIMEOUT_SECONDS"):
            self.initializer.initialize(self.platform, "ollama")
        self.assertEqual(self.original, self.runtime.read_text())
        self.assertFalse((self.root / "private").exists())

    def test_existing_ollama_poll_timeout_is_preserved_before_any_starter_write(self):
        existing = self.original + "simulation.event.runtime.a2a.poll-timeout=90s\n"
        self.runtime.write_text(existing)
        with self.assertRaisesRegex(ValueError, "already has an A2A poll timeout"):
            self.initializer.initialize(self.platform, "ollama")
        self.assertEqual(existing, self.runtime.read_text())
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse((self.root / "private").exists())

    def test_explicit_gemini_overrides_platform_profile_and_covers_model_call(self):
        with (self.platform / ".env").open("a") as settings:
            settings.write("ASTRAFORM_MODEL_PROFILE=ollama\n")
        selected = self.initializer.env(self.root / "models/gemini.env.example")
        self.initializer.initialize(self.platform, "gemini")
        self.assert_selected_profile_wiring(selected, self.root)

    def test_gemini_existing_poll_timeout_is_preserved_before_any_starter_write(self):
        existing = self.original + "simulation.event.runtime.a2a.poll-timeout=90s\n"
        self.runtime.write_text(existing)
        with self.assertRaisesRegex(ValueError, "already has an A2A poll timeout"):
            self.initializer.initialize(self.platform, "gemini")
        self.assertEqual(existing, self.runtime.read_text())
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse((self.root / "private").exists())

    def test_a2a_budget_and_binding_revision_follow_selected_profile(self):
        observed = []
        for index, timeout in enumerate(("37.25", "241.25")):
            with self.subTest(timeout=timeout):
                starter = self.root.with_name(f"starter-override-{index}")
                platform = self.platform.with_name(f"platform-override-{index}")
                shutil.copytree(self.root, starter)
                shutil.copytree(self.platform, platform)
                profile_path = starter / "models/gemini.env.example"
                selected = self.initializer.env(profile_path)
                selected.update(BANKING_LLM_TIMEOUT_SECONDS=timeout,
                                BANKING_LLM_BINDING_REVISION="operator-reviewed-profile")
                profile_path.write_text("".join(f"{key}={value}\n" for key, value in selected.items()))
                with patch.object(self.initializer, "ROOT", starter):
                    self.initializer.initialize(platform, "gemini")
                observed.append(self.assert_selected_profile_wiring(selected, starter))
        for key in ("request-timeout", "poll-timeout"):
            self.assertGreater(observed[1][key], observed[0][key])

    def test_compose_uses_saved_project_and_images_even_for_down(self):
        self.initializer.initialize(self.platform, "gemini")
        images = {key: f"registry.example/{key}@sha256:" + "a" * 64
                  for key in ("banking", "advice", "postgres")}
        (self.root / "image-lock.json").write_text(json.dumps(images))
        (self.root / "release.env").write_text(
            f"BANKING_IMAGE={images['banking']}\nADVICE_IMAGE={images['advice']}\nPOSTGRES_IMAGE={images['postgres']}\n")
        saved_project = self.initializer.env(self.root / ".env")["COMPOSE_PROJECT_NAME"]
        with patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": "unrelated-production",
                                    "ADVICE_IMAGE": "unrelated/agent:latest"}):
            for arguments in (["up", "-d"], ["down"]):
                with self.subTest(arguments=arguments), patch.object(self.initializer.subprocess, "run") as run:
                    run.return_value.returncode = 0
                    self.assertEqual(0, self.initializer.compose(arguments))
                    command = run.call_args.args[0]
                    self.assertEqual(saved_project, command[command.index("--project-name") + 1])
                    self.assertEqual(saved_project, run.call_args.kwargs["env"]["COMPOSE_PROJECT_NAME"])
                    self.assertEqual(images["advice"], run.call_args.kwargs["env"]["ADVICE_IMAGE"])
                    self.assertEqual(arguments, command[-len(arguments):])

    def test_existing_bank_binding_is_not_overwritten(self):
        existing = self.original + "simulation.event.runtime.mcp.bindings.banking.endpoint=http://another-bank/mcp\n"
        self.runtime.write_text(existing)
        with self.assertRaisesRegex(ValueError, "already has banking bindings"):
            self.initializer.initialize(self.platform, "gemini")
        self.assertEqual(existing, self.runtime.read_text())
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse((self.root / "private").exists())

    def test_java_monthly_initializer_installs_native_reference_domain_without_overwriting_private_state(self):
        self.initializer.initialize(self.platform, "gemini")
        settings = self.initializer.env(self.root / ".env")
        bindings = (self.root / "private/runtime-bindings.properties").read_text()
        self.assertIn("-bank:8094/mcp", bindings)
        self.assertIn("simulation.event.runtime.domain.bindings.banking-reference.domain-id=banking\n", bindings)
        self.assertIn("-bank:8094\n", bindings)
        self.assertEqual("8094", settings["BANKING_SERVICE_PORT"])
        self.assertEqual("true", settings["BANKING_NATIVE_ENABLED"])
        self.assertEqual(self.original, (self.root / "private/runtime.properties.before-starter").read_text())

    def test_existing_domain_owner_is_preserved(self):
        existing = self.original + "simulation.event.runtime.domain.bindings.banking-reference.base-url=http://another-bank\n"
        self.runtime.write_text(existing)
        with self.assertRaisesRegex(ValueError, "already has banking bindings"):
            self.initializer.initialize(self.platform, "gemini")
        self.assertEqual(existing, self.runtime.read_text())
        self.assertFalse((self.root / ".env").exists())

    def test_mismatched_bank_metadata_is_refused_before_private_configuration_changes(self):
        path = self.root / "starter-config.json"
        metadata = json.loads(path.read_text())
        for changes in ({"bankPort": 8092},
                        {"scenario": "issued", "nativeDomainEnabled": False},
                        {"bankImplementation": "python", "bankPort": 8092, "domainId": "banking-python",
                         "scenario": "monthly", "nativeDomainEnabled": True}):
            with self.subTest(changes=changes):
                path.write_text(json.dumps({**metadata, **changes}))
                with self.assertRaisesRegex(ValueError, "Invalid packaged"):
                    self.initializer.initialize(self.platform, "gemini")
                self.assertFalse((self.root / ".env").exists())
                self.assertFalse((self.root / "private").exists())
                self.assertEqual(self.original, self.runtime.read_text())


if __name__ == "__main__":
    unittest.main()
