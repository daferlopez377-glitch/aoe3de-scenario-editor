---
name: aoe3-scenarios
description: Create, edit, fix and check Age of Empires III Definitive Edition scenarios (.age3Yscn) by writing triggers, objectives, dialogue, waves, cutscenes and AI plans straight into the file with Python. Use it whenever someone mentions an AoE3 scenario, mission, campaign, trigger or .age3Yscn file, wants to turn a story and a map into a playable mission, or reports a scenario that fails to load, XS errors, triggers that do not fire or a missing minimap.
license: MIT
---

# Age of Empires III DE scenarios

By DaferLopez. The user brings a story and a map made in the game's editor. You write the triggers, objectives and dialogue directly into the file and return a new version to test. Do not send them off to create triggers by hand.

Reply in the user's language. In-game text goes in the language they choose for the scenario.

## What you need

- **The map** (`.age3Yscn`), last saved in the game's editor. Terrain, placed units and camera tracks come from there; this skill does not create them.
- **Python 3.8+**. No packages. Without a way to run code, you can only deliver the plan and a trigger table to enter by hand: say so.
- Old scenarios (trigger format 9) must be opened and saved once in the DE editor first.

## Tools in `scripts/`

| Script | Use |
|---|---|
| `inspect_scenario.py MAP [--units] [--proto NAME] [--triggers]` | See players, units, armies, camera tracks, objectives and triggers |
| `scenario_kit.py` | The library your generator imports |
| `example_generator.py` | A small complete mission to copy from |
| `check_scenario.py MAP [PREVIOUS] [--cinematic]` | Finds the mistakes that break scenarios. Run it on every file you deliver. With the previous version, it also lists which triggers changed |
| `clean_catalogs.py MAP REFERENCE OUTDIR` | Before publishing: removes civilizations of mods the players may not have |
| `trigger_library.json` | 188 effects and conditions with byte templates, plus 58 for reference only. Search it for exact names and parameters |
| `aoe3_scenario_editor.py` | The core that reads and writes the format (comments in Spanish). `probar MAP` runs its self-tests |

## Read when needed

| Topic | File |
|---|---|
| Triggers: rules, recipes, parameters | `references/triggers.md` (read before writing a generator) |
| Something fails | `references/troubleshooting.md` |
| Computer players with an economy | `references/ai-players.md` |
| Dialogue, portraits, cameras, cutscenes, trailers | `references/cinematics.md` |
| Touching bytes yourself | `references/file-format.md` |

## Procedure

### 1. Collect what is missing

Read the files first and ask only what they do not answer. What matters most:

1. The exact file, and whether it is their latest save. People change things in the editor between versions, so always start from the latest one.
2. What happens, in what order, and what causes each step.
3. Each player: civilization, side, human or computer. Do computer players run a real economy, or only follow triggers?
4. How to win, how to lose, and what happens if a key character dies.
5. Language and tone, and who writes the dialogue.
6. Mods required.

### 2. Read the map

Run `inspect_scenario.py`. Take unit refs, types and coordinates from its output, never from memory or guesswork.

### 3. Agree on a plan

Before generating, show: the chain of events (what triggers it → what happens → what follows), the objectives, every ending, the full dialogue, and what you are assuming. Wait for approval: redoing a mission is expensive and the story is theirs.

### 4. Write a generator

One Python script per version that reads the user's map and writes a new file. Keep it, so the next version is an edit instead of a restart.

```python
import sys; sys.path.insert(0, "<this skill>/scripts")
from scenario_kit import Scenario

s = Scenario("Siege v3.age3Yscn")
s.clear_triggers()                         # only if every trigger came from your generator
hero = s.ref("Explorer", player=1)         # fails if there is not exactly one
FACE = "resources/art/units/explorers/explorer_portrait.png"

win = s.trigger("Victory", "3 End", [s.timer(1)], [s.eff("You Win", DirectToMenu=False)])
end = s.conversation("Epilogue", "3 End", [("We held.", FACE, hero)], then=[s.fire(win)])
raiders = s.army(2, "Raiders")
wave = s.trigger("Wave_1", "2 Waves", [s.timer(60)],
                 [s.spawn(raiders, 300, 220, [("Musketeer", 10), ("Falconet", 1)]), s.march(raiders, 120, 140)])
s.trigger("Start", "1 Intro", [s.timer(0)], [s.fire(wave)], active=True)
s.save("Siege v4.age3Yscn")
```

The kit keeps new triggers in memory and writes them in one go, so a mission with hundreds of triggers is built in seconds. Do not call `ed.agregar_entrada` and similar functions in a loop: each call rereads the whole file.

Create triggers from last to first, because each one needs the id of the one it fires. Put every trigger in a named, numbered group so the user can follow it in the editor.

If the user made triggers of their own, do not call `clear_triggers()` on everything: pass only the groups you generated, and tell them what you removed.

### 5. Check

Run `check_scenario.py` on the saved file and fix every error; explain any warning you leave. For a correction, pass the previous version too and confirm that only what was asked has changed. Then go over what it cannot see:

- Every route leads to an ending, even if someone dies, gets stuck or the player goes ahead of the story.
- Land troops go to land and ships to water (`s.is_water(x, z)`), away from the map edge.
- A key unit that can die is not the centre of a `Units in Area`.
- Nothing left over from testing.

### 6. Deliver

New version number, short name, never over the original. Say in a few lines what changed, three to five things to test, and what is unverified. You have checked the file, not the game: do not say it works until the user has played it.

### 7. Fix

Start again from their latest save, whatever its name: people also retouch the map in test files. Ask what they saw on screen, look at `troubleshooting.md`, and ask for `Trigger\trigtemp.xs` from their AoE3 user folder: it is the exact code the game ran. Propose one concrete test at a time. To polish a scene or an ending, deliver a short separate file with `TEST` in its name that jumps straight to it: one active trigger prepares the situation and fires the scene, and the normal start is left off. Build the numbered version from the same generator once the scene is approved.

## Five rules that prevent most failures

1. Trigger names use only letters, digits and `_`, and do not start with a digit.
2. Comparisons are `==`, never `=`.
3. Turn triggers on with `Fire Event`. `Activate Trigger` has failed in tests.
4. In playable scenarios use `User Controls`, never `Cinematic Mode`, which can remove the minimap and menus.
5. `Disable Trigger` alone is not reliable: add a variable as a switch to anything that must not run again.

Never modify the files of someone else's mod; put changes in the user's own mod. Work on copies and keep the original.
