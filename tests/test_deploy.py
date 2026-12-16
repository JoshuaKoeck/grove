import subprocess
import sys
import types


from grove import alf


def add_alf_toml(root, where="app"):
    (root / where).mkdir()
    (root / where / "alf.toml").write_text('project = "shop"\norganization = "acme"\n')
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "alf"], cwd=root, check=True)


def test_finds_alf_toml_and_builds_commands(env):
    add_alf_toml(env.root)
    [cfg] = alf.configs(env.root)
    assert (cfg.project, cfg.organization, cfg.folder) == ("shop", "acme", env.root / "app")
    assert alf.deploy_argv("live")[1:] == ["deploy", "--wait"]
    assert alf.deploy_argv("candidate", "try it")[1:] == ["deploy", "--candidate", "-m", "try it", "--wait"]
    assert alf.deploy_argv("preview", preview="login")[1:] == ["deploy", "--preview", "login", "--wait"]
    assert alf.deploy_argv("plan")[1:] == ["deploy", "--plan"]


def test_finds_the_cli_where_its_installer_puts_it(tmp_path, monkeypatch):
    monkeypatch.setattr(alf, "shutil", types.SimpleNamespace(which=lambda name: None))  # not on the PATH
    monkeypatch.setenv("SMARTALFRED_INSTALL_DIR", str(tmp_path))
    assert alf.install_dirs()[0] == tmp_path  # where it was told to go, before the usual places
    exe = tmp_path / ("smartalfred.exe" if sys.platform == "win32" else "smartalfred")
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    assert alf.cli() == str(exe)
    assert "login" in alf.install_argv()[-1]


def test_no_browser_shows_the_link(monkeypatch):
    from grove import compat

    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.1 22 10.0.0.2 22")
    monkeypatch.setattr(alf, "cli", lambda: "alf")
    assert not compat.can_open_browser() and not compat.open_url("https://runalf.com")
    assert alf.login_argv() == ["alf", "login", "--no-browser"]
    assert alf.install_argv()[-1].endswith("login --no-browser") or "login --no-browser" in alf.install_argv()[-1]
