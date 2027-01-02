"""Who decides for whom, and what never reaches a lead."""

import pytest

from bear_harness.approvals import kind_of_command, kind_of_edit
from bear_harness.hierarchy import Always, Place, Rights, Tree, right_for
from bear_harness.sites import home

NONE = Rights(edits=False, commands=False)


def tree(**changes):
    """boss leads planner, which leads builder. helper leads nobody."""
    places = {
        "boss": Place(),
        "planner": Place(lead="boss"),
        "builder": Place(lead="planner"),
        "helper": Place(),
    }
    return Tree(places | changes)


def decider(t, name="builder", right="edits", away=()):
    return t.decider(name, right, lambda who: who not in away)


def test_nearest_lead_with_the_right_decides():
    assert decider(tree()) == "planner"
    assert decider(tree(planner=Place("boss", rights=NONE))) == "boss"
    assert decider(tree(), "boss") == ""
    assert decider(tree(), "helper") == ""
    assert decider(tree(), right="") == ""


def test_a_lead_never_decides_its_own_requests():
    t = tree()
    assert decider(t, "planner") == "boss"
    for lead in ("planner", "builder"):  # damaged settings
        t = tree(planner=Place(lead))
        assert decider(t, "planner") == ""


@pytest.mark.parametrize("right", ["edits", "commands"])
def test_a_circle_leaves_all_to_the_user(right):
    t = tree(boss=Place("builder"))
    for name in ("boss", "planner", "builder"):
        assert decider(t, name, right) == ""


def test_who_stands_in():
    t = tree(planner=Place("boss", "helper"))
    assert decider(t, away=["planner"]) == "helper"
    assert decider(t, away=["planner", "helper"]) == ""
    # Without a stand-in it is the user, not the next lead up.
    assert decider(tree(), away=["planner"]) == ""
    # It cannot be the one who asks, nor one that it leads.
    assert decider(tree(planner=Place("", "builder")), away=["planner"]) == ""
    t = tree(planner=Place("", "helper"), helper=Place("builder"))
    assert decider(t, away=["planner"]) == ""


def test_website_leads_get_commands_only_when_told():
    site = Place("boss", website=True)
    assert decider(tree(planner=site), right="commands") == "boss"
    assert decider(tree(planner=site)) == "planner"
    told = Place("", website=True, rights=Rights(commands=True))
    assert decider(tree(planner=told), right="commands") == "planner"
    t = tree(planner=Place("", "helper"), helper=Place(website=True))
    assert decider(t, right="commands", away=["planner"]) == ""
    assert decider(t, right="edits", away=["planner"]) == "helper"


def test_circles_are_seen_before_they_are_made():
    t = tree()
    assert t.circle("boss", "builder") and t.circle("boss", "boss")
    assert not t.circle("helper", "builder")
    assert t.below("boss") == ["planner", "builder"]
    assert t.led_by("boss") == ["planner"]


def test_rights_are_true_or_false_and_nothing_else():
    for wrong in ({"edits": "yes"}, {"start": 1}, {"steer": None}):
        with pytest.raises(ValueError):
            Rights(**wrong)


def test_what_always_goes_to_the_user():
    for kind in ("git", "secret", "outside"):
        assert right_for(kind, Always()) == ""
        assert right_for(kind, Always(**{kind: False})) == "commands"
    every = Always(False, False, False)
    assert right_for("user", every) == right_for("new", every) == ""
    assert right_for("edit", Always()) == "edits"


@pytest.mark.parametrize(
    "command",
    [
        "make test",
        "pytest -q tests/test_uart.py",
        "npm test",
        "cargo build --release",
        "git status && git diff rtl/a.vhd",
        "cd rtl && ghdl -a uart.vhd > build.log 2>/dev/null",
        'grep -n "baud rate" rtl/a.vhd',
        "python scripts/check.py --all",
    ],
)
def test_plain_commands_are_for_the_lead(command, tmp_path):
    assert kind_of_command(command, tmp_path) == "command"


@pytest.mark.parametrize(
    "kind, commands",
    [
        (
            "git",
            [
                "git push",
                "make && git push origin main",
                "git -c core.pager=x status",
                "GIT push",
                "/usr/bin/git commit -am x",
                "git",
                "git st",
                "git diff --output=rtl/a.vhd",
                "xargs git push",
                "git-receive-pack .",
                "git status;git reset --hard",
                "git branch -D main",
                "cp a.sh .git/hooks/pre-commit",
            ],
        ),
        (
            "secret",
            [
                "cat .env",
                "type .env.local",
                "cat keys/id_rsa",
                "cp server.pem a.txt",
                "cat .e*",
                "cat ./.en?",
                "printenv",
                "env",
            ],
        ),
        (
            "outside",
            [
                "curl http://example.com/x",
                "ls https://example.com",
                "cat ../other/a.txt",
                "cd .. && ls",
                "rm -r /etc/thing",
                "ls ~",
                "cp a.txt ~/b",
                "echo x >/tmp/y",
                "tool --out=/etc/x",
                "pip install thing",
                "npm publish",
                "sudo make install",
                "ssh host",
                "rm -rf /",
                "python -m http.server",
            ],
        ),
        (
            "user",
            [
                "g''it push",
                'g"i"t push',
                "$(echo git) push",
                "G=git; $G push",
                "`echo git` push",
                "eval x",
                "echo Z2l0 | base64 -d | sh",
                "python -c 'import os'",
                "python3.12 -Bc 'x'",
                "node -e 'x'",
                "bash -lc 'x'",
                "cat run.txt | sh",
                "sh <<E\nx\nE",
                "gi\\t push",
                "make \u202etset",
                "make\u200b test",
                "make\x1b[2K",
                "cat home/rules.json",
            ],
        ),
    ],
)
def test_commands_that_are_not(kind, commands, tmp_path, monkeypatch):
    monkeypatch.setenv("BEAR_HARNESS_HOME", str(tmp_path / "home"))
    for command in commands:
        assert kind_of_command(command, tmp_path) == kind, command


def test_edits(tmp_path):
    def kind(name, text="x"):
        rel = (tmp_path / name).relative_to(tmp_path)
        return kind_of_edit(tmp_path / name, rel, text)

    assert kind("rtl/a.vhd", "a\r\n\tb") == "edit"
    assert kind(".env") == kind("keys/id_rsa") == "secret"
    assert kind("a.py", "if x: \u202e return") == "user"
    # A project that holds the settings of Bear Harness cannot change them.
    name = (home() / "agents.json").relative_to(tmp_path)
    assert kind(name) == "user"
