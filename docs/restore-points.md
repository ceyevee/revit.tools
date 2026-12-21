# Restore points

A restore point is a branch Chris can install with pyRevit to go back to a build he confirmed in Revit.
Tags and releases are blocked by the cloud proxy, so restore points are branches.

Rule (Chris, 2026-12-21): keep a branch only for the latest confirmed build of each tool, plus the two
"before" bases. When a newer build is confirmed, delete the old branch and add its commit to the table
below. Nothing is lost: every commit listed here is part of `main`'s history.

## Live branches

| Branch | Commit | Date | What |
|---|---|---|---|
| `swap-valve-b22.8-confirmed` | 893440a7161d67c7cc56b43ce20623727954216d | 2026-12-21 | Swap Valve 22.8 (schedule picker), Revit OK |
| `ui-before-windows` | 402e32f0a59d9b378814b518b25d9439e99d9ed3 | 2026-12-18 | Last build before the window redesign (`lib/ci_ui.py`) |
| `ribbon-before-cleanup` | a4653101ec27710295cbde7f6f1f8e8edf2577b4 | 2026-12-17 | Old ribbon, before the PR 18 renames and Dev pulldown |

## Retired (branch deleted, commit kept in main's history)

| Old branch | Commit | Date | What |
|---|---|---|---|
| `swap-valve-b22.5-ok` | ad46b4a16adddae7dc6cfa11c25b3b984c7d4ea9 | 2026-12-17 | Swap Valve 22.5 |
| `swap-valve-b22.1-ok` | 0eefd17f498e6683cba2a5c157cfe0dd55ad8f6b | 2026-12-16 | Swap Valve 22.1 |
| `swap-valve-b22-confirmed` | a1422b5273627d05f3b9581344888fd315e163e2 | 2026-12-16 | Swap Valve 22 (last build before the shared `lib/ci_connect.py`) |
| `swap-valve-b21-confirmed` | 66511be28996a10dd6ec5b1eb38db6d7875d0e29 | 2026-12-16 | Swap Valve 21.1 |
| `swap-valve-b20-confirmed` | 25c4e1eddb295b44506318107dcb15fcca839ff0 | 2026-12-15 | Swap Valve 20, first build confirmed 42/42 |

## Roll back

Live branch, in a Windows command prompt (Chris's PC, pyRevit CLI):
```
pyrevit extensions delete "CI Tools"
pyrevit extend ui "CI Tools" https://github.com/ceyevee/revit.tools.git --branch=swap-valve-b22.8-confirmed
```
Back to normal: the same two lines with `--branch=main`.

Retired commit: an assistant recreates the branch first (`git branch <name> <commit>` and push it, with
Chris's approval for that push), then use the commands above. GitHub's web page can also do it: open
`https://github.com/ceyevee/revit.tools/tree/<commit>`, then the branch menu, type a name, "Create branch".
