"""Each screen's guide shows its screenshot (requirements S12.7.4, S12.7.6): `make-screenshots
--check` fails a screen's guide that shows none, a dialog's guide and the parts of other guides
aside, and the screens the generated mockup doesn't draw yet; one of those that shows a
picture is taken off that list."""

import importlib.util
from pathlib import Path

SHOTS = Path(__file__).resolve().parents[2] / "ui" / "mockup" / "screenshots.py"
spec = importlib.util.spec_from_file_location("mockup_screenshots", SHOTS)
shots = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shots)


def test_every_screens_guide_shows_its_screenshot():
    assert shots.unpictured() == []


def test_a_screens_guide_with_no_picture_fails_and_parts_and_dialogs_do_not(tmp_path, monkeypatch):
    guides = tmp_path / "guides"
    guides.mkdir()
    pages = {
        "budgets-compare": "# Compare\n\nThe budget beside another.\n\n## Range\n",
        "budgets-month": "# Month\n\n![Budgets](shots/budgets-month.png)\n",
        "dialog-move": "# Move Money\n\nA move.\n",
        "account-checking": "@@ overview\n\n> A checking account.\n",
        "prices-tiingo": "# Tiingo\n\nA source.\n",
        "terms": "# Terms\n",
        "signin": "# Sign In\n\n![Sign in](shots/signin.png)\n",
        "welcome": "# Welcome\n\nThe first run.\n",
    }
    for key, text in pages.items():
        (guides / f"{key}.md").write_text(text)
    monkeypatch.setattr(shots, "UI", tmp_path)
    assert set(shots.screen_guides()) == {"budgets-compare", "budgets-month", "signin", "welcome"}
    assert shots.unpictured() == [
        "the budgets-compare guide shows no screenshot of its screen",
        "the signin guide shows a screenshot: take it off UNDRAWN",
    ]
