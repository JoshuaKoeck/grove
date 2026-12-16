import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

FAKE_AGENT = textwrap.dedent(
    """
    import sys, pathlib
    mode, prompt = sys.argv[1], sys.argv[2]
    with open("agent_calls.txt", "a") as f:
        f.write(f"{mode}: {prompt.splitlines()[0]}\\n")
    print(f"agent ({mode}) working on: {prompt.splitlines()[0]}")
    if "failed with exit code" in prompt and pathlib.Path(".can_fix").exists():
        pathlib.Path("fixed.txt").write_text("ok")
    if "AGENT_FAIL" in prompt:
        sys.exit(2)
    """
)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A git repo plus an isolated grove config using a fake agent."""
    cfg = tmp_path / "config"
    cfg.mkdir()
    agent = tmp_path / "fake_agent.py"
    agent.write_text(FAKE_AGENT)
    # forward slashes: valid in a TOML string and accepted by Windows
    py = Path(sys.executable).as_posix()
    agent = agent.as_posix()
    (cfg / "config.toml").write_text(
        textwrap.dedent(
            f"""
            default_agent = "fake"
            notify = false
            splash = false
            autostart = false
            check_tools = false
            alf_ad = false
            [agents.fake]
            label = "Fake"
            interactive = "true"
            resume = "true"
            run = "'{py}' '{agent}' fresh {{prompt}}"
            run_continue = "'{py}' '{agent}' continue {{prompt}}"
            """
        )
    )
    (cfg / "tasks.toml").write_text("")
    monkeypatch.setenv("GROVE_CONFIG_DIR", str(cfg))

    repo = tmp_path / "proj"
    repo.mkdir()
    run = lambda *a: subprocess.run(a, cwd=repo, check=True, capture_output=True)  # noqa: E731
    run("git", "init", "-q", "-b", "main")
    run("git", "config", "user.email", "t@example.com")
    run("git", "config", "user.name", "T")
    (repo / "README.md").write_text("hi\n")
    run("git", "add", ".")
    run("git", "commit", "-qm", "init")

    class E:
        root = repo
        config = cfg

        @staticmethod
        def tasks(toml: str) -> None:
            (cfg / "tasks.toml").write_text(textwrap.dedent(toml))

    return E
