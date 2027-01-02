"""Saved agents, their names and the setting for who presses send."""

import json

import pytest
from PySide6.QtWidgets import QApplication

from bear_harness.agent_steps import site_name
from bear_harness.send_switch import SendSwitch, send_note
from bear_harness.sites import Site, load_site, site_names
from bear_harness.team import (
    AgentProfile,
    free_name,
    load_team,
    name_problem,
    save_team,
    team_file,
)


def test_team_is_kept_between_starts():
    assert load_team() == ([], "")
    team = [AgentProfile("reader", "duck", "Reads “the” specification", True)]
    save_team(team)
    assert load_team() == (team, "")
    assert "kept" not in team_file().read_text(encoding="utf-8")


@pytest.mark.parametrize("text", ["{bad", "[]", '{"agents": [{"name": "a"}]}'])
def test_unreadable_team_is_put_aside_and_not_lost(text):
    team_file().parent.mkdir(parents=True, exist_ok=True)
    team_file().write_text(text)
    team, problem = load_team()
    aside = team_file().with_name("agents-unreadable.json")
    assert team == [] and str(aside) in problem
    save_team([AgentProfile("new", kept=True)])
    assert aside.read_text() == text
    assert json.loads(team_file().read_text())["agents"][0]["name"] == "new"


def test_names_can_be_told_apart():
    assert name_problem("reader-2", {"reader"}) == ""
    for name in ("", "two words", "a" * 25, "-x", "Reader", "@x"):
        assert name_problem(name, {"reader"}), name
    assert free_name("duck", {"duck", "Duck-2"}) == "duck-3"


def test_only_an_agent_with_a_task_is_told_of_it():
    agent = AgentProfile("reader", "duck", "Reads.", kept=True)
    assert '"reader"' in agent.role and agent.role.endswith("Reads.")
    assert AgentProfile("reader", "duck", "Reads.").role == ""
    assert AgentProfile("reader", "duck", kept=True).role == ""


def test_website_gets_a_name_from_its_address():
    assert site_name("https://www.chat.example.com/new") == "chat-example-com"
    assert site_name("http://localhost:8080") == "localhost-8080"
    Site(name="chat-example-com", url="https://chat.example.com").save()
    assert site_name("https://chat.example.com") == "chat-example-com-2"


def test_user_presses_send_unless_they_chose_otherwise():
    app = QApplication.instance() or QApplication([])
    assert all(load_site(name).submit == "manual" for name in site_names())
    site = Site(name="work", url="https://ai.example")
    assert site.submit == "manual"
    switch, heard = SendSwitch(), []
    switch.chosen.connect(heard.append)
    assert switch.submit == "manual" and not switch.isEnabled()
    site.submit = "auto"
    switch.show_site(site)
    assert switch.submit == "auto" and switch.isEnabled() and heard == []
    switch.setCurrentText("You")
    assert heard == ["manual"]
    site.open_in = "copy"
    switch.show_site(site)
    assert app and not switch.isEnabled()


def test_note_near_the_switch_speaks_of_the_terms():
    site = Site(name="work", url="https://ai.example")
    for submit in ("manual", "auto"):
        assert "terms restrict automated use" in send_note(site, submit)
    assert "prohibit" in send_note(load_site("duck"), "auto")
