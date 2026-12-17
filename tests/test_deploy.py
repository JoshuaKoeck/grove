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


WHOAMI = """
  Signed in as  you@example.com (You)
  Organization  Acme Inc (acme), as owner
"""


def test_reads_who_alf_is_signed_in_as():
    acct = alf.parse_whoami(WHOAMI)
    assert (acct.email, acct.org, acct.org_slug) == ("you@example.com", "Acme Inc", "acme")
    assert acct.org_label() == acct.org_label("acme") == "Acme Inc (acme)"
    assert acct.org_label("other") == "other"  # alf.toml's own, as written
    assert alf.parse_whoami("something else").org_label() == ""


def test_the_deploy_dialog_says_where_it_goes(env, app, monkeypatch):
    """Which project, in which organization (alf.toml's, else the one alf uses), signed in as whom."""
    from conftest import Client

    fake = env.root.parent / "bin" / "alf"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\ncase $1 in whoami) cat <<'X'\n{WHOAMI}\nX\n;; projects) echo '[{{\"id\": \"p1\", \"slug\": \"shop\"}}]';; esac\n")
    fake.chmod(0o755)
    monkeypatch.setattr(alf, "cli", lambda: str(fake))
    c = Client(app)
    rid = c.get("state")["repo"]["id"]
    assert c.get("deploy", repo=rid)["account"] == {"email": "you@example.com", "org": "Acme Inc (acme)"}

    add_alf_toml(env.root)  # project shop, in acme
    (env.root / "web").mkdir()
    (env.root / "web" / "alf.toml").write_text('project = "blog"\n')  # no organization: alf's
    info = c.get("deploy", repo=rid)
    got = {x["where"]: (x["project"], x["org"], x["org_from_toml"], x["missing"]) for x in info["configs"]}
    assert got == {"app/alf.toml": ("shop", "Acme Inc (acme)", True, False),
                   "web/alf.toml": ("blog", "Acme Inc (acme)", False, True)}
