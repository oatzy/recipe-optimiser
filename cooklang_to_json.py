#!/usr/bin/env -S uv run --script
#
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Convert a Cooklang recipe to the step JSON that recipe_optimise.py takes.

Dependencies between steps follow Cooklang proposal 0027 (intermediate products):
  - a step continues the previous step in its section, unless that step named a product
  - `-> name` at the end of a step (or `= Section -> name`) names what it makes
  - `@&name{}` uses a named product, or refers back to an earlier ingredient
Timing notation (an extension to Cooklang):
  - an explicit timer, `simmer ~{30%min}`, is hands-off
  - a timer in a block comment, `chop [- ~{5%min} -]`, is a hands-on estimate: it counts
    towards the duration but is hidden from the instruction (and from other Cooklang apps)
  - a step is hands_off when all its timers are
  - prep notes, `@onion{1}(chopped [- ~{4%min} -])`, become the only prepable steps
A step with no timer gets a null duration.
"""

import json
import math
import re
import sys
from fractions import Fraction
from argparse import ArgumentParser, FileType
from pathlib import Path

TOKEN = re.compile(
    r"(?P<sigil>[@#~])(?P<opt>\?)?(?P<mod>[&+])?(?!\s)"
    r"(?:(?P<long>[^@#~{}\n]*?)\{(?P<amount>[^}]*)\}(?:\((?P<prep>[^)]*)\))?"
    r"|(?P<word>[^\s@#~{}().,;:!?]+))"
)
TAIL = re.compile(r"\s->\s*(?!.*\s->)(?P<tail>.*)$", re.S)
SECTION = re.compile(r"^=+\s*(?P<name>.*?)(?:\s->\s*(?P<product>[^=]*?))?\s*=*\s*$")
MINUTES = {
    unit: factor
    for factor, units in ((60, "h hr hrs hour hours"), (1, "m min mins minute minutes"), (Fraction(1, 60), "s sec secs second seconds"))
    for unit in units.split()
}


def parse_products(tail: str) -> list[tuple[str, str]] | None:
    """`yolks + whites{2}` -> [(yolks, ''), (whites, '2')]; None if it isn't a valid tail."""
    out = []
    for part in re.split(r"\s\+\s", tail.replace("\n", " ")):
        m = re.fullmatch(r"\s*([^{}@#~&?\s][^{}@#~]*?)\s*(?:\{([^{}]*)\})?\s*", part)
        if not m:
            return None
        out.append((m[1], m[2] or ""))
    return out


def timer_minutes(amount: str) -> Fraction | None:
    qty, _, unit = amount.partition("%")
    qty = re.split(r"\s*[-–—]\s*", qty.strip().lstrip("="))[-1]  # upper bound of a range
    try:
        n = Fraction(qty)
    except (ValueError, ZeroDivisionError):
        return None
    factor = MINUTES.get(unit.strip().lower())
    return n * factor if factor else None


def render(m: re.Match) -> str:
    """Plain text for a token: ingredients and cookware by name, timers by amount."""
    if m["sigil"] == "~":
        return m["amount"].replace("%", " ").strip() if m["amount"] is not None else m["word"]
    name = m["word"] if m["word"] is not None else m["long"]
    return name.rsplit("/", 1)[-1]  # recipe reference @./sauces/Hollandaise{}


def strip_comments(text: str) -> str:
    """Drop comments, but keep the timers in block comments, as `[-~{5%min}-]`."""
    def keep(m):
        timers = " ".join(t[0] for t in TOKEN.finditer(m["body"]) if t["sigil"] == "~")
        if timers:
            return f"{m['pre'] or ''}[-{timers}-]{m['post'] or ''}"
        if m["pre"] is not None and m["post"] is not None:
            return ""  # a comment on its own line goes with its line, so it doesn't split a step
        return (m["pre"] or "") + (m["post"] or "")

    text = re.sub(r"(?P<pre>^[ \t]*)?\[-(?P<body>.*?)-\](?P<post>[ \t]*\n)?", keep, text, flags=re.S | re.M)
    text = re.sub(r"^[ \t]*--.*\n?", "", text, flags=re.M)
    return re.sub(r"^(?![ \t]*>>)(.*?)--.*", r"\1", text, flags=re.M)  # `>>` metadata may hold URLs with --


def timer(m: re.Match) -> tuple[Fraction | None, bool]:
    """(minutes, hands-off) for a timer token: explicit timers are hands-off, comment estimates hands-on."""
    in_comment = m.string.rfind("[-", 0, m.start()) > m.string.rfind("-]", 0, m.start())
    return (timer_minutes(m["amount"]) if m["amount"] is not None else None), not in_comment


def timing(timers: list[tuple[Fraction | None, bool]], what: str) -> tuple[int | None, bool]:
    """(duration, hands_off) from a step's (minutes, piped) timers."""
    minutes = [m for m, _ in timers]
    duration = max(1, math.ceil(sum(minutes))) if timers and None not in minutes else None
    off = [o for _, o in timers]
    if any(off) and not all(off):
        print(f"warning: {what!r} mixes a timer and an estimate, so is hands-on; split it", file=sys.stderr)
    return duration, bool(timers) and all(off)


def plain(text: str) -> str:
    return " ".join(re.sub(r"\s*\[-.*?-\]", "", text).split())


