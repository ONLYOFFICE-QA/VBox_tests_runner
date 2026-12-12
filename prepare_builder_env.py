#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Standalone script that prepares the environment for DocBuilder tests on macOS.

It does not depend on this project and uses only the Python standard library.
Clones Dep.Tests, document-builder-samples, build_tools and office-js-api into the
current working directory, configures docbuilder for the requested version and
patches the builder archive extraction in update.py the same way the test runner does.

Usage:
    python3 prepare_builder_env.py 9.1.0.100 [--run] [--force] [--force-patch] [--no-patch]
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from os.path import isdir, isfile, join
from typing import Optional

DEP_TESTS_REPO = "git@git.onlyoffice.com:ONLYOFFICE-QA/Dep.Tests.git"
BUILDER_SAMPLES_REPO = "git@git.onlyoffice.com:ONLYOFFICE/document-builder-samples.git"
BUILD_TOOLS_REPO = "git@git.onlyoffice.com:ONLYOFFICE/build_tools.git"
OFFICE_JS_API_REPO = "git@git.onlyoffice.com:ONLYOFFICE/office-js-api.git"

# Empty value means the default branch of the repository
DEP_TEST_BRANCH = ""
BUILDER_SAMPLES_BRANCH = ""
BUILD_TOOLS_BRANCH = ""
OFFICE_JS_API_BRANCH = "release/v10.0.0"

OLD_EXTRACT_CALL = 'base.extract("./builder.archive", "./")'
# -snld20 is needed to avoid the extraction error on macOS arm64 M4
NEW_EXTRACT_CALL = 'base.cmd_exe("7zz", ["x", "builder.archive", "-snld20", "-o./"])'
PATCH_CHIPS = ("Apple M4 Pro",)

TEST_SCRIPTS = ("check-framework.py", "check-docs.py", "check-tests.py", "check-pip-package.py")
VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)\.(\d+)$")


class Paths:
    """Local layout identical to the remote layout used by the test runner."""

    def __init__(self, root: str):
        """
        :param root: Base directory where all repositories are placed
        """
        self.root = root
        self.dep_test = join(root, "Dep.Test")
        self.docbuilder = join(self.dep_test, "docbuilder")
        self.docbuilder_config = join(self.docbuilder, "config.json")
        self.builder_samples = join(self.docbuilder, "document-builder-samples")
        self.update_script = join(self.docbuilder, "update.py")
        self.license_file = join(self.docbuilder, ".license", "license.xml")
        self.build_tools = join(root, "build_tools")
        self.office_js_api = join(root, "office-js-api")


def parse_version(version: str) -> tuple:
    """
    Validate the version and split it into components.

    :param version: Version in the format x.x.x.x
    :return: Tuple of four integers
    """
    match = VERSION_PATTERN.fullmatch(version)
    if not match:
        sys.exit(f"|ERROR| Version must be in the format x.x.x.x, got: {version}")
    return tuple(int(part) for part in match.groups())


def get_branch(version: str) -> str:
    """
    Resolve the docbuilder branch for the given version.

    :param version: Version in the format x.x.x.x
    :return: Branch name
    """
    major, minor, patch, _ = parse_version(version)
    if "99.99.99" in version:
        return "develop"
    prefix = "release" if patch == 0 else "hotfix"
    return f"{prefix}/v{major}.{minor}.{patch}"


def get_build(version: str) -> str:
    """
    Resolve the build number for docbuilder config.

    :param version: Version in the format x.x.x.x
    :return: Build number or 'latest'
    """
    build = parse_version(version)[3]
    return str(build) if build else "latest"


