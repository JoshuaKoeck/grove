"""The "Deploy on Alf" button: computer/alf.toml, and what a login on that computer runs."""

import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

from grove import alf, cli, compat, computer, term
from grove.tools import GH_APT

ROOT = Path(__file__).resolve().parent.parent
BUTTON = ROOT / "computer" / "alf.toml"
README = ROOT / "README.md"
DEPLOY_URL = "https://runalf.com/deploy?url=https://github.com/JoshuaKoeck/grove/blob/main/computer/alf.toml"


def button() -> dict:
    return tomllib.loads(BUTTON.read_text(encoding="utf-8"))


def hook() -> str:
    """The lines the computer's install adds to ~/.bashrc."""
    install = button()["computers"]["grove"]["install"]
    return install.split("cat >> ~/.bashrc <<'GROVE'\n", 1)[1].split("\nGROVE", 1)[0]


def test_the_button_makes_a_computer_with_grove():
    data = button()
    assert data["template"]["name"] == "grove" and data["template"]["after"].strip()
    assert "project" not in data  # Alf leaves it out (and says so): you pick the project
    pc = data["computers"]["grove"]
    assert pc["system"] == "claude" and pc["idle"] == "never" and pc["size"] in computer.SIZES
    install = pc["install"]
    assert len(install) <= 8000  # Alf's limit
    assert " ".join(GH_APT.split()) in " ".join(install.replace("\\\n", " ").split())  # GitHub's own steps, as grove's
    assert "JoshuaKoeck/grove/main/install.sh | sh" in install
    assert "_computer-start" in hook()
    assert pc["env"]["GROVE_REPO"] == "${REPO}" and "REPO" in data["template"]["inputs"]
    assert all(len(i["label"]) <= 80 for i in data["template"]["inputs"].values())  # Alf's limit


@pytest.mark.skipif(compat.IS_WINDOWS, reason="the computer runs bash")
def test_its_scripts_are_valid_bash():
    install = button()["computers"]["grove"]["install"]
    for script in (install, computer.setup_script()):
        r = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
        assert r.returncode == 0, r.stderr


def test_the_readme_has_the_button():
    assert f"[![Deploy on Alf](https://runalf.com/deploy-button.svg)]({DEPLOY_URL})" in README.read_text(encoding="utf-8")


def test_grove_leaves_the_buttons_file_out_of_its_deploys(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "alf.toml").write_text('project = "shop"\n')
    (tmp_path / "computer").mkdir()
    (tmp_path / "computer" / "alf.toml").write_text(BUTTON.read_text(encoding="utf-8"))
    assert [c.project for c in alf.configs(tmp_path)] == ["shop"]


@pytest.mark.parametrize(
    "given, url, folder",
    [
        ("git@github.com:you/app.git", "https://github.com/you/app.git", "app"),
        ("you/app", "https://github.com/you/app.git", "app"),
        ("https://gitlab.com/team/site.git", "https://gitlab.com/team/site.git", "site"),
        ("", "", "project"),
    ],
)
def test_the_first_login_works_out_the_repository(tmp_path, monkeypatch, given, url, folder):
    ran = []
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("GROVE_REPO", given)
    monkeypatch.setattr(computer.os, "execvp", lambda exe, argv: ran.append(argv))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli.main(["_computer-start"]) == 0
    [argv] = ran
    assert argv[:2] == ["bash", "-c"] and argv[2] == computer.setup_script()
    assert argv[3:] == ["grove-setup", url, str(tmp_path / folder)]
    assert (tmp_path / computer.SAVED).read_text() == str(tmp_path / folder)


def test_it_asks_when_the_form_had_none_and_later_logins_go_back(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("GROVE_REPO", raising=False)
    monkeypatch.setattr(computer.os, "execvp", lambda exe, argv: ran.append(argv))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "you/shop")
    computer.start([])
    assert ran[-1][-2:] == ["https://github.com/you/shop.git", str(tmp_path / "shop")]

    (tmp_path / "shop" / ".git").mkdir(parents=True)  # cloned
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("asked again"))
    computer.start([])
    assert ran[-1][-2:] == ["", str(tmp_path / "shop")]  # SETUP skips what's done, and prints the link


def run_in_pty(argv: list[str], home: Path, before: str = "") -> str:
    env = {k: v for k, v in os.environ.items() if k != "GROVE_START"}
    env["HOME"] = str(home)
    done, out = [], []
    term.Session(argv, str(home), 10, 100, on_output=out.append, on_exit=done.append, env=env)
    deadline = time.time() + 10
    while not done and time.time() < deadline:
        time.sleep(0.05)
    return term.plain_text(b"".join(out))


@pytest.mark.skipif(not term.supported() or compat.IS_WINDOWS, reason="needs bash and a POSIX pseudo-terminal")
def test_an_ssh_login_on_a_fresh_home_reaches_grove(tmp_path):
    """The computer's home starts empty: no ~/.profile, which is what a login shell reads, so
    the install puts the system's (or a small one) there first."""
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    fake = home / ".local" / "bin" / "grove"
    fake.write_text(FAKE_GROVE)
    fake.chmod(0o755)
    install = button()["computers"]["grove"]["install"]
    setup_home = install[install.index("# home"):install.index("# what grove needs")]
    r = subprocess.run(["bash", "-c", setup_home], cwd=home, env={**os.environ, "HOME": str(home)},
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr

    out = run_in_pty(["bash", "-lic", "command -v grove; echo shell-ready"], home)  # what alf ssh starts
    files = {p.name: p.read_text(errors="replace") for p in home.iterdir() if p.is_file()}
    assert "grove _computer-start start=0" in out, (out, files)
    flat = "".join(line.rstrip() for line in out.splitlines())  # long paths wrap at the terminal's width
    assert str(fake) in flat and "shell-ready" in out  # and grove is on PATH in that shell


FAKE_GROVE = """#!/bin/sh
echo "grove $1 start=$GROVE_START"
"""


@pytest.mark.skipif(not term.supported() or compat.IS_WINDOWS, reason="needs bash and a POSIX pseudo-terminal")
def test_a_login_opens_grove_once(tmp_path):
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    fake = home / ".local" / "bin" / "grove"
    fake.write_text(FAKE_GROVE)
    fake.chmod(0o755)
    (home / ".bashrc").write_text(hook() + "\n")

    def login(before: str = "") -> str:
        env = {k: v for k, v in os.environ.items() if k != "GROVE_START"}
        env["HOME"] = str(home)
        done, out = [], []
        # set inside: the session leaves TMUX out of what it passes on
        term.Session(["bash", "-c", before + '. "$HOME/.bashrc"; echo shell-ready'], str(home), 10, 80,
                     on_output=out.append, on_exit=done.append, env=env)
        deadline = time.time() + 10
        while not done and time.time() < deadline:
            time.sleep(0.05)
        return term.plain_text(b"".join(out))

    out = login()
    assert "grove _computer-start start=0" in out and "shell-ready" in out  # leaving grove gives the shell
    fake.rename(home / "grove.later")
    out = login()  # logged in before the install got to grove
    assert "still being installed" in out and "shell-ready" in out
    (home / "grove.later").rename(fake)
    assert "grove" not in login("export TMUX=/tmp/tmux-1000/default,1,0; ")  # in tmux already: nothing
    assert "grove" not in login("export GROVE_START=0; ")  # its own shells (a failed clone's) don't loop

    r = subprocess.run(["bash", "-c", '. "$HOME/.bashrc"; echo ran'], env={**os.environ, "HOME": str(home)},
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    assert r.stdout.strip() == "ran"  # `alf ssh grove uptime`, scp, VS Code: no terminal, no grove
