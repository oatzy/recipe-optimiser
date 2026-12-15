# recipe-optimiser

Given a recipe with steps that run in parallel, find the 'optimal' sequence of operations.

An ordering is considered optimal if

1. No steps conflict, requiring multiple 'hands-on' actions at once
2. Steps are completed as close to 'on time' as possible; nothing is at rusk of burning or going cold
3. The total cooking time is minimised, subject to (1) and (2)


## Usage

Convert a recipe to JSON with the Claude Code skill `/parse-recipe <recipe.txt>`, then run `uv run recipe_optimise.py <recipe>.json`.

Or convert a [Cooklang](https://cooklang.org/docs/spec/) recipe with `uv run cooklang_to_json.py <recipe>.cook > <recipe>.json`. Step dependencies follow the [intermediate products proposal](https://github.com/cooklang/spec/blob/proposal/0027-intermediate-products/proposals/0027-intermediate-products.md): a step continues from the one before it in its section unless that one ends `-> name`, and `@&name{}` uses a named product. Explicit timers (`simmer ~{30%min}`) are taken as hands-off. For untimed work, put an estimate in a comment, `chop [- ~{5%min} -]`: it counts towards the duration as hands-on time, and other Cooklang apps hide it. Prep notes (`@onion{1}(chopped [- ~{4%min} -])`) become the only prepable steps. A step with no timer comes out with a `null` duration, so fill it in before running the optimiser.

Add `--solver` to find the best possible plan with the OR-Tools constraint solver instead of the faster heuristic. Choose what counts as best with `--goal`:

- `waiting` (default): least time ingredients sit waiting, then shortest total time
- `total`: shortest total time, then least waiting
- `both`: least waiting plus total time, counted minute for minute

Run the tests with `uv run --with pytest --with networkx --with ortools pytest`.
