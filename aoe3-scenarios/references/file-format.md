# The .age3Yscn format

Only for changes the kit does not cover. Everything here comes from comparing files saved by the game.

- **Container:** `l33t`, uint32 size of the unpacked data, a zlib stream, and a final uint32: the CRC32 of the file with those last 4 bytes as zero. Without a correct CRC the game refuses the file. `escribir_escenario` writes all of it.
- **Blocks:** two alphanumeric characters, uint32 size, content. They nest. When a length changes, every block around it must change too, starting with `BG`, the whole file, whose size is `len(data) - 7`. `_splice` and `aplicar_cambios` do it.
- **Text:** uint32 count of characters + UTF-16LE, or uint32 bytes + 8-bit text with a final zero.

| Block | Holds |
|---|---|
| `TR` | Triggers. Version 10 can be edited; version 9 must be saved again in the DE editor |
| `OM` (inside `J1` > `W7`) | Objectives, title and goal |
| `Z1` | Placed units: `H1` > `EN` (id, owner, position) and `UN` (ref, type) |
| `KA` | Armies |
| `CT` | Camera tracks |
| `SH` | Civilizations, one entry per civilization present when it was saved |
| `PT`, `TM` | Names of unit types, technologies and powers |
| `PI` | Player selected in the editor, which is who you control when testing |

**Finding an unknown field:** save the scenario twice in the editor with a single change between them, unpack both and compare. If a text got longer, the uint32 values that grew by the same number of bytes are the sizes of the blocks around it.

After any manual change, run `python aoe3_scenario_editor.py probar FILE`, then open it in the editor. The self-tests only prove that the file is consistent.
