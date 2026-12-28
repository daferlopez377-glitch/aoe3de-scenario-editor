# AoE3 DE Scenario Editor

A Claude skill and Python tools for Age of Empires III: Definitive Edition scenarios.

**By [DaferLopez](https://github.com/daferlopez377-glitch)** · [Español](#español)

Build Age of Empires III: Definitive Edition scenarios with Claude. You make the map in the game's editor and tell the story; Claude writes the triggers, objectives, dialogue, enemy waves and computer-player orders directly into the `.age3Yscn` file.

It grew out of the scenarios I made for my mod Theatrum Orbis Bellorum, including the errors that cost me the most test games.

## Install

1. Download `aoe3-scenarios.zip` from [**Releases**](https://github.com/daferlopez377-glitch/aoe3de-scenario-editor/releases).
2. In Claude, open [claude.ai/plugins](https://claude.ai/plugins), choose **Add > Upload plugin** and select the ZIP.
3. Make sure code execution is enabled in your settings.

In Claude Code, copy the `aoe3-scenarios` folder to `~/.claude/skills/`.

## Use

Attach your map and describe the mission:

> Here is my map. Player 1 defends the monastery for 20 minutes against player 2. Start with a short cutscene, add three waves that get harder, and lose if the monk dies.

Claude reads the map, shows you a plan, and returns a new file to test.

## Join in: a better singleplayer

This tool comes from my mod **Theatrum Orbis Bellorum**, a collection of story-driven campaigns and historical battles for AoE3 DE.

- **[Download the mod](https://drive.google.com/drive/folders/1LkgJ37oSL0-qUi0DNcrZTpkT469Rt3Qg)** (Google Drive)
- **[Watch the video](https://www.youtube.com/watch?v=uM96XAFIklU)** (YouTube)

Made a scenario you are proud of? You are warmly invited to share it here, so players can find more good singleplayer missions in one place. It is completely optional: you can use this tool freely without sending anything.

To share one, [open an issue](https://github.com/daferlopez377-glitch/aoe3de-scenario-editor/issues/new) in this repository or write to me on **Discord: `davidlopez6056`** (DaferLopez). Send:

- the `.age3Yscn` file, inside a ZIP, and a short description
- the name you want to be credited with
- the mods it needs, if any

Please send only your own work, or work you have permission to share. You remain its author, and your name will appear next to it in [`scenarios`](scenarios/README.md).

## What is inside

| Path | Contents |
|---|---|
| `aoe3-scenarios/SKILL.md` | The procedure Claude follows |
| `aoe3-scenarios/references/` | Triggers, AI players, cutscenes, errors, file format |
| `aoe3-scenarios/scripts/` | Python tools, no packages needed. They also work without Claude |
| `scenarios/` | Scenarios shared by the community |

```
python inspect_scenario.py "My map.age3Yscn" --units
python check_scenario.py "My map v2.age3Yscn" "My map.age3Yscn"
python example_generator.py "My map.age3Yscn" "My map v2.age3Yscn" HERO_REF
```

## Limits

- It does not create terrain, place units or create camera tracks: do that in the game's editor. It can reshape a camera track you made.
- Scenarios in the old format must be opened and saved once in the DE editor.
- The format is not officially documented. Keep a backup, and always test in the game.

## License and credits

[MIT](LICENSE): use it, change it and share it, keeping the copyright notice with my name. The scenarios in `scenarios/` belong to their authors and are not covered by it.

Thanks to andysss456 for the *Scenario Editor Guide* and to Twoqtimes2 for the AoE3 animation guide, which helped me understand the editor. Their texts are not included here.

Unofficial fan project, not affiliated with or endorsed by Microsoft, Xbox Game Studios or Anthropic. Age of Empires is a trademark of Microsoft.

---

## Español

Skill para crear escenarios de Age of Empires III: Definitive Edition con Claude. Tú haces el mapa en el editor del juego y cuentas la historia; Claude escribe los desencadenadores, objetivos, diálogos, oleadas y órdenes de la IA directamente en el archivo `.age3Yscn`.

**Instalar:** descarga `aoe3-scenarios.zip` de [**Releases**](https://github.com/daferlopez377-glitch/aoe3de-scenario-editor/releases), entra en [claude.ai/plugins](https://claude.ai/plugins), elige **Add > Upload plugin** y sube el ZIP. Necesitas tener activada la ejecución de código.

**Usar:** adjunta tu mapa y describe la misión en español. Claude te responde en tu idioma, te muestra un plan y te devuelve un archivo nuevo para probar.

**Participa:** esta herramienta nace de mi mod **Theatrum Orbis Bellorum** ([descarga](https://drive.google.com/drive/folders/1LkgJ37oSL0-qUi0DNcrZTpkT469Rt3Qg) · [video](https://www.youtube.com/watch?v=uM96XAFIklU)). Si hiciste un escenario y quieres compartirlo, estás cordialmente invitado a enviarlo para publicarlo aquí y hacer entre todos un mejor modo de un jugador. No es obligatorio. [Abre un issue](https://github.com/daferlopez377-glitch/aoe3de-scenario-editor/issues/new) o escríbeme por **Discord: `davidlopez6056`** con el archivo en un ZIP, una descripción, el nombre para los créditos y los mods que necesita. Envía solo trabajo tuyo o que tengas permiso para compartir; sigues siendo su autor.

**Límites:** no crea terreno, unidades colocadas ni seguimientos de cámara. Guarda siempre una copia y prueba el resultado en el juego.

**Licencia:** MIT. Puedes usarla, cambiarla y compartirla si conservas el aviso con mi nombre, DaferLopez.
