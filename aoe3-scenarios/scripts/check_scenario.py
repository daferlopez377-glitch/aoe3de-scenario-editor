#!/usr/bin/env python3
"""Checks a finished scenario for the mistakes that usually break it in the game.

Usage: python check_scenario.py MAP.age3Yscn [PREVIOUS.age3Yscn] [--cinematic]
  PREVIOUS      an earlier version: also lists which triggers changed, to confirm nothing else did
  --cinematic   the scenario is a trailer/cutscene, so Cinematic Mode is allowed (if it is also turned off)
Exit code 1 if there are errors. It cannot check real paths, balance, cameras or looks: only playing can.
"""
import re
import sys
from scenario_kit import ed, valid_name

OPS = {"==", "!=", "<", "<=", ">", ">="}
LINKS = {"fire event": True, "activate trigger": True, "disable trigger": False, "deactivate trigger": False}


def values(p):
    if not p.get("valor"):
        return []
    t = p["valor"].texto
    return [x.strip() for x in t.split(",")] if p.get("lista") else [t]


def check(path, cinematic=False):
    errors, warnings = [], []
    raw = ed.leer_escenario(path)
    tr = ed.leer_triggers(raw)
    if tr["estado"] != "ok":
        return [tr["mensaje"]] if tr["estado"] == "error" else [], [tr["mensaje"]]
    triggers = tr["triggers"]
    by_id = {t["id"]: t for t in triggers}
    units = {str(u["ref"]) for u in ed.unidades_colocadas(raw)}
    ids = {u["id"] for u in ed.unidades_colocadas(raw)}
    protos = set(ed.tabla_protos(raw))
    armies = ed.leer_ejercitos(raw)
    army_keys = {f"{a['jugador']},{a['id']}" for a in armies}
    used = {v for t in triggers for e in t["condiciones"] + t["efectos"] for p in e["params"] if p["clave"] == "SrcArmy" for v in values(p)}
    for a in armies:
        gone = [i for i in a["unidades"] if i not in ids]
        if gone and not a["seleccion"]:
            (errors if f"{a['jugador']},{a['id']}" in used else warnings).append(f"army {a['jugador']},{a['id']} '{a['nombre']}' has units that no longer exist: {gone[:8]}")
    created = set()
    for t in triggers:
        for e in t["efectos"]:
            for p in e["params"]:
                if p["clave"] == "ScenName":
                    created.update(values(p))
    fired, objectives, modes = set(), {}, {"User Controls": set(), "Cinematic Mode": set()}
    dialog_open = dialog_close = 0
    seen = {}
    for t in triggers:
        name = t["nombre"].texto
        who = f"[{t['id']}] {name}"
        if not valid_name(name):
            errors.append(f"{who}: invalid trigger name (letters, digits and _ only; not starting with a digit) -> XS error 0272")
        if name in seen:
            errors.append(f"{who}: same name as trigger {seen[name]}")
        seen[name] = t["id"]
        if sum(c["nombre"] == "Timer" for c in t["condiciones"]) > 1:
            warnings.append(f"{who}: several Timer conditions; they all just have to be true, it does not repeat")
        for e, is_effect in [(c, False) for c in t["condiciones"]] + [(x, True) for x in t["efectos"]]:
            label = f"{who} > {e['nombre']}"
            par = {p["clave"]: values(p) for p in e["params"]}
            low = e["nombre"].lower()
            for p in e["params"]:
                for v in values(p):
                    if p["clave"] == "Op" and v not in OPS:
                        errors.append(f"{label}: operator '{v}' -> XS error 0172")
                    if any(ord(c) > 126 or c in '"\\\n\r' for c in v) and not re.search(r"\b(tr|kb|xs)[A-Z]\w*\(", v):
                        warnings.append(f"{label}: risky character in {p['clave']} (quotes, backslash, line break or non-ASCII): {v[:40]!r}")
                    if p["tipo"] == 4 and v and re.fullmatch(r"\d+", v) and v not in units and v not in created:
                        errors.append(f"{label}: unit {v} ({p['clave']}) does not exist")
                    if p["tipo"] == 4 and not v:
                        warnings.append(f"{label}: no unit chosen in {p['clave']}")
                    if p["clave"] == "SrcArmy" and v and v not in army_keys:
                        errors.append(f"{label}: army {v} does not exist")
                    if p["tipo"] == 13 and v and v not in protos:
                        errors.append(f"{label}: unknown unit type {v}")
                    if p["clave"] in ("EventID", "Event") and re.fullmatch(r"\d+", v):
                        if int(v) not in by_id:
                            errors.append(f"{label}: points to trigger {v}, which does not exist")
                        elif LINKS.get(low, True):
                            fired.add(int(v))
            if low == "activate trigger":
                warnings.append(f"{label}: Activate Trigger has been unreliable; use Fire Event")
            if low.startswith("objective :"):
                objectives.setdefault(par["Objective"][0], set()).add(low.split(":")[1].strip())
            if e["nombre"] == "User Controls":
                modes["User Controls"].add(par["Active"][0])
            if e["nombre"] == "Cinematic Mode":
                modes["Cinematic Mode"].add(par.get("Active", par.get("Enter", ["?"]))[0])
            if e["nombre"] == "Play Dialog":
                blank = not par["Subtitle"][0].strip()
                dialog_close += blank
                dialog_open += not blank
    for t in triggers:
        if not t["activo"] and t["id"] not in fired:
            warnings.append(f"[{t['id']}] {t['nombre'].texto}: starts off and nothing fires it")
    heroes = {str(u["ref"]) for u in ed.unidades_colocadas(raw) if "explorer" in u["nombre"].lower()}
    watched = {v for t in triggers for c in t["condiciones"] if c["nombre"] == "Percent Damaged" for p in c["params"] if p["clave"] == "SrcObject" for v in values(p)}
    for t in triggers:
        for c in t["condiciones"]:
            if c["nombre"] == "Is Dead":
                only = {v for p in c["params"] if p["clave"] == "SrcObject" for v in values(p)} & heroes - watched
                if only:
                    warnings.append(f"[{t['id']}] {t['nombre'].texto}: explorer {sorted(only)} is knocked out, not killed; also check Percent Damaged >= 99")
    def effects(name):
        return [(t, {p["clave"]: values(p) for p in e["params"]}) for t in triggers for e in t["efectos"] if e["nombre"] == name]
    # triggers that point to each other but are never reached from an active one
    todo, reached = [t["id"] for t in triggers if t["activo"]], set()
    while todo:
        i = todo.pop()
        if i in reached:
            continue
        reached.add(i)
        for e in by_id[i]["efectos"]:
            if LINKS.get(e["nombre"].lower(), True):
                todo += [int(v) for p in e["params"] if p["clave"] in ("EventID", "Event") for v in values(p) if v.isdigit() and int(v) in by_id]
    for t in triggers:
        if t["id"] in fired and t["id"] not in reached:
            warnings.append(f"[{t['id']}] {t['nombre'].texto}: only fired by triggers that never run")
    written = {par["QVName"][0] for name in ("Quest Var Set", "Quest Var Modify") for _t, par in effects(name)}
    for t in triggers:
        for c in t["condiciones"]:
            if c["nombre"] == "Quest Var Check":
                par = {p["clave"]: values(p) for p in c["params"]}
                if par["QuestVar"][0] not in written:
                    warnings.append(f"[{t['id']}] {t['nombre'].texto}: variable {par['QuestVar'][0]} is checked but never set, so it is always 0")
    tracks = {x["nombre"] for x in ed.seguimientos_camara(raw)}
    for t, par in effects("Camera Track"):
        if par["TrackName"][0] not in tracks:
            errors.append(f"[{t['id']}] {t['nombre'].texto}: camera track '{par['TrackName'][0]}' does not exist")
    fog = {par["Fog"][0] for _t, par in effects("Render Fog/Black Map")}
    if fog == {"false"} and not cinematic:
        warnings.append("the fog of war is switched off and never back on")
    if modes["User Controls"] == {"false"}:
        errors.append("User Controls is switched off and never back on")
    if modes["Cinematic Mode"]:
        if not cinematic:
            errors.append("Cinematic Mode in a playable scenario hides the minimap and menus; use User Controls")
        if modes["Cinematic Mode"] == {"true"}:
            errors.append("Cinematic Mode is switched on and never off")
    if dialog_open and not dialog_close and not modes["Cinematic Mode"]:
        warnings.append("no Play Dialog with a single space: the last dialogue box stays on screen")
    try:
        for o in ed.leer_objetivos(raw)["objetivos"]:
            done = objectives.get(str(o["id"]), set())
            if "complete" not in done:
                warnings.append(f"objective {o['id']} '{o['nombre'].texto}' is never completed")
            if done & {"show", "discover"} and not {"show", "discover"} <= done:
                warnings.append(f"objective {o['id']} '{o['nombre'].texto}': use Show and Discover together")
    except (ValueError, ed.ErrorTriggers) as x:
        warnings.append(f"objectives not readable: {x}")
    names = {e["nombre"] for t in triggers for e in t["efectos"]}
    for n in ("You Win", "You Lose"):
        if n not in names and not cinematic:
            warnings.append(f"no '{n}' effect: check how the scenario ends")
    return errors, warnings


def contents(path):
    """{trigger name: its conditions and effects}, with links written as names so that ids do not matter."""
    triggers = ed.leer_triggers(ed.leer_escenario(path))["triggers"]
    names = {str(t["id"]): t["nombre"].texto for t in triggers}
    out = {}
    for t in triggers:
        out[t["nombre"].texto] = [bool(t["activo"])] + [
            (e["nombre"], [(p["clave"], [names.get(v, v) if p["clave"] in ("EventID", "Event") else v for v in values(p)]) for p in e["params"]])
            for e in t["condiciones"] + t["efectos"]]
    return out


def compare(old, new):
    a, b = contents(old), contents(new)
    print("changed:", ", ".join(n for n in b if n in a and a[n] != b[n]) or "none")
    print("new:    ", ", ".join(n for n in b if n not in a) or "none")
    print("removed:", ", ".join(n for n in a if n not in b) or "none")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) not in (1, 2):
        print(__doc__)
        return 2
    errors, warnings = check(args[0], "--cinematic" in sys.argv)
    for w in warnings:
        print("warning:", w)
    for e in errors:
        print("ERROR:  ", e)
    if len(args) == 2:
        print()
        compare(args[1], args[0])
    print(f"\n{len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
