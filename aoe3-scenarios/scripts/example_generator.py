#!/usr/bin/env python3
"""Example: a small complete mission, to copy and adapt. It uses only units of the base game.

Usage: python example_generator.py MAP.age3Yscn OUTPUT.age3Yscn HERO_REF
HERO_REF = ref of an Explorer or hero of player 1 (python inspect_scenario.py MAP --units).
Player 2 is the enemy. Its soldiers appear 45 m from the hero, towards the centre of the map.
"""
import sys
from scenario_kit import Scenario

src, dst, hero = sys.argv[1], sys.argv[2], int(sys.argv[3])
s = Scenario(src)
s.clear_triggers()                      # rebuild from zero on top of the map
h = s.by_ref[hero]
camp = (h["x"], h["z"])
middle = (s.terrain["ancho"] * s.terrain["metros"] / 2, s.terrain["alto"] * s.terrain["metros"] / 2)
dx, dz = middle[0] - camp[0], middle[1] - camp[1]
far = max((dx * dx + dz * dz) ** 0.5, 1)
toward = lambda d: (camp[0] + dx / far * d, camp[1] + dz / far * d)
FACE = "resources/art/units/explorers/explorer_portrait.png"

# Created from last to first, because each trigger needs the id of the one it fires.
hold = s.objective("Hold the camp", "Raiders are coming. Keep your leader standing until they give up.", "Survive for two minutes.")
guards, raiders = s.army(1, "Guards"), s.army(2, "Raiders")

win = s.trigger("Victory", "3 End", [s.timer(1)], [s.eff("You Win", DirectToMenu=False)])
farewell = s.conversation("Farewell", "3 End", [("They are leaving. We held.", FACE, hero)], then=[s.fire(win)])
survived = s.trigger("Survived", "3 End", [s.timer(120), s.var_is("Lost", 0)],
                     [s.set_var("Won", 1), s.diplomacy(1, 2, "Neutral"), s.stop_plan(2, "Raid"),
                      s.send(raiders, *toward(45), "Leave", attack=False, reach=10), s.complete_objective(hold), s.fire(farewell)])
s.lose_if_falls(hero, "3 End", then=[s.eff("Counter Stop", Name="Clock")])

wave = s.trigger("Wave_1", "2 Waves", [s.timer(20), s.var_is("Lost", 0)],
                 [s.spawn(raiders, *toward(45), [("Musketeer", 6), ("Hussar", 3)]), s.send(raiders, *camp, "Raid")])
begin = s.trigger("Begin", "1 Intro", [s.timer(1)], [s.show_objective(hold), s.fire(wave), s.fire(survived)])
talk = s.conversation("Intro", "1 Intro", [("Smoke on the horizon. Raiders.", FACE, hero), ("Everyone, back to the camp!", FACE, hero)],
                      then=[s.diplomacy(1, 2, "Enemy"), s.controls(True),
                            s.eff("Counter:Add Timer", Name="Clock", Start=120, Stop=0, Msg="Hold the camp"), s.fire(begin)])
s.trigger("Start", "1 Intro", [s.timer(0)],
          [s.set_var("Won", 0), s.set_var("Lost", 0), s.controls(False), s.diplomacy(1, 2, "Neutral"),
           s.spawn(guards, *toward(8), [("Musketeer", 8)]), s.camera(*camp), s.fire(talk)], active=True)
s.save(dst)
print("saved", dst, "with", len(s.triggers()), "triggers")
