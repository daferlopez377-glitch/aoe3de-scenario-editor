# Computer players

Ask first: should this player have a real economy and army, or only do what triggers say? Most notes come from tests with Age of the World's AI. Moving armies with plans was also confirmed in the unmodded game. A new map from the editor already has an `AIStart` for each computer player.

## Make the AI start

1. In the editor, set the player to computer with the standard AI (`aiLoaderStandard`).
2. Give it one invisible **`AIStart`** unit, placed in the editor or created in the first second near its Town Center. In scenarios the AI waits for it forever. [game]
3. Give it a Town Center, villagers and starting resources.
4. Do not also order its villagers around with triggers: both will fight over them.

## Give it orders

The AI cancels a plain `Army Move`. Pair every move with a plan at the destination: [game]

```python
s.trigger("Garrison_West", "2 Defence", [s.timer(5)], [
    s.march(west, 188, 311, attack=False),
    s.eff("AI Create Defend Plan", SrcArmy=west, PlanName="West", Area=s.point(188, 311),
          EngageRange=50, EvaluationFrequency=5, GatherDistance=20, Priority=100)])
```

`s.send(army, x, z, "West")` writes both.

- End a plan with `AI Kill Plan` (`Player`, `PlanName`) before giving the next.
- Spread defence: one army and one plan per area, or everyone gathers at the Town Center.
- Attacks: `AI Create Attack Plan`, launched by a trigger so the story decides when.
- Patrols: one trigger per ship, with long pauses and staggered starts.
- Expeditions: bring the ship in with a plan, then create the troops on land when it arrives.
- A colony it should keep: clear the trees with `Delete Units in Area`, make the building with `Unit Create`, and watch it with a trigger that rebuilds it.

Units taken from the AI keep following old `Army Move` orders: mark captures with a variable and check it in the patrol triggers.
