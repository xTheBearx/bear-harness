"""Website settings, browser discovery and diagnostic log handling."""

import contextlib
import os
import sys

import pytest

from bear_harness.driver import (
    EXTENSION,
    BrowserError,
    find_extension,
    refuse_if_blocked,
)
from bear_harness.sites import Site, SiteError, load_site, site_names
from bear_harness.ui import clean


def test_clean_reveals_hidden_characters():
    assert clean("rm\r\x1b[2Kls\u202e") == "rm<U+000D><U+001B>[2Kls<U+202E>"


def test_sites_round_trip_and_override():
    site = Site(
        name="w", url="https://ai.example/", input='a[b="c\\"é"]', reply="x"
    )
    path = site.save()
    assert load_site("w") == site
    path.with_name("duck.toml").write_text("max_chars = 9000\n")
    assert (
        load_site("duck").max_chars == 9000
        and load_site("duck").submit == "manual"
    )
    assert site_names() == ["duck", "w"]
    for bad in ("../w", "nope"):
        with pytest.raises(SiteError):
            load_site(bad)
    with pytest.raises(SiteError):
        Site(name="w", url="http://ai.example/", input="a", reply="b")


def test_old_window_setting(tmp_path):
    folder = tmp_path / "home" / "sites"
    folder.mkdir(parents=True)
    (folder / "old.toml").write_text(
        'url = "https://a.example"\nwindow = true\n'
    )
    assert load_site("old").open_in == "edge"
    (folder / "old.toml").write_text(
        'url = "https://a.example"\nwindow = false\n'
    )
    assert load_site("old").open_in == "app"


def test_company_policy_is_explained(monkeypatch):
    class Winreg:
        HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER = 1, 2
        value = 0

        @staticmethod
        def OpenKey(root, key):
            assert key == r"SOFTWARE\Policies\Microsoft\Edge"
            if root == 1:
                raise FileNotFoundError
            return contextlib.nullcontext()

        @staticmethod
        def QueryValueEx(_key, name):
            assert name == "RemoteDebuggingAllowed"
            return Winreg.value, 4

    monkeypatch.setitem(sys.modules, "winreg", Winreg)
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(
        BrowserError, match="turned off remote debugging.*Copy and paste"
    ):
        refuse_if_blocked("C:/Edge/msedge.exe")
    Winreg.value = 1
    refuse_if_blocked("C:/Edge/msedge.exe")


def test_extension_is_found_in_the_profile_used_last(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LocalAppData", str(tmp_path))
    data = tmp_path / "Microsoft/Edge/User Data"
    assert find_extension("edge") == ""
    for age, name in enumerate(("Default", "Profile 1")):
        (data / name / "Extensions" / EXTENSION).mkdir(parents=True)
        (data / name / "Preferences").touch()
        os.utime(data / name / "Preferences", (age, age))
    assert find_extension("edge") == "Profile 1"


def test_a_saved_place_gets_places_found_since():
    site = load_site("duck")
    places, site.reply = site.reply, "div[data-activeresponse]"
    site.save()
    assert "second-opinion" in places and load_site("duck").reply == places
    site.reply = "main article"
    site.save()
    assert load_site("duck").reply == "main article"


def test_debug_log_is_tidy():
    from bear_harness.record import Log

    log = Log()
    log.project = "/work/secret plans"
    log.note(
        "x",
        "in /work/secret plans/a.py at "
        "https://user@host.example/chat/12?t=1, a.b@c.example",
    )
    log.note("x", "same")
    log.note("x", "same", "")
    log.note("x", "same", "words")
    log.website("sid=" + "a1" * 20)
    text = log.text()
    assert (
        "in <project>/a.py at https://" in text
        and "secret" not in text
        and "12?" not in text
    )
    assert "a.b@" not in text and "same  (x2)" in text and "words" not in text
    assert "a1a1" not in text and "| words" in log.text(private=True)
    for i in range(400):
        log.website(f"noise {i}")
    assert "same" in log.text() and "noise 1\n" not in log.text()
    log.clear()
    assert log.text() == ""


def test_error_summary_omits_source_code():
    from bear_harness.record import first_sentence

    error = (
        "@@old occurs 0 times in a.py; it must occur once.\nThe closest part "
        "is:\nx = 1"
    )
    assert first_sentence(error) == "@@old occurs 0 times in a.py;"
