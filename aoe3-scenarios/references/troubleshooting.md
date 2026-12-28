# Troubleshooting

Useful places in `Games\Age of Empires 3 DE\`: `<user id>\Trigger\trigtemp.xs` (the code of the last test), `Logs\Age3Log.txt` (active mods; it stops at a crash).

## Does not load

| Symptom | Cause | Fix |
|---|---|---|
| `XS: Error 0272`, `could not compile trigtemp.xs` | A trigger name with spaces or symbols | Letters, digits and `_` only |
| `XS: Error 0172: '=' is not a valid operator` | `=` in an operator field, or text in the second field of `Set Animation` | `==`; a number in that field |
| `String not terminated`, `Token Error` | A non-ASCII character, quote or backslash in a value | Remove it |
| "Failed to load" on another PC only | The file lists the civilizations of every mod active when it was saved | Save with only the required mods, or use `clean_catalogs.py` and its `A` output |
| "Failed to load" after hand editing | Missing CRC at the end or a wrong block size | Save with `s.save` or `escribir_escenario` |
| "Failed to load" after adding a camera track by code | Not supported | Create the track in the editor, then change its points |
| A player has another civilization | Civilizations are stored by number, and mod order changes the numbers | Keep the load order used when saving |

## Loads, but something is wrong

| Symptom | Cause | Fix |
|---|---|---|
| Nothing happens at all | One bad trigger stops them all | Run the checker, read `trigtemp.xs` |
| A chain stops halfway | `Activate Trigger`, or a condition that cannot be met | `Fire Event`; add a safety timer |
| A trigger runs after being disabled | `Disable Trigger` is not reliable | A variable as a switch |
| No minimap or unit menus | `Cinematic Mode` | `User Controls` off and on |
| "SUPER LONG DESCRIPTION" | Objective revealed as control returns | Reveal it 1 s later |
| Dialogue box stays on screen | Boxes have no duration | `s.close_dialog()` |
| The camera ignores a cut | A camera track is still running | Make the track shorter than the time until the cut |
| Enemies die before reaching the heroes | A timed `Kill` | Wait for the fight; see `cinematics.md` |
| Black screen at the start | The camera looks at unexplored land | `Render Fog/Black Map` with `Fog` and `Black` false, and back to true later |
| `Overlay Text` is not visible | Cinematic mode was already on | Show the text first |
| Pink and black portrait | The image path does not exist | `resources/art/units/<file>.png`, with `/` |
| You test as the wrong player | The file remembers the player selected in the editor | `s.save` sets player 1 |
| Computer player does nothing | It has no `AIStart` unit | See `ai-players.md` |
| All waves come at once | Several timers in one trigger | One trigger per wave |
| Your changes disappeared | The game had the old file open and saved over it | Reload the scenario in the editor before saving |

## Crash

Turn off half the mods, restart and test; repeat with the half that fails. Also test an official scenario: if it crashes too, yours is not the cause.
