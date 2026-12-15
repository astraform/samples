#!/usr/bin/env python3
"""Build a standalone starter on this Docker host."""
import argparse
from pathlib import Path
import secrets
import subprocess
import sys

from package import package

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for the extracted starter and archive")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or args.output.is_symlink():
        parser.error("Choose a new output directory")
    tag = "local-" + secrets.token_hex(6)
    images = {}
    dockerfiles = {
        "tools": "starters/campaign-launch-readiness/Dockerfile",
        "domain": "providers/campaign-launch-readiness/Dockerfile",
        "agency": "agents/campaign-launch-readiness/Dockerfile",
    }
    for role, dockerfile in dockerfiles.items():
        image = f"astraform/campaign-launch-readiness-{role}:{tag}"
        subprocess.run(["docker", "build", "-f", dockerfile, "-t", image, "."], cwd=ROOT, check=True)
        images[role] = image
    folder = package("v0.0.0-local", images, output, local_verification=True)
    print(f"Starter ready in {folder}. Keep its local images installed on this host.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
