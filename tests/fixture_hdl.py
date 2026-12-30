"""Project and scripted chat fixtures shared by the HDL tests."""

import json

from conftest import FakeUI
from test_units import FakeChat, NoMcp

from bear_harness.agent import Agent
from bear_harness.hdl import (
    HdlSettings,
)


def calls(hcomp, command):
    said = (hcomp.parent / "calls.txt").read_text().splitlines()
    return [c for c in map(json.loads, said) if c[0] == command]


def write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


def edit(name, old, new):
    return (
        f'@@tool edit_file\n{{"path": "{name}"}}\n'
        f"@@old\n{old}\n@@new\n{new}\n@@end\n"
    )


async def ask(project, hcomp, replies, answers=("always",)):
    settings = (
        hcomp if isinstance(hcomp, HdlSettings) else HdlSettings(str(hcomp))
    )
    chat, ui = FakeChat([*replies, "Done."]), FakeUI(answers)
    agent = Agent(chat, NoMcp(), project, ui, settings)
    await agent.turn("Do it")
    return chat.sent[1:], ui


BENCH = """entity tb is
  generic (WIDTH : integer := 8);
end entity;
architecture a of tb is
begin
  process begin
    wait until done = '1';
    assert q = 1 report "q is wrong" severity error;
    wait;
  end process;
end architecture;
"""
