#!/usr/bin/env python3
"""Prints what a scenario contains. Usage: python inspect_scenario.py MAP.age3Yscn [--units] [--triggers] [--proto NAME]"""
import argparse
from collections import Counter
from scenario_kit import ed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario")
    ap.add_argument("--units", action="store_true", help="list every placed unit (can be long)")
    ap.add_argument("--proto", help="list only units whose type contains this text")
    ap.add_argument("--triggers", action="store_true", help="list conditions and effects of each trigger")
    a = ap.parse_args()
    raw = ed.leer_escenario(a.scenario)
    m = ed.leer_mapa(raw)
    t, units = m["terreno"], m["unidades"]
    if t:
        print(f"map: {t['ancho']*t['metros']:.0f} x {t['alto']*t['metros']:.0f} m, {len(units)} units, {m['n_protos']} known unit types")
    for p in sorted({u["jugador"] for u in units}):
        c = Counter(u["nombre"] for u in units if u["jugador"] == p)
        print(f"player {p}: " + ", ".join(f"{n} {k}" for k, n in c.most_common(25)) + (" ..." if len(c) > 25 else ""))
    if a.units or a.proto:
        print("\nref (triggers) | id (armies) | player | type | x, z")
        for u in units:
            if not a.proto or a.proto.lower() in u["nombre"].lower():
                print(u["ref"], "|", u["id"], "|", u["jugador"], "|", u["nombre"], "|", f"{u['x']}, {u['z']}")
    print("\narmies:", [(f"{e['jugador']},{e['id']}", e["nombre"], len(e["unidades"])) for e in ed.leer_ejercitos(raw) if not e["seleccion"]])
    print("camera tracks:", [(s["nombre"], s["ms"]) for s in ed.seguimientos_camara(raw)])
    try:
        om = ed.leer_objetivos(raw)
        print("title:", om["titulo"].texto)
        for o in om["objetivos"]:
            print(f"objective {o['id']}: {o['nombre'].texto} | {o['texto'].texto} | hint: {o['pista'].texto}")
    except (ValueError, ed.ErrorTriggers) as e:
        print("objectives:", e)
    tr = ed.leer_triggers(raw)
    print(f"\ntriggers: {len(tr['triggers'])} (format {tr['version']}) {tr['mensaje']}")
    where = {i: g["nombre"] for g in ed.grupos_de(raw) for i in g["ids"]} if tr["version"] == 10 else {}
    for x in tr["triggers"]:
        print(f"[{where.get(x['id'], '-')}] {x['id']} {x['nombre'].texto} {'ON' if x['activo'] else 'off'}")
        if a.triggers:
            for kind, es in (("if", x["condiciones"]), ("do", x["efectos"])):
                for e in es:
                    print("     ", kind, e["nombre"], {p["clave"]: p["valor"].texto for p in e["params"] if p.get("valor")})


if __name__ == "__main__":
    main()
