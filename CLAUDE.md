# CI Tools: notes for Claude

pyRevit extension ("CI Tools" ribbon tab) for MEP Fabrication piping and plumbing work in Revit.
The repo root IS the extension folder: pyRevit clones it into
`%APPDATA%\pyRevit\Extensions\CI Tools.extension`. Only `CI Tools.tab/` and `lib/` load in Revit (pyRevit puts `lib/` on the path of every button).

## Owner and rules (Chris)
- Plan first. Don't build or change tools until a plan is agreed and Chris says go. Small debug fixes to an existing button are fine.
- Test before handing over: `checks/run_all.sh` must pass, and say what still needs a check in Revit.
- Chris's work PC: no new software (no GitHub Desktop, no Claude app). Only pyRevit and a browser.
- Explain changes in plain language. When something needs a Revit test, say exactly what to click and what to expect.
- One button per connector type, each with its own icon. Short button names.

## Revit and engine
- Must work on Revit 2023 through the newest Chris uses (now 2026). Versions live in `checks/revit-versions.txt`.
- Scripts run in pyRevit's IronPython 2.7: no f-strings, use `unicode()`, `.format()`.
- Version differences must be guarded. Example: `ElementId.Value` (2024+) vs `IntegerValue` (removed in 2026).
- `FabricationPartJustification` is in `DB.Fabrication`, not `DB`.

## Fabrication facts
- Pipes are MEP Fabrication Pipework (`FabricationPart`). Valves are mostly fabrication parts, sometimes .rfa families. Detect both.
- The fab config is on a read-only company drive. Fix problems in code, not content.
- `eM_Service Type` values: Joint, Coupling (Victaulic grooved), Pipework (pipes AND adapters/nipples), Valve.
  It is EMPTY on parts a script just placed, so fall back to `config.GetServiceTypeName(part.ServiceType)`.
- Place parts by size with `FabricationPart.Create(doc, button, d, d, level)`. The condition overload uses the
  condition's default size, which may not match the pipe.
- When swapping valves, copy ONLY parameters whose names start with "PMI".
- Connect like Evolve Connect Elements: move the fixed chain while still attached, then connect. Ids change after connects, so re-find parts by walking connectors.
- Not automatable: Edit Part dialog, the active palette service, calling Evolve tools.

## Layout
- `CI Tools.tab/<Panel>.panel/<Button>.pushbutton/script.py` (+ `bundle.yaml`, `icon.png` 96x96).
- Ribbon (cleanup 2026-12-18, Chris picked layout A): panels Connector (Grooved, Weld), Navigation (Zoom Selection),
  Piping (Swap Valve), Select (Assemblies, Neighbors), Dev (one `Dev.pulldown`: Swap Valve Test, Inventory, Snapshot, UI Preview).
  The tab's `bundle.yaml` layout sets panel order and the pulldown's sets its order. A layout HIDES any child it
  doesn't list: add every new panel/button to the layout of its container. `checks/check_ribbon.py` enforces this,
  plus a title and a 96x96 icon on every button. Dev tools go in the Dev pulldown, never on a work panel.
- Icons: flat pyRevit style, gray #3a3f45 line art + one blue #1f74c8 accent; dev tools use orange #e07b24 (green
  check for tests). Source SVGs in `assets/icons/icon-source.html`; render with `node assets/icons/render_icons.js <out>`
  (96x96 transparent PNGs; ids map: assy=Assemblies, neigh=Neighbors, inv=Inventory, snap=Snapshot,
  test=Swap Valve Test, uiprev=UI Preview), then copy each to its button's icon.png.
- `archive/`: retired buttons (Pin Ends, Place Valve, Finish Swap) + README with reusable functions. Not loaded by
  pyRevit. Never delete a tool: move it here. Check archive/ and lib/ before building anything new.
