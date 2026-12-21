# Swap Valve: build history and Revit facts

Newest first. Read before changing Swap Valve, `lib/ci_connect.py` or the Swap Valve Test button.
Live build: `BUILD` in `CI Tools.tab/Piping.panel/Swap Valve.pushbutton/script.py`. Restore points: `docs/restore-points.md`.

## Build 22.8: schedule picker (2026-12-21, PR 24, Revit OK)

Status: merged as PR 24 (built in Codex). Chris tested it in Revit on 2026-12-21 and reported it looks good;
no report file was attached. Restore point: branch `swap-valve-b22.8-confirmed`.

Chris approved design 03. The fixed columns are Model, Manufacturer, Type, Service and Palette.
Recently Used and service groups share the same layout. No row icons. The original button name
and full service are on the tooltip. Only recognized tokens are split for display. A dash means
unknown. Search, recent history, placement and undo still use the original catalog entries.

Revit check after Update and Reload: open Swap Valve with a previously used valve on its system.
Check Recently Used and scrolling alignment, then search Nibco and check the tooltip and highlighted
part. Cancel with Esc. Verify no model change. Check build 22.8 in the Swap Valve Test report.

## Builds 22 to 22.7 (and Revit facts from 21.1)

- Swap Valve build 22.7 (Chris's first Revit look): Done on the bar didn't end click mode (VB AppActivate could
  pick our own bar, so Esc went to it). Done now brings Revit's main window (uiapp.MainWindowHandle) forward with
  ctypes SetForegroundWindow and presses Esc (keybd_event), SendKeys as fallback; the bar says "Finishing...".
  Per-swap toasts only on an error (a side left open); clean swaps just count on the bar. A NEW button in a
  pulldown appears only after a full Revit restart (Update/Reload aren't enough).
- Swap Valve build 22.6: same logic as 22.5, new windows: a toast per clicked swap, the click-mode bar, Check These
  window instead of the pyRevit output window (test hooks and `_T` results unchanged).
- ML233E 1/32" gap (runs 7, 9): replacing a valve with a lug valve, Revit's ConnectAndCouple adds the bolt-up and
  pushes the adapter + solder joint out 0.032 in without stretching the pipe; all still connected. Chris: "if it's
  all connected, it's done" - no tool change. Test 10: a connected gap up to 1/16 in is a note, not a failure.
  fabsim reproduces it (ML233E in CU Soldered, 604 adapter MPT end, rule (14,9), push without stretch).
- Swap Valve build 22.5 (2026-12-17, from Revit run 8: 22.4 got 7/18): ConnectAndCouple returns FALSE when the
  service puts nothing between two fittings (cap screw set to lug/flange valve, threaded plug or reducing coupling
  to a valve). join() then connects directly with ConnectTo, but only if the ends already sit on each other
  (mates_directly: same point, facing, same size); otherwise left open. fabsim's ConnectAndCouple models that
  refusal (empty chain between two non-straight parts = False); without the fix the sim gets 5/18.
- Swap Valve build 22.4 (2026-12-17, agreed with Chris): join() is ConnectAndCouple ONLY (no ConnectTo fallback:
  Revit adds the service's joint/coupling itself). A connect Revit refuses is NOT undone: connect_elements
  returns ("open", msg), the parts stay moved/stretched, that connection stays open and goes in `problems`
  (ids, what, why); the run keeps going. At the end, if anything is open or skipped, a pyRevit output window
  (non-modal, movable) lists each with output.linkify (click = select + zoom). Test hook: `__ci_test__`
  fail_other_side ids -> cx.test_fail_joins(2) (every join after the first fails); results in r["open"] and
  T["problem_list"]. Test 9 adds the "open" case (2 valves, 1st refused, 2nd still swapped). Sim: quick 18, full 76.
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
- Confirmed in Revit 2024 (run 5, build 21.1): GetTransform shows roll; RotateConnectedPartByConnector's sign is
  opposite to ours (Swap Valve measures and corrects either way); a leader tag's head lands away from the point
  given to IndependentTag.Create, so set TagHeadPosition after creating.
