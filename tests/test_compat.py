import os
import subprocess

import pytest

from grove import compat

pytestmark = pytest.mark.skipif(compat.IS_WINDOWS, reason="a Mac/Linux PATH problem")


def working_git() -> str:
    for d in os.environ["PATH"].split(os.pathsep) + ["/usr/bin"]:
        cand = os.path.join(d, "git")
        if os.access(cand, os.X_OK) and compat._runs(cand):
            return os.path.realpath(cand)
    pytest.skip("no git")


@pytest.fixture
def fake_path(tmp_path, monkeypatch):
    """PATH = [broken git?] + a folder with a git that runs + the basics."""
    good = tmp_path / "good"
    good.mkdir()
    (good / "git").symlink_to(working_git())
    monkeypatch.setenv("GROVE_CONFIG_DIR", str(tmp_path / "config"))
    compat.git_fix_dir.cache_clear()

    def make(broken_first: bool) -> str:
        dirs = [str(good), "/usr/bin", "/bin"]
        if broken_first:
            # like an Intel-only git on an Apple Silicon Mac: first on PATH, but it can't run
            broken = tmp_path / "broken"
            broken.mkdir(exist_ok=True)
            (broken / "git").write_bytes(b"\xcf\xfa\xed\xfe\x07\x00\x00\x01" + b"\x00" * 64)
            (broken / "git").chmod(0o755)
            dirs.insert(0, str(broken))
        path = os.pathsep.join(dirs)
        monkeypatch.setenv("PATH", path)
        return path

    yield make
    compat.git_fix_dir.cache_clear()


def sh_git(path: str) -> subprocess.CompletedProcess:
    """`git --version` run the way a shell task runs (bash; it stops at the first git it finds)."""
    argv = compat.shell_argv("git --version")
    return subprocess.run(argv, capture_output=True, text=True, env={**os.environ, "PATH": path})


def test_tasks_get_a_git_that_runs_when_the_first_one_cannot(fake_path):
    path = fake_path(broken_first=True)
    assert sh_git(path).returncode != 0  # bash stops at the broken git: why `git push` tasks failed

    fix = compat.git_fix_dir()
    assert fix is not None
    assert os.path.realpath(os.path.join(fix, "git")) == working_git()
    fixed = sh_git(f"{fix}{os.pathsep}{path}")
    assert fixed.returncode == 0 and fixed.stdout.startswith("git version")


def test_no_fix_when_git_works(fake_path):
    fake_path(broken_first=False)
    assert compat.git_fix_dir() is None
