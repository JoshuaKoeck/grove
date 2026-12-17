import io
import json

from grove import _build, update

OLD = "a" * 40


def commits(*items):
    """GitHub's commit list: (sha, date, message), newest first."""
    data = [{"sha": s, "commit": {"message": m, "committer": {"date": d}}} for s, d, m in items]
    return io.BytesIO(json.dumps(data).encode())


def installed_as(monkeypatch, commit=OLD, date="2026-12-16T10:00:00+01:00"):
    monkeypatch.setattr(_build, "COMMIT", commit)
    monkeypatch.setattr(_build, "DATE", date)


def test_source_checkout_has_no_version(monkeypatch):
    installed_as(monkeypatch, "$Format:%H$", "$Format:%cI$")
    assert update.installed() == ("", "")
    assert update.check() is None


def test_lists_whats_new_and_caches_it(env, monkeypatch):
    installed_as(monkeypatch)
    calls = []

    def urlopen(req, timeout):
        calls.append(req.full_url)
        return commits(
            ("c" * 40, "2026-12-16T11:00:00Z", "Add an update button\n\nbody"),
            ("b" * 40, "2026-12-16T09:30:00Z", "Add chats"),  # 10:30 here: newer than 10:00+01:00
            (OLD, "2026-12-16T09:00:00Z", "the installed one"),
            ("0" * 40, "2026-12-15T09:00:00Z", "older"),
        )

    monkeypatch.setattr(update.urllib.request, "urlopen", urlopen)
    changes = update.check()
    assert [c.title for c in changes] == ["Add an update button", "Add chats"]
    assert "path=src" in calls[0]

    # asked again soon: the saved answer, no request
    assert [c.title for c in update.check()] == ["Add an update button", "Add chats"]
    assert len(calls) == 1

    # GitHub unreachable later on: still the saved answer
    def offline(req, timeout):
        raise OSError("offline")

    monkeypatch.setattr(update.urllib.request, "urlopen", offline)
    assert len(update.check(force=True)) == 2

    # a newer install doesn't use an answer about an older one
    installed_as(monkeypatch, "c" * 40, "2026-12-16T11:00:00Z")
    assert update.check() is None


def test_up_to_date(env, monkeypatch):
    installed_as(monkeypatch)
    monkeypatch.setattr(update.urllib.request, "urlopen",
                        lambda req, timeout: commits((OLD, "2026-12-16T09:00:00Z", "the installed one")))
    assert update.check() == []


def test_windows_update_waits_for_grove_to_close():
    script = update.windows_script([r"C:\Users\it's\uv.exe", "tool", "install", update.SOURCE], [10, 20])
    assert script.startswith("Wait-Process -Id 10,20")
    assert r"& 'C:\Users\it''s\uv.exe' 'tool' 'install' 'grove @ https://github.com/" in script


def test_install_command_is_the_installers(monkeypatch):
    monkeypatch.setattr(update, "uv_path", lambda: "/bin/uv")
    monkeypatch.delenv("GROVE_SOURCE", raising=False)
    assert update.install_argv() == ["/bin/uv", "tool", "install", "--force", "--refresh-package", "grove",
                                     "--python", ">=3.11", update.SOURCE]
    monkeypatch.setattr(update, "uv_path", lambda: None)
    assert update.install_argv() is None




def test_restart_needed_when_a_newer_grove_is_installed_under_it(monkeypatch, tmp_path):
    """grove update or uv replace the files while grove runs on with the code it started with."""
    build = tmp_path / "_build.py"
    monkeypatch.setattr(update, "__file__", str(tmp_path / "update.py"))
    monkeypatch.setattr(update, "_on_disk", (-1.0, ""))
    installed_as(monkeypatch)

    build.write_text(f'COMMIT = "{OLD}"\nDATE = "2026-12-16T10:00:00+01:00"\n')
    assert not update.restart_needed()

    build.write_text(f'COMMIT = "{"c" * 40}"\nDATE = "2026-12-17T10:00:00Z"\n')
    import os
    os.utime(build, (1, 1))  # a new mtime, however fast the test runs
    assert update.on_disk() == "c" * 40
    assert update.restart_needed()

    installed_as(monkeypatch, "$Format:%H$", "$Format:%cI$")  # a source checkout: nothing to restart into
    assert not update.restart_needed()
