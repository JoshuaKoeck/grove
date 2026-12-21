"""The models and efforts an agent offers: a list in config.toml, or asked of its CLI (OpenCode, Codex)."""

import json
import sys
import textwrap
from pathlib import Path

from conftest import Client
from grove import actions, config, git, models, runner
from grove.store import Store

OPENCODE_SAYS = """opencode/big-pickle
{
  "id": "big-pickle",
  "providerID": "opencode",
  "name": "Big Pickle",
  "variants": {}
}
anthropic/claude-opus-5-5
{
  "id": "claude-opus-5-5",
  "name": "Claude Opus 5.5",
  "variants": {"low": {}, "high": {}, "max": {"thinking": {"budget": 32000}}}
}
openrouter/no-details
"""

CODEX_SAYS = {"models": [
    {"slug": "gpt-6-luna", "display_name": "GPT-6-Luna", "visibility": "list",
     "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}, {"effort": "max"}]},
    {"slug": "codex-auto-review", "display_name": "Codex Auto Review", "visibility": "hide",
     "supported_reasoning_levels": [{"effort": "low"}]},
]}

# A stand-in OpenCode: lists its models (or fails, with FAIL in the folder), else prints what it was given
FAKE_OPENCODE = textwrap.dedent('''
    import pathlib, sys
    here = pathlib.Path(__file__).parent
    if sys.argv[1:] == ["models", "--verbose"]:
        if (here / "FAIL").exists():
            sys.stderr.write("\\x1b[91mError: \\x1b[0mUnexpected error\\n\\nEBADARCH: posix_spawn git\\n")
            sys.exit(1)
        with open(here / "asked.txt", "a") as f:
            f.write("asked\\n")
        sys.stdout.write((here / "says.txt").read_text())
    else:
        print("ARGS", " ".join(sys.argv[1:]))
''')


def test_what_opencode_and_codex_list():
    oc = models.parse_opencode(OPENCODE_SAYS)
    assert [(m.id, m.name, m.efforts) for m in oc] == [
        ("opencode/big-pickle", "Big Pickle", []),
        ("anthropic/claude-opus-5-5", "Claude Opus 5.5", ["low", "high", "max"]),
        ("openrouter/no-details", "openrouter/no-details", []),  # without --verbose: just its name
    ]
    assert [m.id for m in models.parse_opencode("a/one\r\nb/two\n\n")] == ["a/one", "b/two"]
    cx = models.parse_codex(json.dumps(CODEX_SAYS))
    assert [(m.id, m.name, m.efforts) for m in cx] == [("gpt-6-luna", "GPT-6-Luna", ["low", "high", "max"])]  # not the hidden one


def test_how_the_cli_is_told(env):
    """A model or effort grove doesn't know is left out (a fixed list), or passed on (a CLI's catalog)."""
    s = config.load_settings()
    claude, codex, oc = s.agents["claude"], s.agents["codex"], s.agents["opencode"]
    assert claude.model_argv("opus") == ["--model", "opus"] and claude.model_argv("gpt-9") == []
    assert claude.effort_argv("max") == ["--effort", "max"] and claude.effort_argv("ultra") == [] and claude.effort_argv("") == []
    assert codex.effort_argv("xhigh") == ["-c", "model_reasoning_effort=xhigh"]
    assert oc.model_argv("anthropic/claude-opus-5-5") == ["--model", "anthropic/claude-opus-5-5"]
    assert oc.effort_argv("max") == ["--variant", "max"]
    assert s.agents["fake"].effort_argv("high") == []  # its config has no effort line


def _opencode(env):
    """An agent like OpenCode, whose models grove asks it for."""
    folder = env.root.parent / "oc"
    folder.mkdir()
    (folder / "oc.py").write_text(FAKE_OPENCODE)
    (folder / "says.txt").write_text(OPENCODE_SAYS)
    cmd = f"'{Path(sys.executable).as_posix()}' '{(folder / 'oc.py').as_posix()}'"
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text() + textwrap.dedent(f"""
        [agents.oc]
        label = "OC"
        interactive = "{cmd}"
        run = "{cmd} run {{prompt}}"
        catalog = "opencode"
        model = "--model {{model}}"
        effort = "--variant {{effort}}"
        """))
    return folder


def test_asking_the_cli_which_models_it_has(env):
    folder = _opencode(env)
    agent = config.load_settings().agents["oc"]
    kept = models.Catalogs()
    found, why = kept.get(agent)
    assert why == "" and [m.id for m in found] == ["opencode/big-pickle", "anthropic/claude-opus-5-5", "openrouter/no-details"]
    kept.get(agent)
    assert (folder / "asked.txt").read_text().count("asked") == 1  # kept a while: asked once
    kept.get(agent, refresh=True)
    assert (folder / "asked.txt").read_text().count("asked") == 2

    (folder / "FAIL").write_text("")
    found, why = models.Catalogs().get(agent)
    assert found == [] and why == "EBADARCH: posix_spawn git"  # its last line, without the colours
    assert models.efforts_for(agent, [], "") == []


def test_a_feature_runs_on_the_model_and_effort_you_picked(env, app):
    _opencode(env)
    c = Client(app)
    rid = c.get("state")["repo"]["id"]
    main = next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["main"])
    body = {"repo": rid, "wt": main["key"]}
    c.post("feature/agent", agent="oc", **body)
    listed = c.get("models", agent="oc")
    assert listed["efforts"] == [] and listed["error"] == ""
    assert [m["efforts"] for m in listed["models"]] == [[], ["low", "high", "max"], []]

    status, err = c.post("feature/effort", ok=False, effort="high", **body)  # its default model has none to pick
    assert status == 400
    status, err = c.post("feature/model", ok=False, model="acme/unknown", **body)
    assert status == 400 and "doesn't offer that model" in err["error"]
    c.post("feature/model", model="anthropic/claude-opus-5-5", **body)
    c.post("feature/effort", effort="max", **body)
    here = lambda: next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["main"])
    assert (here()["model"], here()["effort"]) == ("anthropic/claude-opus-5-5", "max")
    assert c.post("feature/model", model="opencode/big-pickle", **body) == {"effort_reset": True}  # it has no "max"
    assert (here()["model"], here()["effort"]) == ("opencode/big-pickle", "")

    c.post("feature/model", model="anthropic/claude-opus-5-5", **body)
    c.post("feature/effort", effort="high", **body)
    repo = git.find_repo(env.root)
    settings = config.load_settings()
    task = actions.add_task(repo, settings, Path(main["path"]), "prompt", "Fix it", start=False)
    runner.run(repo.root, Path(main["path"]))
    log = Store(repo.state_root).log_path(Path(main["path"]), task.id).read_text(encoding="utf-8")
    assert "▶ OC · anthropic/claude-opus-5-5 · high" in log
    assert "ARGS run Fix it --model anthropic/claude-opus-5-5 --variant high" in log