def run(cmd: list, cwd: Optional[str] = None, env: Optional[dict] = None) -> None:
    """
    Run a command and stop the script on failure.

    :param cmd: Command with arguments
    :param cwd: Working directory
    :param env: Environment variables
    """
    print(f"|INFO| $ {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=cwd, env=env, check=False)
    if result.returncode != 0:
        sys.exit(f"|ERROR| Command failed with exit code {result.returncode}: {' '.join(cmd)}")


def clone(repo: str, path: str, branch: Optional[str], force: bool) -> None:
    """
    Clone a repository into the given path.

    :param repo: Repository URL
    :param path: Destination directory
    :param branch: Branch to clone, default branch if empty
    :param force: Remove the existing directory before cloning
    """
    if isdir(path):
        if not force:
            print(f"|WARNING| {path} already exists, skipping clone (use --force to re-clone)")
            return
        shutil.rmtree(path)

    cmd = ["git", "clone", "--depth", "1"]
    if branch:
        cmd += ["--branch", branch]
    run(cmd + [repo, path])


def configure_docbuilder(paths: Paths, version: str) -> None:
    """
    Write branch and build into docbuilder config.json.

    :param paths: Local paths
    :param version: Version in the format x.x.x.x
    """
    if not isfile(paths.docbuilder_config):
        sys.exit(f"|ERROR| Config not found: {paths.docbuilder_config}")

    with open(paths.docbuilder_config, "r", encoding="utf-8") as file:
        data = json.load(file)

    data["branch"] = get_branch(version)
    data["build"] = get_build(version)

    with open(paths.docbuilder_config, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=2)
    print(f"|INFO| Configured docbuilder: branch={data['branch']}, build={data['build']}")


def get_chip_brand() -> str:
    """
    Return the CPU brand string from sysctl.

    :return: Brand string like 'Apple M4 Pro' or empty string on failure
    """
    try:
        result = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.brand_string"],
            capture_output=True, text=True, check=True
        )
        return result.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def need_patch(force_patch: bool) -> bool:
    """
    Check whether update.py extraction must be replaced with 7zz.

    :param force_patch: Patch regardless of the chip model
    :return: True if patch is required
    """
    if force_patch:
        return True
    return platform.machine() == "arm64" and get_chip_brand() in PATCH_CHIPS


def patch_update_script(paths: Paths) -> None:
    """
    Replace builder archive extraction in update.py with a 7zz call.

    :param paths: Local paths
    """
    if not isfile(paths.update_script):
        print(f"|WARNING| update.py not found: {paths.update_script}")
        return

    if shutil.which("7zz") is None:
        print("|WARNING| 7zz not found, install it: brew install sevenzip")

    with open(paths.update_script, "r", encoding="utf-8") as file:
        content = file.read()

    if NEW_EXTRACT_CALL in content:
        print("|INFO| update.py is already patched")
        return
    if OLD_EXTRACT_CALL not in content:
        print(f"|WARNING| Extract call not found in: {paths.update_script}")
        return

    with open(paths.update_script, "w", encoding="utf-8", newline="") as file:
        file.write(content.replace(OLD_EXTRACT_CALL, NEW_EXTRACT_CALL))
    print("|INFO| update.py patched to use 7zz")


def run_tests(paths: Paths) -> None:
    """
    Run update.py and all docbuilder check scripts.

    :param paths: Local paths
    """
    env = {**os.environ, "ONLYOFFICE_BUILDER_LICENSE": paths.license_file}
    run(["python3", paths.update_script], cwd=paths.docbuilder, env=env)
    for script in TEST_SCRIPTS:
        run(["python3", join(paths.docbuilder, script)], cwd=paths.docbuilder, env=env)


def parse_args() -> argparse.Namespace:
    """
    Parse command line arguments.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="Prepare DocBuilder tests environment on macOS")
    parser.add_argument("version", help="Builder version in the format x.x.x.x")
    parser.add_argument("--force", action="store_true", help="Re-clone existing repositories")
    parser.add_argument("--force-patch", action="store_true", help="Patch update.py on any Mac")
    parser.add_argument("--no-patch", action="store_true", help="Do not patch update.py")
    parser.add_argument("--run", action="store_true", help="Run update.py and tests after preparation")
    return parser.parse_args()


def main() -> None:
    """Entry point."""
    args = parse_args()
    parse_version(args.version)

    if platform.system() != "Darwin":
        print("|WARNING| This script is intended for macOS")

    paths = Paths(os.getcwd())

    clone(DEP_TESTS_REPO, paths.dep_test, DEP_TEST_BRANCH, args.force)
    clone(BUILDER_SAMPLES_REPO, paths.builder_samples, BUILDER_SAMPLES_BRANCH, args.force)
    clone(BUILD_TOOLS_REPO, paths.build_tools, BUILD_TOOLS_BRANCH, args.force)
    clone(OFFICE_JS_API_REPO, paths.office_js_api, OFFICE_JS_API_BRANCH, args.force)

    configure_docbuilder(paths, args.version)

    if not args.no_patch and need_patch(args.force_patch):
        patch_update_script(paths)

    print(f"|INFO| Environment is ready in: {paths.root}")
    print(f"|INFO| export ONLYOFFICE_BUILDER_LICENSE={paths.license_file}")

    if args.run:
        run_tests(paths)


if __name__ == "__main__":
    main()
