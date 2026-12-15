import json
from pathlib import Path

import pytest

from cooklang_to_json import convert, timer_minutes

RECIPE = """---
title: Test pie
source: https://example.com/pie
---
-- a comment
= Filling -> filling
Fry @onion{1}(finely chopped [- ~{5%min} -]) in @butter{30%g} [- block -] for ~{5-7%minutes}.

Add @mince{500%g} and simmer ~{1/2%hour}.

= Mash
Boil @potatoes{1%kg} in a #large pot{} ~{20%min}. -> potatoes

Mash @&potatoes{} with @+butter{10%g}.
-> mash

> a note, skipped
= Assemble
Top @&filling with @&mash{}, \\
then bake ~{25%minutes}.

Heat 60 -> 80 °C [- ~{5%min}
 -], then strain. -> custard
"""


def test_convert():
    r = convert(RECIPE, "fallback")
    assert r["name"] == "Test pie"
    assert r["source"] == "https://example.com/pie"
    got = {s["id"]: (s["instruction"], s["duration"], s["parents"], s["hands_off"], s["prepable"]) for s in r["steps"]}
    assert got == {
        "0a": ("onion: finely chopped", 5, [], False, True),
        "1": ("Fry onion in butter for 5-7 minutes.", 7, ["0a"], True, False),
        "2": ("Add mince and simmer 1/2 hour.", 30, ["1"], True, False),
        "3": ("Boil potatoes in a large pot 20 min.", 20, [], True, False),  # tail stripped
        "4": ("Mash potatoes with butter.", None, ["3"], False, False),
        "5": ("Top filling with mash, then bake 25 minutes.", 25, ["2", "4"], True, False),
        "6": ("Heat 60 -> 80 °C, then strain.", 5, ["5"], False, False),  # only the last arrow starts the tail
    }


def test_product_passes_on_when_used_whole():
    r = convert("Make @flour{} dough. -> dough\n\nKnead @&dough{}.\n\n= Bake\nBake @&dough{}.\n")
    assert r["steps"][2]["parents"] == ["2"]


@pytest.mark.parametrize(
    "text, error",
    [
        ("Use @&stock{}.", "no product or earlier ingredient"),
        ("Mix @flour{}. -> dough\n\nAdd @&flour{}.", "already went into"),
        ("= Dough -> dough\nKnead @&dough{}.", "first step"),
        ("= Mash -> mash\nBoil @potatoes{1}.\n\nMash it.\n\n= Serve\nServe @&potatoes.", "already went into"),
    ],
)
def test_errors(text, error):
    with pytest.raises(ValueError, match=error):
        convert(text)


@pytest.mark.parametrize(
    "amount, minutes",
    [("10%minutes", 10), ("1%h", 60), ("90%sec", 1.5), ("1 - 2 % hours", 120), ("5", None), ("x%min", None), ("500%ms", None), ("4.15%h", 249)],
)
def test_timer_minutes(amount, minutes):
    assert timer_minutes(amount) == minutes


def test_mixed_timers_warn(capsys):
    step = convert("Stir [- ~{2%min} -], then simmer ~{20%min}.")["steps"][0]
    assert (step["duration"], step["hands_off"]) == (22, False)
    assert "split it" in capsys.readouterr().err


def test_bangers_and_mash_matches_hand_made_json():
    here = Path(__file__).parent / "recipes"
    got = convert((here / "bangers-and-mash.cook").read_text())["steps"]
    want = {s["id"]: s for s in json.loads((here / "bangers-and-mash.json").read_text())["steps"]}
    ids = dict(zip(["0a", "1", "2", "3", "4", "5", "6", "7", "8"], ["m1a", "b1", "b2", "b3", "m1b", "m1c", "m2", "m3", "s"]))
    for s in got:
        w = want[ids[s["id"]]]
        assert (s["duration"], s["hands_off"], s["prepable"]) == (w["duration"], w["hands_off"], w["prepable"]), s["id"]
        assert {ids[p] for p in s["parents"]} == set(w["parents"]), s["id"]
    assert len(got) == len(want)


def test_whole_line_comments_do_not_split_steps():
    text = "Fry the @onion.\n-- careful here\n[- a note -]\nThen stir.\n\n[- own paragraph -]\n\nServe."
    assert [s["instruction"] for s in convert(text)["steps"]] == ["Fry the onion. Then stir.", "Serve."]


def test_metadata_url_keeps_double_dash():
    assert convert(">> source: https://ex.com/a--b\n\nCook.")["source"] == "https://ex.com/a--b"


def test_tail_with_estimate_after_it():
    step = convert("Fry @onion -> onions [- ~{5%min} -]\n\nAdd @&onions{}.")["steps"][0]
    assert (step["instruction"], step["duration"]) == ("Fry onion", 5)


def test_tail_with_ingredient_is_text():
    step = convert("Heat oven -> then add @flour.")["steps"][0]
    assert step["instruction"] == "Heat oven -> then add flour."


def test_product_used_whole_twice_then_renamed():
    steps = convert("Make sauce @x. -> sauce\n\nMix @&sauce{} and more @&sauce{} -> b\n\nServe @&b{}.")["steps"]
    assert steps[2]["parents"] == ["2"]


def test_refer_back_to_ingredient():
    steps = convert("Melt @butter{100%g}.\n\n= Sauce\nWhisk @&butter{}.")["steps"]
    assert steps[1]["parents"] == ["1"]
