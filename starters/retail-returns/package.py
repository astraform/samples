#!/usr/bin/env python3
"""Package the retail-returns starter without building or publishing images."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FILES = {
    **{f"evaluation/{name}.json": f"starters/retail-returns/evaluation/{name}.json"
       for name in ("evaluation", "mappings", "previews")},
    **{name: f"starters/retail-returns/{name}" for name in (
        "compose.yaml", "init.py", "starter.sh", "README.md", "customers.json", "last-day.json", "outcomes.py",
        "shop-records.py",
    )},
    "retailer.py": "agents/retail-returns/retailer.py",
    "order.json": "providers/retail-returns/order.json",
    "lookup.py": "providers/retail-returns/lookup.py",
    "run-customer.py": "starters/retail-returns/run-customer.py",
    "scenario.json": "starters/retail-returns/scenario.json",
    "LICENSE": "starters/retail-returns/LICENSE",
    "NOTICE": "starters/retail-returns/NOTICE",
    "customer-run-evidence.py": "starters/retail-returns/customer-run-evidence.py",
}


COMPATIBILITY = {"pythonSdk": "0.3.7", "pythonSdkPackage": "astraform-sdk", "contracts": "1.3.0"}
DIGEST_IMAGE = re.compile(r"[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}")
TAGGED_IMAGE = re.compile(r"[a-z0-9][a-z0-9._:/-]*:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def declared_platform_release(local_verification, platform_release, required_capabilities=()):
    """Validate the selected dependency without claiming it has been published."""
    if local_verification:
        require(platform_release is None,
                "--platform-release cannot be combined with --local-verification")
        return None
    require(isinstance(platform_release, str),
            "Public packaging requires an explicit --platform-release such as v0.4.0")
    version = re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", platform_release)
    require(version is not None, "--platform-release must be a stable vMAJOR.MINOR.PATCH release")
    numbers = tuple(map(int, version.groups()))
    require(numbers[0] == 0 and numbers >= (0, 3, 0),
            "Public starters require a supporting v0.x platform release, at least v0.3.0")
    for capability in required_capabilities:
        minimum = (0, 4, 0) if capability in {"domainId", "completionPolicy.requestFactBindingMode"} else (0, 3, 0)
        require(numbers >= minimum,
                f"{capability} requires platform v{'.'.join(map(str, minimum))} or later")
    return platform_release


def starter_compatibility(platform_release, capabilities):
    if platform_release:
        platform = platform_release.removeprefix("v")
    else:
        platform = "unreleased-local-capabilities" if capabilities else "0.2.0"
    return {**COMPATIBILITY, "platform": platform}


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def anonymous_docker_environment(directory):
    original = Path(os.environ.get("DOCKER_CONFIG", Path.home() / ".docker"))
    config_file = original / "config.json"
    configuration = json.loads(config_file.read_text()) if config_file.is_file() else {}
    plugins = configuration.get("cliPluginsExtraDirs", [])
    require(isinstance(plugins, list) and all(isinstance(path, str) for path in plugins),
            "Docker cliPluginsExtraDirs must contain directory paths")
    # Keep plugin discovery, never copy registry credentials or credential helpers.
    plugin_paths = [str(Path(path).expanduser().resolve()) for path in plugins]
    plugin_paths.append(str((original / "cli-plugins").resolve()))
    write_json(Path(directory) / "config.json", {"cliPluginsExtraDirs": list(dict.fromkeys(plugin_paths))})
    environment = {**os.environ, "DOCKER_CONFIG": str(directory)}
    environment.pop("ASTRAFORM_RELEASE_STAGING", None)
    return environment


def inspect_public_image(image, environment):
    # Buildx loads the image configurations even for a manifest-only template.
    result = json.loads(subprocess.check_output([
        "docker", "buildx", "imagetools", "inspect", image,
        "--format", '{"manifest":{{json .Manifest}},"configs":{{json .Image}}}',
    ], text=True, timeout=120, env=environment))
    manifest = result.get("manifest")
    configs = result.get("configs")
    require(isinstance(manifest, dict) and isinstance(configs, dict)
            and all(isinstance(c, dict) for c in configs.values()),
            f"{image} must expose a manifest and multiple image configurations")
    # Retain only the fields needed to validate each use, never full image configs.
    return {
        "digest": manifest.get("digest"),
        "platforms": [entry.get("platform", {}) for entry in manifest.get("manifests", [])],
        "configs": [{"os": entry.get("os"), "architecture": entry.get("architecture"),
                     "revision": (entry.get("config", {}).get("Labels") or {}).get("org.opencontainers.image.revision")}
                    for entry in configs.values()],
    }


def verify_images(images, local_verification, source_revision, staging):
    local_ids = {}
    # Only share inspections with sibling outputs of this release preparation.
    shared = not local_verification and os.environ.get("ASTRAFORM_RELEASE_STAGING") == str(staging)
    cache = staging / "image-inspections.json"
    inspections = json.loads(cache.read_text()) if shared and cache.is_file() else {}
    with tempfile.TemporaryDirectory(prefix="astraform-anonymous-registry-") as configuration:
        environment = None if local_verification else anonymous_docker_environment(configuration)
        for name, image in images.items():
            if local_verification:
                identity = subprocess.check_output([
                    "docker", "image", "inspect", image, "--format", "{{.Id}}",
                ], text=True, timeout=30).strip()
                require(re.fullmatch(r"sha256:[0-9a-f]{64}", identity),
                        f"{name} is not an installed local image")
                local_ids[name] = identity
                continue
            if image not in inspections:
                inspections[image] = inspect_public_image(image, environment)
            inspection = inspections[image]
            require(inspection["digest"] == image.split("@", 1)[1],
                    f"{name} registry digest does not match the lock")
            required = {("linux", "amd64"), ("linux", "arm64")}
            platforms = {(entry.get("os"), entry.get("architecture")) for entry in inspection["platforms"]}
            require(required.issubset(platforms), f"{name} must expose Linux AMD64 and ARM64 images")
            configured = set()
            for entry in inspection["configs"]:
                platform = (entry.get("os"), entry.get("architecture"))
                if platform not in required:
                    continue
                if name != "postgres":
                    require(entry["revision"] == source_revision,
                            f"{name} source revision does not match for {platform}")
                configured.add(platform)
            require(required.issubset(configured), f"{name} has incomplete platform configuration metadata")
    if shared:
        write_json(cache, inspections)
    return local_ids


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def package_bundle(version, images, output, source_revision, files, bundle_name,
                   compatibility, schema_version, local_verification=False,
                   configuration=None, required_platform=None):
    """Build an allowlisted, deterministic starter archive."""
    require(re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", version),
            "version must be an explicit release version such as v0.2.0 or v0.2.0-local.1")
    require((local_verification and source_revision is None) or
            (isinstance(source_revision, str) and re.fullmatch(r"[0-9a-f]{40}", source_revision)),
            "source revision must be a full Git commit")
    require(isinstance(images, dict) and images, "image lock must not be empty")
    for name, image in images.items():
        pinned = isinstance(image, str) and DIGEST_IMAGE.fullmatch(image)
        tagged = (isinstance(image, str) and TAGGED_IMAGE.fullmatch(image)
                  and not image.startswith("sha256:"))
        require(pinned or (local_verification and tagged),
                f"{name} must be digest-pinned; installed tags require --local-verification")
    for filename, relative in files.items():
        require(not Path(filename).is_absolute() and ".." not in Path(filename).parts,
                "Starter destination must stay inside the archive")
        source = ROOT / relative
        require(source.is_file() and not source.is_symlink() and source.resolve().is_relative_to(ROOT.resolve()),
                f"Missing or unsafe starter source: {relative}")
    output = Path(output).resolve()
    names = (bundle_name, bundle_name + ".tar.gz", bundle_name + ".tar.gz.sha256")
    require(not any((output / name).exists() or (output / name).is_symlink() for name in names),
            "Output already exists; choose a fresh output directory or version")
    local_ids = verify_images(images, local_verification, source_revision, output.parent)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".astraform-starter-", dir=output) as directory:
        staging = Path(directory)
        bundle = staging / bundle_name
        bundle.mkdir()
        for filename, relative in files.items():
            target = bundle / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)
        write_json(bundle / "image-lock.json", images)
        variables = {name: name.upper() + "_IMAGE" for name in images}
        (bundle / "release.env").write_text("".join(
            f"{variables[key]}={images[key]}\n" for key in sorted(images)), encoding="utf-8")
        if configuration is not None:
            write_json(bundle / "starter-config.json", configuration)
        manifest = {
            "schemaVersion": schema_version,
            "version": version,
            "sourceRevision": source_revision,
            "compatibility": compatibility,
            "images": images,
            "files": {path.relative_to(bundle).as_posix(): {
                "sha256": file_hash(path), "sizeBytes": path.stat().st_size,
            } for path in sorted(bundle.rglob("*")) if path.is_file()},
        }
        if required_platform:
            manifest["requiredPlatform"] = required_platform
        manifest["compatibilityMeaning"] = (
            "These versions describe the source checkout. Check the installed image IDs separately."
            if local_verification else
            "Use the images in image-lock.json with the versions listed in compatibility. "
            "Check that your platform supports the capabilities in starter-config.json."
        )
        if local_verification:
            manifest.update(localVerificationOnly=True, localImageIds=local_ids,
                sourceRevisionMeaning="Local builds may have no Git revision. Use file hashes and installed image IDs to identify this build.")
        write_json(bundle / "bundle-manifest.json", manifest)
        for path in [bundle, *bundle.rglob("*")]:
            path.chmod(0o755 if path.is_dir() or path.name in ("init.py", "starter.sh") else 0o644)

        def metadata(member):
            member.uid = member.gid = member.mtime = 0
            member.uname = member.gname = ""
            return member

        archive = staging / names[1]
        with archive.open("wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
                with tarfile.open(fileobj=compressed, mode="w") as tar:
                    tar.add(bundle, arcname=bundle_name, filter=metadata)
        (staging / names[2]).write_text(f"{file_hash(archive)}  {archive.name}\n", encoding="utf-8")
        archive.chmod(0o644)
        (staging / names[2]).chmod(0o644)
        for name in names:
            (staging / name).rename(output / name)
    return output / bundle_name


def package(version, images, output, local_verification=False, source_revision=None,
            scenario="returns", platform_release=None):
    require(scenario == "returns", "Select the returns scenario")
    require(isinstance(images, dict) and set(images) == {"tools"},
                      "The retail image lock must contain exactly one tools reference")
    require(isinstance(images["tools"], str) and (local_verification or
                      re.fullmatch(r"ghcr\.io/astraform/[a-z0-9-]+@sha256:[0-9a-f]{64}", images["tools"])),
                      "Use a digest-pinned Astraform tools image")
    files = dict(FILES)
    if not local_verification:
        files["RELEASE-NOTES.md"] = f"docs/releases/{version}.md"
    launcher = runpy.run_path(str(Path(__file__).with_name("init.py")))
    for filename in ("scenario.json", "last-day.json"):
        source = ROOT / files[filename]
        require(source.is_file() and not source.is_symlink() and source.resolve().is_relative_to(ROOT),
                "Missing or unsafe retail scenario")
        if filename == "last-day.json":
            definition, _ = launcher["load_last_day"](source)
        else:
            definition = json.loads(source.read_text())
        require(definition["launch"].get("domainId") == "retail-returns",
                f"Use the retail-returns domainId in {filename}")
        policy = definition["launch"]["completionPolicy"]
        require(policy.get("requireCustomerFinish") is True if filename == "last-day.json"
                else "requireCustomerFinish" not in policy, f"Check the completion policy in {filename}")
        if filename == "last-day.json":
            # load_last_day rejects any automatic disclosure. Only the selected-order advice checks bind facts.
            continue
        require(policy.get("requestFactBindingMode") == "RESOLVE_TRUSTED",
                "Selected-order advice requires trusted fact resolution")
        bindings = policy.get("requestFactBindings")
        require(isinstance(bindings, list) and len(bindings) == 2 and all(
            {"requestPointer": pointer, "factPointer": pointer} in bindings
            for pointer in ("/orderId", "/itemCondition")), "Retail requires the order and condition from launch facts")
    customers = ROOT / files["customers.json"]
    require(customers.is_file() and not customers.is_symlink() and customers.resolve().is_relative_to(ROOT),
            "Missing or unsafe customers.json")
    # Validate the same customer definitions the launcher will use before checking images.
    launcher["load_customers"](customers)
    required_platform = {"domainId": "retail-returns",
                         "completionPolicy.requestFactBindingMode": "RESOLVE_TRUSTED",
                         "completionPolicy.requireCustomerFinish": True}
    capabilities = list(required_platform)
    platform_release = declared_platform_release(local_verification, platform_release, capabilities)
    if platform_release:
        required_platform["release"] = platform_release
    configuration = {
        "schemaVersion": "astraform.retail-starter.configuration.v1",
        "scenario": scenario,
        "requiresUnreleasedPlatform": local_verification,
        "requiredPlatformCapabilities": capabilities,
        "requiresUnreleasedCustomerSdk": False,
        "requiredCustomerSdkCapabilities": capabilities,
        "customerEvidenceHelper": "customer-run-evidence.py",
    }
    compatibility = starter_compatibility(platform_release, capabilities)
    return package_bundle(version, images, output, source_revision, files,
        f"astraform-retail-returns-starter-{version}", compatibility, "astraform.retail-starter.bundle.v1",
        local_verification, configuration, required_platform)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--source-revision", help="Full samples commit used to build the tools image")
    parser.add_argument("--image-lock", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scenario", choices=("returns",), default="returns")
    parser.add_argument("--platform-release", help="Compatible public platform release, such as v0.5.2")
    parser.add_argument("--local-verification", action="store_true")
    args = parser.parse_args()
    revision = args.source_revision
    bundle = package(args.version, json.loads(args.image_lock.read_text()), args.output,
                     args.local_verification, revision, args.scenario, args.platform_release)
    print(f"Prepared {bundle}. No images or releases published.")
    if args.local_verification:
        print("This local archive requires the recorded images already installed.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
