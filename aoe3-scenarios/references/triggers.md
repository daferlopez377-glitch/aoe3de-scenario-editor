# Triggers

How each claim was checked: **[game]** seen in the game · **[data]** checked in files only · **[guess]** likely, not proven.

## Contents
1. How triggers run · 2. Refs, ids and armies · 3. Areas and movement · 4. Buildings · 5. Objectives · 6. Switches, counters and loops · 7. Waves, victory and defeat · 8. Ships · 9. Survival budgets · 10. Changing units · 11. XS inside a parameter

## 1. How triggers run

- All conditions must be true; then the effects run in order, all at once. A pause needs another trigger with a `Timer`.
- `Timer` counts from the moment the trigger is turned on, in seconds. `Timer ms` uses milliseconds. [game]
- A trigger that another one fires must start off. `s.trigger(...)` does that by default.
- Several `Timer` conditions in one trigger do not repeat it: they all just have to be true. Use one trigger per wave. [game]
- An error in one trigger's code stops **all** of them, so a scenario where nothing happens usually has one bad value.
- Text in triggers: avoid `"`, `\`, line breaks and non-ASCII characters. [guess, strong]

## 2. Refs, ids and armies

- A placed unit has two numbers. Triggers use its **ref**, armies use its **id**. `inspect_scenario.py` shows both; `s.army(player, name, refs)` converts for you.
- An army is written `"player,id"`, for example `2,16`. `s.army` returns that text.
- Deleting objects in the editor can renumber units. The checker reports armies with units that are gone.
- A unit made with `Unit Create` is named by its `ScenName`; using a high number such as `9401` lets other effects refer to it. [game]

## 3. Areas and movement

- `Units in Area`: `DstObject` (centre), `Player`, `UnitType`, `Dist`, `Op`, `Count`. The centre should be something that cannot die, such as a `CinematicBlock` placed in the editor. `UnitType` takes a unit type or a group such as `Unit`, `Hero`, `Military`.
- Radii under about 15 m fail easily around things that move. [game]
- A unit inside a ship still counts where it boarded. [game]
- `Army Deploy` goes before `Army Move`. `Clear=true` empties the army first, so every group that is still alive needs its own army. `s.spawn` handles this.
- `Army Distance to Point` detects arrivals. If you move the destination, move the condition too, or the chain stops.
- Points at the map edge or inside obstacles are never reached. [game]
- Always add a safety trigger with a `Timer` if the story depends on somebody arriving.

## 4. Buildings

- `Unit Create` makes a finished building. `Army Deploy` of a building only leaves foundations. [game]
- To have a unit build: move it there, and in **another** trigger, with a distance condition, use `Army Build Building`. Keep a `Unit Create` as a fallback.
- `Convert` passes placed units or buildings to another player. [game]

## 5. Objectives

- `s.objective(name, text, hint)` creates it hidden. `s.show_objective(id)` uses Show and Discover together; `s.complete_objective(id)` uses Complete and Hide. With `hide=False` and a second trigger 4 s later, the player sees it ticked before it goes.
- Reveal an objective 1 s **after** giving control back; at the same instant the notice shows "SUPER LONG DESCRIPTION". [game]
- Minimap marker: `Unit Create` of `MapObjective` with its own `ScenName`, and `Destroy` when done. `Flare Minimap` is a brief flash.

## 6. Switches, counters and loops

- `Disable Trigger` can fail to stop a trigger. [game] Add a variable:

```python
s.trigger("Storm_Loop", "4 Storm", [s.timer(7), s.var_is("Storm_Over", 0)], [...])
# to end it: s.set_var("Storm_Over", 1)
```

- Counter: `s.add_var("Forts")` in the trigger for each fort, and one trigger with `s.var_is("Forts", 3)`.
- Loop: two triggers that fire each other with a `Timer`, plus a switch condition.
- A "somebody is near" variable must be reset by its own loop every few seconds, or it stays on. [game]
- Text at the top right: `FakeCounter Set Text`. Countdown: `Counter:Add Timer` with `Name, Start, Stop, Msg, Event`; the trigger in `Event` fires at the end.

## 7. Waves, victory and defeat

- `You Win` and `You Lose` end the game. `Set Player Won` and `Set Player Defeated` only mark the player.
- Give each wave its own army and trigger. Announce it with a dialogue line or a flare.
- For the attack to continue, move the army with `AttackMove`. If that player runs an AI, add an `AI Create Defend Plan` at the target: `s.send` does both. [game]
- Explorers and other heroes are knocked out instead of dying, so `Is Dead` may never be true. Also check `Percent Damaged` `>=` 99, or use `s.lose_if_falls(ref, group)`. [game]
- Countdown: `Counter:Add Timer` (`Start` 180, `Stop` 0) shows the clock; a separate trigger with the same `Timer` decides the victory. [game]
- Turn the defeat trigger on from the first moment it can happen, and set a variable so victory cannot also run.

## 8. Ships

- Ships take the shortest route even if it is impassable. Use waypoints in open water, one trigger each. [game]
- `Ungarrison` only works with the ship touching the shore. Creating the troops on land when the ship arrives is more reliable. [game]
- Sinking a ship leaves its passengers alive on the nearest coast. [game]
- For "aboard any ship", check each ship type separately; the group `Ship` was not reliable.

## 9. Survival budgets

- For timed costs, total = amount × duration ÷ interval. Count the trees, mines and animals within reach before delivering: villagers rarely run out of speed, they run out of resources. [data]
- If an area both damages and heals, healing must be larger than the damage or nobody recovers. [data]

## 10. Changing units

- `Modify Protounit`: `Field` 0 = hit points, 1 = speed, 4 = build time; `Delta` is added. Only affects this game. [data]
- `Modify Protounit Action`: `Field` 0 = range, 2 = damage. [data]
- `Set Tech Status`: `TechID` is the **position** of the technology in the tech tree file, counted from 0, not its dbid. `Status` 0 locked, 1 available, 2 active. Mods shift these positions. [game]
- Animals that belong to nature do not attack. For dangerous bears or wolves, create them for an enemy player and use `Unit Work` on the target. [game]
- Neutral players cannot be attacked; set `Diplomacy` in both directions. [game]

## 11. XS inside a parameter

The game pastes a parameter's value into the code as it is, so a number field accepts an expression: [game]

```python
s.eff("Quest Var Set", QVName="Food", Value='trPlayerResourceCount(1, "Food")')
s.eff("Quest Var Set", QVName="Near", Value='trCountUnitsInArea("830", 1, "Unit", 5)')
```

Use only functions you have seen in the `xs` entries of `trigger_library.json` or in the game's own scripts: one unknown name stops every trigger.

## 12. Effects without a template

Entries marked `reference_only` in the library have no bytes to copy. An effect whose parameters are single values can be built from its XS lines; `Ungarrison` was built this way:

```python
from scenario_kit import ed
out = ed.construir_efecto("Ungarrison", [("SrcObject", "Unit", 4, "830")],
                          ["trUnitSelectClear();", 'trUnitSelect("%SrcObject%");', "trUnitEjectContained();"])
s.add(trigger_id, [out])
```

Each parameter is `(key, label, type, value)`; the type numbers are in `TIPOS_PARAM` in `aoe3_scenario_editor.py`. Test the scenario with only that change before building on it.
