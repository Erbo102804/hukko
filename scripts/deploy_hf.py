"""Publish ReelPilot to a Hugging Face Space (Docker SDK).

Log in once in a terminal (paste your own write token there, never in chat):
    src/reelpilot/.venv/bin/hf auth login
Then:
    src/reelpilot/.venv/bin/python scripts/deploy_hf.py <username>/reelpilot [--private]
"""
from __future__ import annotations

import argparse
import re
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parents[1]
SKIP = shutil.ignore_patterns(".venv", "__pycache__", "*.pyc", ".DS_Store")


def bundle(dest: Path) -> None:
    shutil.copy(ROOT / "deploy/huggingface/Dockerfile", dest / "Dockerfile")
    shutil.copy(ROOT / "deploy/huggingface/README.md", dest / "README.md")
    shutil.copy(ROOT / "src/reelpilot/requirements.txt", dest / "requirements.txt")
    shutil.copytree(ROOT / "src/reelpilot", dest / "reelpilot", ignore=SKIP)


def space_url(repo_id: str) -> str:
    return "https://" + re.sub(r"[^a-z0-9]+", "-", repo_id.lower()).strip("-") + ".hf.space"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("repo_id", help="username/space-name")
    p.add_argument("--private", action="store_true", help="only you can open the Space")
    args = p.parse_args()
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo_id):
        p.error("repo_id must look like username/reelpilot")

    api = HfApi()
    api.whoami()  # fails early with a clear message if not logged in
    api.create_repo(args.repo_id, repo_type="space", space_sdk="docker",
                    private=args.private, exist_ok=True)
    url = space_url(args.repo_id)
    api.add_space_variable(args.repo_id, "PUBLIC_URL", url)
    api.add_space_variable(args.repo_id, "MAX_UPLOAD_MB", "200")
    existing = {s.key for s in api.get_space_secrets(args.repo_id)} if hasattr(api, "get_space_secrets") else set()
    if "SECRET_KEY" not in existing:
        api.add_space_secret(args.repo_id, "SECRET_KEY", secrets.token_hex(32))

    with tempfile.TemporaryDirectory() as tmp:
        bundle(Path(tmp))
        api.upload_folder(repo_id=args.repo_id, repo_type="space", folder_path=tmp,
                          commit_message="Deploy ReelPilot", delete_patterns=["reelpilot/**"])  # keep .gitattributes
    print("Space:", f"https://huggingface.co/spaces/{args.repo_id}")
    print("Site: ", url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
