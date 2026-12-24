---
name: verify
description: Check RunHarness end to end before calling work done. Opens every page in a real browser at phone and desktop size and runs the acceptance scenarios. Use after any change to the interface, views, API or coaching flow, and when asked to check, recheck, or look for overflow or layout problems.
---

# Verify

1. **Look at every page.** Uses demo data on a free port, so a running RunHarness is not touched.

   ```sh
   uv run --with playwright python .claude/skills/verify/check.py
   ```

   It fails on sideways scrolling, clipped or overflowing text, console errors and failed requests, at 390 px and 1440 px.
   It uses installed Chrome. Without it, run `uv run --with playwright playwright install chromium` once.

2. **Open the screenshots** of the pages you changed, both sizes. The script can't judge overlap, crowding, contrast or whether the
   main action is clear. You can.

3. **Use what you changed.** The script opens pages but presses nothing. Start `uv run runharness --demo --no-browser --port 8799`
   and go through the changed flow as a runner would. Stop it afterwards.

4. **Run the scenarios:** `uv run pytest tests/test_scenarios.py -q`. After a change in `planner.py` or `rules.py`, also run the sweep.

Fix the cause and run the failed step again. Never loosen `check.py` to get a pass, unless the finding is wrong: then say why.

**Report:** what passed, what you fixed, the screenshots of changed pages, and what was tested only with fakes. If a step didn't run, say so.

A new page goes into `PAGES` in `check.py`.
