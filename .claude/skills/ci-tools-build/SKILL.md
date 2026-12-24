---
name: "ci-tools-build"
description: "Use when planning, building or changing any CI Tools pyRevit button (Revit MEP Fabrication tools in repo ceyevee/revit.tools), from first question to merged PR and Revit test."
---

# Building or changing a CI Tools button

CI Tools is Chris's pyRevit extension for MEP Fabrication piping and plumbing. Repo: `ceyevee/revit.tools` (public; repo root IS the extension). Chris installs it with pyRevit and updates with pyRevit > Update. Read the repo's `CLAUDE.md` and `QUICKSTART.md` (one-page map: don't explore the repo beyond it unless needed), then `Shared/revit/lessons.md` and `Shared/revit/fab-config.md` in ceyevee/MASTER-KNOWLEDGE-BASE.

## 1. Understand before building (Chris's hard rule)
- Never write code until a plan is agreed AND Chris explicitly says go. Exception: tiny fixes (typo, label) and small debug fixes to an existing button skip the plan, not the checks or the push rules. Answers to questions are not a "go": confirm with a decision card ("Build it now?").
- Find what he's really trying to solve, then ask the 3 most important questions. Put the questions in ONE card or message, each with its own answer spot, and give your recommended pick for each.
- When he pitches an idea, critique it. Don't just agree. Example: he asked for a Yes/No box after each swap; the better answer was "go straight into click-the-next-valve, Esc stops" (fewer clicks).
- Research first: native Revit, Evolve, Ideate, pyRevit, existing CI Tools code, Autodesk forums, The Building Coder, pyRevitMEP and other GitHub extensions, and the Autodesk Product Help connector. Use web search for any API fact; check the version-correct API docs.
- For any tool that moves or connects parts: get a Snapshot before/after pair of Chris doing it by hand first. Don't guess Revit's behavior.
- Write the plan as a Claude Doc (what he asked, why, the plan, testing, decisions needed), then post a decision card to approve it.

## 2. Build
- Branch from main (`git fetch origin main && git checkout -b <topic> origin/main`). Never push to main. Once Chris approves a build, push it, open the PR and merge it when GitHub's checks are green (Chris, 2026-12-23).
- Before a risky change, keep a restore point: push a branch such as `<tool>-bNN-confirmed` (tag pushes and GitHub releases are blocked by the proxy). Keep only the latest confirmed one per tool plus the base branches; when a newer build is confirmed, retire the old branch into `docs/restore-points.md` (Chris, 2026-12-21). Rollback for Chris: `pyrevit extensions delete "CI Tools"`, then `pyrevit extend ui "CI Tools" https://github.com/ceyevee/revit.tools.git --branch=<branch>`.
- IronPython 2.7 (pyRevit 6.1.0): no f-strings, use `.format()`, `unicode()`. Revit 2023 through 2026 must all work: guard version differences (`ElementId.Value` 2024+ vs `IntegerValue` gone in 2026; `PaletteCount` vs `GroupCount`).
- Shared, testable logic goes in `lib/` (pure Python, no Revit/WPF imports) so the cloud checks can unit-test it. pyRevit puts `lib/` on every button's path.
- Keep button names short, one button per connector type with its own icon (`icon.png` 96x96), and a `bundle.yaml` tooltip (it overrides `__doc__`).
- Make the tool fast to use: click-in-model beats pick lists; Shift+click (`__shiftclick__`) for a power-user shortcut; Ctrl+click is `__forceddebugmode__`.
- Undo: TransactionGroup + Assimilate = one undo step; SubTransaction to try and roll back. Use plain `DB.Transaction` in a small context manager instead of `revit.Transaction`, which logs errors to the output window.
- Only copy parameters starting with "PMI" when replacing parts.
- Every new family gets Purge Unused IN THE FAMILY EDITOR before it is saved or loaded (Chris, 2026-12-23): `ci_family.purge_unused(doc, Change, keep)` on each nested family document and on the finished one, before its self-test so the tested family is the saved one. It makes at least two full passes in each family, because Autodesk misses things the first time (Chris, 2026-12-23), and its report names what Revit refuses. Test that nothing unused is left. Revit 2023 has no call for it: tell him to run Manage > Purge Unused in the family.
- In a family, lock both ends of every reference line or give them a plane that never moves: Revit ties a loose end to the nearest plane, also when that plane moves (P-trap 1.4).
- Reports: no file on a clean run. Save a report to `Documents\CI Tools Snapshots` only when something fails or is skipped, and name it in the final message.
- Give test hooks (`__ci_test__` dict) to anything with prompts, so the test button and the simulator can drive it.

## Windows and ribbon (the UI template, approved by Chris 2026-12-18)
- `lib/ci_ui.py` IS the template. Every window goes through it: `ui = ci_ui.UI(title, build=BUILD, dev=False)`, then `ui.message`, `ui.stop` (message, then the script ends), `ui.choice` (big option buttons with a hint line), `ui.pick` (searchable list), `ui.ask_text`, `ui.toast`, `ui.click_bar`, `ui.check_list` (the "Check These" window). Never call forms.alert/toast/ask_for_string/SelectFromList/CommandSwitchWindow or print(): `checks/check_ui.py` fails CI (a deliberate fallback line is marked `# plain-ok`).
- Look: white frame with a CI badge in the title bar, a colored icon (green done, amber needs a look, red error, blue info), bold first line, details below, build number in the gray footer. Ribbon blue #1F74C8 everywhere; Dev tools get orange #E07B24 (pass dev=True). Window titles in Title Case ("Check These").
- Toasts: only for errors or a connection left open (they stay until clicked), plus one summary toast at the end of a clean run. Never one toast per item: Chris found that too much.
- Click-in-model tools: `bar = ui.click_bar(prompt)` before the PickObject loop, `bar.update(count, last)` after each item, `bar.close()` in finally. Done on the bar brings Revit's window forward and presses Esc.
- Long jobs that keep Revit busy (more than about 10 seconds): `bar = ui.work_bar(text)`, `bar.step(text, percent)` at each stage, `bar.close()` in finally. Without it Chris couldn't tell whether the P-Trap Builder was running. It closes before the script ends, so it needs no persistent engine.
- Several answers in one window: `ui.form(head, fields, change)` (drop-downs and text boxes with a live line below; `change(values, key)` returns options/values/note/ok, and the button is off while ok is False). Keep that logic in a pure lib module, like `ci_renumber.Setup`. Click-mode bar wording: `ui.click_bar(prompt, verb=u"numbered")`.
- Problems at the end: `ui.check_list(head, rows, report=path)`. Rows are dicts with kind ('err'/'warn'), badge, title, detail and ids. A row click selects and zooms (ExternalEvent).
- List search matches the row name only (search_hints=True to also search the gray line), like the Swap Valve picker.
- A script that shows a toast, the bar or a check list sets `__persistentengine__ = True`.
- Every ci_ui call falls back to the plain pyRevit window if ours fails (reasons in ui.errors), so a window can't break a tool.
- Build number: every button's tooltip starts with "Build <number>.", so Chris can hover to check that an update arrived (his ask, 2026-12-22). It matches BUILD in script.py and goes up with every change to the button, also when only its lib/ code changed. `check_ribbon.py` enforces it, except for lib-only changes. Tooltips refresh with pyRevit > Reload.
- Ribbon: flat gray icon + one blue accent (Dev: orange), 96x96, short names; add every new button to its container's bundle.yaml layout. A NEW button inside a pulldown shows only after Chris fully restarts Revit: tell him.
- Dev tools that build a family (P-Trap Builder, Disposal Builder, Shower Builder) call `ci_famkit.press(...)`: it asks Build / Cancel first, works only in new documents, and ends with one message offering Open Report. Reuse `ci_famkit` for hinges, sliding parts, handles and connectors, and `ci_famparts` for diameters and sides that follow a parameter, solids in any direction and parts placed by labeled distances (it tries several ways and tests each on the spot).
- Same PR rule: a PR that adds or changes a window or ribbon item updates lib/ci_ui, Dev > UI Preview (for a new kind of window) and this section, and its description has a "UI" line saying what changed. Ask Chris before changing the look itself; show a mockup first.

## 3. Test before Chris sees it (see the ci-tools-sim-testing skill)
- Edit loop: `checks/run_all.sh --quick` (~1 s: every static check, all tests and sims on CPython, IronPython syntax). Never hand over on quick alone.
- Before the PR, the full `checks/run_all.sh` (~12 s, parallel) must pass: IronPython 2.7.12 compile, Revit API names for every version in `checks/revit-versions.txt`, undefined and unused names (pyflakes), the UI rule, XAML check (incl. control names and style keys used from code), lib unit tests (`test_ui.py` drives ci_ui with stand-in controls), simulator on IronPython and CPython. Cloud setup: the "revit.tools" environment's setup script preinstalls .NET 8 + pyflakes and the API lists; if dotnet is still missing, `apt-get install -y dotnet-sdk-8.0`.
- Keyboard/focus code: test with `checks/sim/fake_win32.py` (keys land on the foreground window). Search boxes: only text the row shows may match.
- Add simulator cases for every new behavior, and mutation-check them: break each feature on purpose and confirm its test fails.
- Model every part chain from Chris's latest real reports in the simulator, and reproduce any failure he saw before calling it fixed.

## 4. Hand off
- Open the PR with `gh api repos/ceyevee/revit.tools/pulls` (REST only), mirror any template, subscribe to PR activity, and fix CI until green.
- Paste the REVIT NOTES printed at the end of run_all (restart Revit / Reload / Update only) into the PR's Revit test section and the handoff.
- Tell Chris in plain words: what changed, that the sim passed, and the exact Revit round: pyRevit > Update, the test button to click (quick mode), and a short hands-on checklist for what tests can't click (WPF windows, PickObject loops). Ask him to send the report files.
- Minimize round trips: one Update and one Revit run per release.
- Record in ceyevee/MASTER-KNOWLEDGE-BASE (`Shared/Revit.md`, or `Shared/revit/` for lasting facts): what was decided, PR number, what is still unverified in Revit.
