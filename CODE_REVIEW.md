# Safety-critical code walkthrough

The author and assistant walked through the duplicate checker, candidate validator, and confirmed file actions. This record captures the behavior discussed and the open findings from that walkthrough.

| File | Behavior the author checked |
| --- | --- |
| `wooa/file_analyzer.py` | A missing file is excluded and reported. Edited files need their current bytes checked. If a representative changes, the remaining candidates need a fresh comparison. A duplicate finding leaves files in place. |
| `wooa/validator.py` | Reject prohibited deletion advice and citations that do not exist. An abstention goes to manual review. Ranking gives a review order and grants no permission to act. |
| `wooa/actions.py` | Confirmation follows a plan. A changed source stops the move. If an occupied original path would cause an overwrite, Undo stops. |

## Open findings

- Undo needs to verify that the paths still resolve within the scanned folder and that the destination parent chain contains no links.
- Verify that the Recycle operation leaves the file recoverable in Windows. The disappearance of the source path alone cannot establish recoverability.
- Duplicate verification checks path metadata separately from opening the file. A path can change between the two operations. Its refresh warning also overstates what was read when metadata alone rules a file out.
- The validator can reject harmless wording such as “PDF format.” Its process wording check covers the phrase “safe to.”

## What happened to each finding (2026-12-06)

| Finding | Outcome |
| --- | --- |
| Undo boundaries | **Fixed.** Undo now checks that both paths stay inside the scanned folder and that no folder on either side is a link, before and after creating folders. Checked by swapping the original folder for a link pointing outside: undo was refused and nothing was written outside. |
| Recycle recoverability | **Fixed.** WOOA now compares the Recycle Bin's item count before and after. If the count didn't go up, the file is reported with a warning ("couldn't confirm it is in the Recycle Bin"), and that's recorded in the action log. |
| Path changing between check and open | **Fixed.** After opening, WOOA confirms the open file has the same volume and file ID it just checked; if not, the file is skipped as "replaced while WOOA was opening it". The edited-file warning now says only "WOOA used its current version". |
| "PDF format" false positive | **Fixed, by my decision.** "format" is now blocked only when it's about wiping a drive or disk. New AI checker tests: row 14 ("PDF format" is kept) and row 15 ("Format the C: drive" is rejected). |

All 50 tests pass after these fixes. Automated tests for Move and Recycle are still open.

Author sign-off: ______________________ (name and date)
