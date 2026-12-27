#!/usr/bin/env python3
"""Example: a tiny complete mission, to copy and adapt. Tested on file level; play it to see it.

Usage: python example_generator.py MAP.age3Yscn OUTPUT.age3Yscn HERO_REF
HERO_REF = ref of a unit of player 1 (python inspect_scenario.py MAP --units). Player 2 is the enemy.
"""
import sys
from scenario_kit import Scenario

src, dst, hero = sys.argv[1], sys.argv[2], int(sys.argv[3])
s = Scenario(src)
s.clear_triggers()                      # rebuild from zero on top of the map
h = s.by_ref[hero]
camp = (h["x"], h["z"])
FACE = "resources/art/units/explorers/explorer_portrait.png"

# Created from last to first, because each trigger needs the id of the one it fires.
hold = s.objective("Hold the camp", "Raiders are coming. Keep your leader alive until they give up.", "Survive for two minutes.")
win = s.trigger("Victory", "3 End", [s.timer(1)], [s.eff("You Win", DirectToMenu=False)])
farewell = s.conversation("Farewell", "3 End", [("They are leaving. We held.", FACE, hero)], then=[s.fire(win)])
survived = s.trigger("Survived", "3 End", [s.timer(120), s.var_is("Lost", 0)], [s.complete_objective(hold), s.fire(farewell)])
s.trigger("Defeat", "3 End", [s.cond("Is Dead", SrcObject=hero)], [s.set_var("Lost", 1), s.eff("You Lose")], active=True)

raiders = s.army(2, "Raiders")
wave = s.trigger("Wave_1", "2 Waves", [s.timer(20)], [s.spawn(raiders, camp[0] + 30, camp[1], [("Musketeer", 5), ("Hussar", 3)]), s.march(raiders, *camp)])
begin = s.trigger("Begin", "1 Intro", [s.timer(1)], [s.show_objective(hold), s.fire(wave), s.fire(survived)])
talk = s.conversation("Intro", "1 Intro", [("Smoke on the horizon. Raiders.", FACE, hero), ("Everyone, back to the camp!", FACE, hero)],
                      then=[s.controls(True), s.fire(begin)])
s.trigger("Start", "1 Intro", [s.timer(0)], [s.set_var("Lost", 0), s.controls(False), s.camera(*camp), s.fire(talk)], active=True)
s.save(dst)
print("saved", dst, "with", len(s.triggers()), "triggers")