- `checks/`: cloud checks. `PyCheck` (C#) compiles scripts with IronPython 2.7.12 and dumps Revit API names
  from the Nice3point reference packages. `check_api.py` checks every `DB.X.Y` against each Revit version.
- `checks/sim/`: a small fab simulator (fake pyrevit + Revit API) that runs the Swap Valve Test button end to end.
  It is NOT Revit: it catches script errors and logic slips. run_all.sh runs it on IronPython 2.7.12 (via
  `PyCheck run`, with the real .NET System namespace, like pyRevit) and on CPython 3 (`checks/sim/cpython`
  holds a fake System module for that). Real results come from Chris running the button.
- Before any handoff to Chris: model every part chain from his latest real reports in `checks/sim/fabsim.py`
  (RULES, valves, reducers) and confirm the simulator reproduces any failure he saw. Each round trip costs him
  a pyRevit Update plus a Revit run, so catch test-side bugs here.
- `CI Tools.tab/Dev.panel/Dev.pulldown/Swap Valve Test` (finds Swap Valve by walking up to the .tab folder): click = quick (one case per service plus plug, rotation and batch,
  about 10), Shift+click = every case. Saves its part picks to `Documents\CI Tools Snapshots\SwapValveTest plan.json` and reuses them. builds pipe-valve-pipe runs, drives the real Swap Valve script
  through its `__ci_test__` hooks, checks results, rolls everything back, writes a report.
- `lib/ci_valvepicker.py`: Swap Valve's valve-list logic (recent valves, same-system filter, search). Pure Python,
  tested by `checks/sim/test_picker.py` on both engines. Keep Revit and WPF code out of `lib/` modules that tests import.
- `lib/ci_connect.py`: `connect_elements(doc, nb, nconn, vfree, log)`, the Evolve-style connect (slide a free
  plug/cap group, or move the rigid chain while attached so Revit stretches the pipe, else disconnect, align,
  stretch, connect) plus the part helpers it needs (get_connectors, axis_ends, service_type, join...). Revit API
  code: every model function takes `doc`, nothing keeps a document between runs. Swap Valve imports it (22.3).
- Swap Valve build 22.4 (2026-12-17, agreed with Chris): join() is ConnectAndCouple ONLY (no ConnectTo fallback:
  Revit adds the service's joint/coupling itself). A connect Revit refuses is NOT undone: connect_elements
  returns ("open", msg), the parts stay moved/stretched, that connection stays open and goes in `problems`
  (ids, what, why); the run keeps going. At the end, if anything is open or skipped, a pyRevit output window
  (non-modal, movable) lists each with output.linkify (click = select + zoom). Test hook: `__ci_test__`
  fail_other_side ids -> cx.test_fail_joins(2) (every join after the first fails); results in r["open"] and
  T["problem_list"]. Test 9 adds the "open" case (2 valves, 1st refused, 2nd still swapped). Sim: quick 18, full 76.
- Swap Valve build 22.5 (2026-12-17, from Revit run 8: 22.4 got 7/18): ConnectAndCouple returns FALSE when the
  service puts nothing between two fittings (cap screw set to lug/flange valve, threaded plug or reducing coupling
  to a valve). join() then connects directly with ConnectTo, but only if the ends already sit on each other
  (mates_directly: same point, facing, same size); otherwise left open. fabsim's ConnectAndCouple models that
  refusal (empty chain between two non-straight parts = False); without the fix the sim gets 5/18.
- ML233E 1/32" gap (runs 7, 9): replacing a valve with a lug valve, Revit's ConnectAndCouple adds the bolt-up and
  pushes the adapter + solder joint out 0.032 in without stretching the pipe; all still connected. Chris: "if it's
  all connected, it's done" - no tool change. Test 10: a connected gap up to 1/16 in is a note, not a failure.
  fabsim reproduces it (ML233E in CU Soldered, 604 adapter MPT end, rule (14,9), push without stretch).
- `checks/check_xaml.py`: inline WPF windows (`NAME_XAML = u"""..."""`) must be well-formed, every handler must exist,
  and every control name / style key the code looks up (`c("x")`, `FindName("x")`, `FindResource("x")`) must exist.
  `checks/check_names.py` (pyflakes) fails on undefined names anywhere, including Revit-only branches.
- Windows (2026-12-18, Chris approved mockup v1, /mnt/project-files/ci-tools/ui-mockups/windows/): EVERY tool window
  goes through `lib/ci_ui.py` (`ui = ci_ui.UI(title, build=..., dev=...)`): message / stop (OK box, colored icon,
  bold first line, build in the gray footer), choice (big option buttons with hints), pick (searchable list), ask_text,
  toast (our own, bottom right of Revit: done closes in 4 s, warn/err stay until clicked), click_bar (floating bar at
  the top of the view in click mode: count, last, Esc/Done; Done presses Esc), check_list (our own modeless "Check
  These" window: badges, row click = select + zoom via ExternalEvent, Open report). Never call forms.alert/toast
  directly in a tool. Each call falls back to the plain pyRevit window if ours fails (reasons in ui.errors).
  Blue #1F74C8 (ribbon blue) everywhere, Dev tools orange. Pure logic in `lib/ci_ui_text.py`; ci_ui loads WPF/Revit
  lazily so `checks/sim/test_ui.py` drives it with stand-in controls on both engines. A script that shows a toast,
  the bar or a check list sets `__persistentengine__ = True` (pyRevit's rule for modeless windows/event handlers).
  Dev > UI Preview shows every window with sample text (nothing changes in the model).
- UI RULE (Chris, 2026-12-18): lib/ci_ui.py IS the UI template. Any PR that adds or changes a window, toast,
  prompt or ribbon item uses/updates lib/ci_ui (and UI Preview when a new kind of window appears) and the
  "Windows and ribbon" section of the ci-tools-build skill in the same PR, and says so in a "UI" line of the PR
  description. `checks/check_ui.py` fails CI if a button calls forms.alert/toast/ask_for_string/SelectFromList/
  CommandSwitchWindow or print() directly (a deliberate fallback line is marked `# plain-ok`).
  Decisions so far: ribbon blue #1F74C8 everywhere (Dev orange); window titles in Title Case ("Check These");
  toasts only for errors / an open side, plus one summary at the end of a run; list search matches the row
  name only (search_hints=True to include the gray line); click mode = bar with count + Done (presses Esc in
  Revit); every window falls back to plain pyRevit if ours fails.
- Swap Valve build 22.6: same logic as 22.5, new windows: a toast per clicked swap, the click-mode bar, Check These
  window instead of the pyRevit output window (test hooks and `_T` results unchanged).
- Swap Valve build 22.7 (Chris's first Revit look): Done on the bar didn't end click mode (VB AppActivate could
  pick our own bar, so Esc went to it). Done now brings Revit's main window (uiapp.MainWindowHandle) forward with
  ctypes SetForegroundWindow and presses Esc (keybd_event), SendKeys as fallback; the bar says "Finishing...".
  Per-swap toasts only on an error (a side left open); clean swaps just count on the bar. A NEW button in a
  pulldown appears only after a full Revit restart (Update/Reload aren't enough).
- Swap Valve build 22 (2026-12-16): no modifier keys needed. Click with valves selected (model or schedule rows) =
  batch, one undo, the new-valve window once per system (cancel = that system's valves skipped), then click mode.
  Click with nothing selected = straight into click mode. Click mode: click valves (any system; a new system opens
  the window once), each its own undo, Esc stops; skipped in schedule views (Revit can't pick there). Every swap is
  automatic: auto side (never the free plug side; fixed beats pipe), matched rotation, no orientation window; a swap
  that doesn't connect rolls back and is left selected. Report file only when something fails or is skipped.
  The window highlights the newest recent valve of that system (Enter places it); recent list in
  `%APPDATA%\CI Tools\SwapValve recent.json`. Shift+click = last valve of that system, Ctrl+click = old list (optional).
  Test hooks: `__ci_test__` select / loop_ids / schedule / recent / repeat_last; results come back in
  results / skipped / looped / shown / pick_systems.
- Swap Valve build 22.1 (2026-12-16, from Chris's hands-on test): the system is eM_Service Abbreviation EXACTLY
  (e.g. CHWR), falling back to the first word of the service name; services match by that whole word, never
  "contains" (DHW vs DHWR, HWS vs HHWS). A part's ServiceName in Revit is SHORT ("CHWR (CU ...)"), the config's
  service Name is "Mechanical Piping: CHWR (CU ...)": compare with vp.same_service / short_name. Only the
  services of the systems being swapped are read (ValveList), the rest only for "All services". A valve is its
  two in-line ends (inline_pair): an extra side port (Milwaukee ML233E lug valve: 1 in, type None) is ignored
  if open, and the valve is skipped if it's connected. Every fab part's Name is "Default": use describe().
  A pinned dead-end plug/cap is unpinned, slid, pinned again. A valve with nothing connected is swapped in
  place (centered, roll matched with ElementTransformUtils.RotateElement). Skips show an OK box (toasts may
  never appear on Chris's PC). Shift/Ctrl modifiers removed.
- Swap Valve build 22.2 (2026-12-17, Chris picked mockup v5): restyled light window (red bold underlined caps
  heading, system/service chips, search box with hint, service dropdown in short names, switch for "every part",
  count, rows with service headings + counts, name and palette line, blue Place button). Search matches the valve
  NAME and PALETTE only, never the service ("Nibco" = Nibco valves), and while typing it searches every service in
  the dropdown (the picked one first). Rows are built in code (vp.layout); `checks/sim/test_window.py` runs the
  window class against stand-in controls on both engines.
- Swap Valve Test cases (test 8): same/ends/cross/reducer, plug and cap on a tee branch (+ one with the plug
  pinned), rotation 0/45/90/180, side-port valve both ways + one with its side port connected (clicked, must be
  skipped; not run if Revit won't connect to the port), a valve with nothing connected, tag check on every
  single case, a window check on every case (opens on the valve's own service, only its system), and three
  multi-valve cases (schedule batch, batch then clicks, clicks from nothing selected). Test clicks go through
  the real click filter. Sim counts (test 8): quick 17, full 75. The sim uses Revit's short ServiceName.
- Confirmed in Revit 2024 (run 5, build 21.1): GetTransform shows roll; RotateConnectedPartByConnector's sign is
  opposite to ours (Swap Valve measures and corrects either way); a leader tag's head lands away from the point
  given to IndependentTag.Create, so set TagHeadPosition after creating.
- Run everything: `checks/run_all.sh` (needs .NET 8 and Python 3). CI runs the same on every push and PR.

## Git
- Work on a branch, open a PR, and Chris merges. Never push to `main` directly.
