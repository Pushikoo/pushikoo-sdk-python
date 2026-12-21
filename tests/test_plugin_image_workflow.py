import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/plugin-image.yml"


def _bash() -> Path:
    if os.name == "nt":
        # PowerShell often resolves System32/bash.exe (the WSL launcher). The
        # mocks and the Git checkout need a shell sharing the Windows filesystem.
        cygpath = shutil.which("cygpath")
        git = shutil.which("git")
        candidates = []
        if cygpath:  # Git Bash already on PATH
            candidates.append(Path(cygpath).parent)
        if git:  # PowerShell with only Git/cmd on PATH
            candidates.append(Path(git).resolve().parents[1] / "usr/bin")
        for directory in candidates:
            bash = directory / "bash.exe"
            if bash.is_file() and (directory / "cygpath.exe").is_file():
                return bash
        pytest.skip("Workflow tests require Git Bash and cygpath, not the WSL launcher")
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("Bash is required for workflow shell tests")
    return Path(bash)


def _runner(tmp_path: Path, bash: Path, **overrides):
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf8"))
    job = spec["jobs"]["plugin"]
    step = next(s for s in job["steps"] if s.get("name") == "Run protocol checks")
    workspace = tmp_path / "caller"
    workspace.mkdir()
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    scripts = tmp_path / "bin"
    scripts.mkdir()
    event_log = tmp_path / "docker.jsonl"
    docker = scripts / "docker"
    docker.write_text(
        "#!/usr/bin/env python\n"
        "import json, os, sys\n"
        "with open(os.environ['DOCKER_LOG'], 'a', encoding='utf8') as f:\n"
        " f.write(json.dumps(sys.argv[1:])+'\\n')\n",
        encoding="utf8",
        newline="\n",
    )
    docker.chmod(0o755)
    openssl = scripts / "openssl"
    openssl.write_text(
        "#!/bin/sh\nprintf 'temporary-secret\\n'\n", encoding="utf8", newline="\n"
    )
    openssl.chmod(0o755)
    fixture = {"message": {"source_id": "mock", "body": "test"}}
    compose = (
        "services:\\n  mock:\\n    image: python:3.12-slim\\n"
        "networks:\\n  default:\\n    name: pushikoo-test\\n    external: true\\n"
    )
    (workspace / "fixture.json").write_text(json.dumps(fixture), encoding="utf8")
    (workspace / "compose.yaml").write_text(
        compose.replace("\\n", "\n"), encoding="utf8"
    )
    subprocess.run(["git", "init", "-q", str(workspace)], check=True)
    subprocess.run(["git", "-C", str(workspace), "add", "."], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(workspace),
            "-c",
            "user.name=CI",
            "-c",
            "user.email=ci@example.invalid",
            "commit",
            "-qm",
            "fixtures",
        ],
        check=True,
    )
    workspace_for_shell = str(workspace.resolve())
    runner_temp_for_shell = str(runner_temp.resolve())
    if os.name == "nt":
        workspace_for_shell, runner_temp_for_shell = subprocess.run(
            [
                bash.with_name("cygpath.exe"),
                "-u",
                workspace_for_shell,
                runner_temp_for_shell,
            ],
            check=True,
            capture_output=True,
            encoding="utf-8",
        ).stdout.splitlines()
    env = {
        **os.environ,
        "PATH": os.pathsep.join(
            (
                str(scripts),
                str(Path(sys.executable).parent),
                str(bash.parent),
                os.environ["PATH"],
            )
        ),
        "GITHUB_WORKSPACE": workspace_for_shell,
        "RUNNER_TEMP": runner_temp_for_shell,
        "DOCKER_LOG": str(event_log),
        "GITHUB_REF": "refs/heads/rewrite",
        "PUSHIKOO_JOIN_SECRET": "",
        "IMAGE": "ghcr.io/pushikoo/example:sha-1234567",
        "ALLOW_PUSH": "true",
        "TEST_COMPOSE": "",
        "FIXTURE_FILE": "",
        "FIXTURE": "",
    }
    env.update(overrides)
    return step["run"], workspace, runner_temp, event_log, env


def _run(tmp_path, **overrides):
    bash = _bash()
    script, workspace, runner_temp, event_log, env = _runner(
        tmp_path, bash, **overrides
    )
    result = subprocess.run(
        [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
        cwd=workspace,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    events = (
        [
            json.loads(line)
            for line in event_log.read_text(encoding="utf-8").splitlines()
        ]
        if event_log.exists()
        else []
    )
    return result, events, runner_temp


def test_defaults_keep_no_compose_and_empty_fixture(tmp_path):
    result, events, runner_temp = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert [event[:2] for event in events if event[:1] == ["network"]] == [
        ["network", "create"],
        ["network", "rm"],
    ]
    assert not any(event[:1] == ["compose"] for event in events)
    checker = next(event for event in events if event[:2] == ["run", "--rm"])
    assert "--allow-push" in checker
    assert "--fixture" not in checker
    assert not list(runner_temp.iterdir())


def test_compose_and_checked_in_fixture_order_and_cleanup(tmp_path):
    result, events, runner_temp = _run(
        tmp_path, TEST_COMPOSE="compose.yaml", FIXTURE_FILE="fixture.json"
    )
    assert result.returncode == 0, result.stderr
    compose = [event for event in events if event[:1] == ["compose"]]
    assert Path(compose[0][2]).name == "compose.yaml"
    assert compose[0][3:] == ["up", "-d", "--wait"]
    assert Path(compose[-1][2]).name == "compose.yaml"
    assert compose[-1][3:] == ["down", "-v"]
    names = [event[0] for event in events]
    assert names.index("network") < names.index("compose") < names.index("run")
    assert names[-3:] == ["rm", "compose", "network"]
    checker = next(event for event in events if event[:2] == ["run", "--rm"])
    assert "--allow-push" in checker and "--fixture" in checker
    fixture_index = checker.index("--fixture")
    assert Path(checker[fixture_index + 1]).name == "fixture.json"
    assert "-v" in checker
    assert not list(runner_temp.iterdir())


def test_fixture_secret_still_works_without_compose(tmp_path):
    fixture = '{"config": {}, "instance_config": {}}'
    result, events, runner_temp = _run(tmp_path, FIXTURE=fixture)
    assert result.returncode == 0, result.stderr
    assert not any(event[:1] == ["compose"] for event in events)
    checker = next(event for event in events if event[:2] == ["run", "--rm"])
    assert "--fixture" in checker and "-v" in checker
    assert fixture not in " ".join(str(arg) for arg in events)
    assert not list(runner_temp.iterdir())


@pytest.mark.parametrize(
    "overrides",
    [
        {"FIXTURE": '{"message":{}}', "FIXTURE_FILE": "fixture.json"},
        {"TEST_COMPOSE": "../outside.yaml"},
        {"FIXTURE_FILE": "../outside.json"},
        {"TEST_COMPOSE": str(Path.cwd() / "compose.yaml")},
    ],
)
def test_invalid_input_fails_before_network_creation(tmp_path, overrides):
    result, events, _ = _run(tmp_path, **overrides)
    assert result.returncode != 0
    assert not any(event[:2] == ["network", "create"] for event in events)
