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
    parser.add_argument("--bank", choices=("java", "python"), default="java")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or args.output.is_symlink():
        parser.error("Choose a new output directory")
    tag = "local-" + secrets.token_hex(6)
    images = {}
    dockerfiles = {
        "advice": "agents/credit-card-payment-advice/Dockerfile",
        "banking": ("providers/credit-card-payment-advice/java-spring-banking/Dockerfile" if args.bank == "java"
                    else "providers/credit-card-payment-advice/python-fastapi-banking/Dockerfile"),
    }
    for role, dockerfile in dockerfiles.items():
        image = f"astraform/credit-card-payment-advice-{role}:{tag}"
        subprocess.run(["docker", "build", "-f", dockerfile, "-t", image, "."], cwd=ROOT, check=True)
        images[role] = image
    images["postgres"] = "postgres@sha256:ca0bd484cb98bf4b24eb1010e73fb3fcbd6714d240fbc1a10eea5b7dbecb641d"
    if subprocess.run(["docker", "image", "inspect", images["postgres"]], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        subprocess.run(["docker", "pull", images["postgres"]], check=True)
    folder = package("v0.0.0-local", images, output, local_verification=True, bank=args.bank)
    print(f"Starter ready in {folder}. Keep its local images installed on this host.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
