# Dialogue, cameras and cutscenes

## Dialogue

- Use `Play Dialog` (not `Play Dialogue`): it takes the text and a portrait path. `s.say` and `s.conversation` write it.
- Split long speeches into short boxes. Reading time used by the kit: 4 s + 0.07 s per character.
- A box stays until another replaces it. Close with `s.close_dialog()`, a line with a single space.
- Portraits: `resources/art/units/<file>.png`, with forward slashes. A mod's own image goes in `data\wpfg\resources\art\units\`. If the box shows the portrait, the character's name in the text is optional: ask.
- Pass the speaker's ref to highlight them while they talk.

## Opening scene that works

1. Second 0: `User Controls` off, `Fade To Color` black, `Render Fog/Black Map` false/false.
2. Title with `Overlay Text` over black.
3. Fade in, camera, characters walk, conversation.
4. Last trigger: camera to the hero, fog back to true/true, `User Controls` on.
5. One second later: the first objective.

Set alliances at the start of the scene, or future allies fight while they talk. Attacks start after control returns.

## Cameras

- `s.camera(x, z)` cuts to the normal angle over a point.
- Moving shots need a camera track made in the editor. This skill cannot create one: ask for it by name and play it with `Camera Track` (`TrackName`, `EventID=-1`, `BlendWithGameCamera=False`, `BlendTime=0`). List them with `inspect_scenario.py`.
- Tracks are smoothed as curves. For a still followed by a move, use two tracks.
- A track with only two points starts and brakes slowly. `s.straight_track(name, start, end, seconds, heading, tilt)` rewrites an existing track as a straight move at constant speed. [game]
- A track seems to keep control of the camera until it ends, even after a `Camera Cut`: make it shorter than the time until the next cut. [guess, strong]
- `s.shot(x, y, z, heading, tilt)` cuts to any angle. Heading 0 looks towards +z, 90 towards +x.
- Chain shots with a `Timer` equal to the length of the previous one.

## Ships, fights and boarding on camera

- **A ship that stays in frame:** match its speed to the camera with `s.change_speed(type, player, delta)`, start it a few seconds before the shot so that it is already moving, and cut before it arrives. Base speeds in m/s: Fluyt 8.5, most infantry 4. [game]
- **Deaths must come from a fight.** A timed `Kill` looks wrong. Give the losers very little health (`Damage Unit Percent`), order each pair to attack with `Unit Work`, and continue when `Player Unit Count` of that type is below 1. Keep `Kill` as a safety trigger. [game]
- Units with a ranged attack may shoot from outside the frame: move them into it first, then give the attack order.
- Whoever enters the scene waits outside the frame, about 30 degrees or more to either side of the camera direction on a wide screen. Remove or hide units that have nothing to do in it.
- **Boarding in view:** a ship about 5 m from the shore, `Unit Garrison`, the condition `Unit Is Garrisoned In`, and `Unit Immediate Garrison` after 8 s as a safety. [game]
- Return to the main characters with a new cut before the dialogue goes on.

## Trailers and scenes nobody plays

- Here `Cinematic Mode` is fine if the scene also turns it off. Run the checker with `--cinematic`.
- Time everything with timers, not with distance conditions.
- To pass several points without stopping, give the next `Move To Point` about 1.5 s before arrival.
- A unit that must die walking needs a destination beyond the place where it falls.
- Two units walking straight at each other stop: separate their lanes by about 10 m.
- `Set Animation`: first field the exact animation name, case sensitive; second field a number, normally 0.
- One group of triggers per scene, and a safety trigger that always gives control back.
