import pytest

from cooklang_to_json import convert, timer_minutes

RECIPE = """---
title: Test pie
source: https://example.com/pie
---
-- a comment
= Filling -> filling
Fry @onion{1}(finely chopped) in @butter{30%g} [- block -] for ~{5-7%minutes}.

Add @mince{500%g} and simmer ~{1/2%hour}.

= Mash
Boil @potatoes{1%kg} in a #large pot{} ~{20%min}. -> potatoes

Mash @&potatoes{} with @&butter{10%g}.
-> mash

> a note, skipped
= Assemble
Top @&filling with @&mash{}, \\
then bake ~{25%minutes}.

Heat 60 -> 80 °C, then strain. -> custard
"""


def test_convert():
    r = convert(RECIPE, "fallback")
    assert r["name"] == "Test pie"
    assert r["source"] == "https://example.com/pie"
    got = {s["id"]: (s["instruction"], s["duration"], s["parents"]) for s in r["steps"]}
    assert got == {
        "0a": ("onion: finely chopped", None, []),
        "1": ("Fry onion in butter for 5-7 minutes.", 7, ["0a"]),
        "2": ("Add mince and simmer 1/2 hour.", 30, ["1"]),
        "3": ("Boil potatoes in a large pot 20 min.", 20, []),  # tail stripped
        "4": ("Mash potatoes with butter.", None, ["3", "2"]),  # butter's line ends at 2
        "5": ("Top filling with mash, then bake 25 minutes.", 25, ["2", "4"]),
        "6": ("Heat 60 -> 80 °C, then strain.", None, ["5"]),  # only the last arrow starts the tail
    }
    assert all(s["hands_off"] is None and s["prepable"] is None for s in r["steps"])


def test_product_passes_on_when_used_whole():
    r = convert("Make @flour{} dough. -> dough\n\nKnead @&dough{}.\n\n= Bake\nBake @&dough{}.\n")
    assert r["steps"][2]["parents"] == ["2"]


@pytest.mark.parametrize(
    "text, error",
    [
        ("Use @&stock{}.", "no product or earlier ingredient"),
        ("Mix @flour{}. -> dough\n\nAdd @&flour{}.", "already went into"),
        ("= Dough -> dough\nKnead @&dough{}.", "first step"),
    ],
)
def test_errors(text, error):
    with pytest.raises(ValueError, match=error):
        convert(text)


@pytest.mark.parametrize(
    "amount, minutes",
    [("10%minutes", 10), ("1%h", 60), ("90%sec", 1.5), ("1 - 2 % hours", 120), ("5", None), ("x%min", None)],
)
def test_timer_minutes(amount, minutes):
    assert timer_minutes(amount) == minutes