def read_blocks(text: str):
    """Yield ('meta', key, value), ('section', name, product) and ('step', text) in file order."""
    if m := re.match(r"---\n(.*?)\n---\n", text, re.S):
        # shortcut: reads only flat `key: value` front matter, use a YAML parser if lists are needed
        for k, v in re.findall(r"^(\w+):\s*(.+)$", m[1], re.M):
            yield "meta", k, v.strip()
        text = text[m.end() :]
    step: list[str] = []
    for line in strip_comments(text).splitlines() + [""]:
        s = line.strip()
        if s.startswith((">", "=")) or not s:
            if step:
                yield "step", "\n".join(step)
                step = []
            if s.startswith(">>"):
                k, _, v = s[2:].partition(":")
                yield "meta", k.strip(), v.strip()
            elif s.startswith("="):
                m = SECTION.match(s)
                yield "section", m["name"], m["product"] or None
            # `>` notes are skipped
        else:
            step.append(s.removesuffix("\\").rstrip())


def convert(text: str, default_name: str = "") -> dict:
    meta: dict[str, str] = {}
    steps: list[dict] = []
    prep: list[dict] = []
    products: dict[str, str] = {}  # product name -> id of the step that made it
    ingredient_line: dict[str, list] = {}  # ingredient name -> the line of steps it went into
    prev = None  # step the next one continues from (rule 9)
    line: list = []
    section_product = section_last = None

    def end_section():
        if section_product:
            if not section_last:
                raise ValueError(f"section product {section_product!r} has no steps")
            products[section_product.lower()] = section_last
            if line and line[-1] is not None:
                line.append(None)  # the line ends in a named product (rule 23)

    for kind, *block in read_blocks(text):
        if kind == "meta":
            meta[block[0]] = block[1]
            continue
        if kind == "section":
            end_section()
            section_product, section_last, prev = block[1], None, None
            continue

        body = block[0]
        named = None
        if t := TAIL.search(body):
            estimates = re.findall(r"\[-.*?-\]", t["tail"])  # keep estimates written after the tail
            if (named := parse_products(re.sub(r"\[-.*?-\]", "", t["tail"]))) is not None:
                body = " ".join([body[: t.start()], *estimates])
        sid = str(len(steps) + 1)
        parents = [prev] if prev else []
        if not prev:
            line = []
        line.append(sid)
        timers: list[tuple[Fraction | None, bool]] = []
        uses: list[tuple[str, str]] = []

        for m in TOKEN.finditer(body):
            name = (m["word"] if m["word"] is not None else m["long"]).strip()
            key = name.lower()
            if m["sigil"] == "~":
                timers.append(timer(m))
            elif m["sigil"] == "@" and m["mod"] == "&":
                if section_product and key == section_product.lower():  # rule 7
                    if not section_last:
                        raise ValueError(f"step {sid}: {name!r} used in its own section's first step")
                    parents.append(section_last)
                elif key in products:
                    parents.append(products[key])
                    uses.append((key, m["amount"] or ""))
                elif key in ingredient_line:  # rules 22-24
                    if ingredient_line[key][-1] is None:
                        raise ValueError(f"step {sid}: {name!r} already went into a named product")
                    if ingredient_line[key][-1] != sid:  # same line: already continues from it
                        parents.append(ingredient_line[key][-1])
                else:
                    raise ValueError(f"step {sid}: no product or earlier ingredient {name!r}")
            elif m["sigil"] == "@":
                ingredient_line[key] = line
                if m["prep"]:
                    pid = f"0{chr(ord('a') + len(prep))}"
                    what = f"{name}: {plain(m['prep'])}"
                    prep_timers = [timer(t) for t in TOKEN.finditer(m["prep"]) if t["sigil"] == "~"]
                    prep.append(step_dict(pid, what, *timing(prep_timers, what), True, []))
                    parents.append(pid)

        for key, amount in uses:  # rule 8: a product used whole passes its name on
            if not amount:
                if named:
                    products.pop(key, None)  # may already be used up by an earlier use in this step
                else:
                    products[key] = sid

        for pname, _ in named or []:
            products[pname.lower()] = sid
        if named:
            line.append(None)  # the line ends in a named product (rule 23)

        instruction = plain(TOKEN.sub(render, body))
        steps.append(step_dict(sid, instruction, *timing(timers, instruction), False, list(dict.fromkeys(parents))))
        prev = None if named else sid
        section_last = sid

    end_section()
    out = {"name": meta.get("title", default_name)}
    if "source" in meta:
        out["source"] = meta["source"]
    out["steps"] = prep + steps
    return out


def step_dict(sid, instruction, duration, hands_off, prepable, parents):
    return {
        "id": sid,
        "instruction": instruction,
        "duration": duration,
        "parents": parents,
        "hands_off": hands_off,
        "prepable": prepable,
    }


def main():
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("recipe", type=FileType("r"), help="a .cook file")
    args = parser.parse_args()
    name = Path(args.recipe.name).stem.replace("-", " ").replace("_", " ").title()
    try:
        recipe = convert(args.recipe.read(), name)
    except ValueError as e:
        sys.exit(f"error: {e}")
    json.dump(recipe, sys.stdout, indent=4, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
