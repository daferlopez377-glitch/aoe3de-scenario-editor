#!/usr/bin/env python3
"""scenario_kit: small, readable layer over aoe3_scenario_editor.py for building AoE3 DE scenarios.

    from scenario_kit import Scenario
    s = Scenario("My map.age3Yscn")
    win = s.trigger("Victory", "3 End", [s.timer(1)], [s.eff("You Win", DirectToMenu="false")])
    s.trigger("Start", "1 Intro", [s.timer(5)], [s.fire(win)], active=True)
    s.save("My map v2.age3Yscn")

Triggers that others fire need their id first, so create them from last to first (or use s.add later).
New triggers are kept in memory and written in one go when they are needed (s.save, s.raw, s.triggers):
hundreds of triggers take seconds instead of minutes.
Only the Python standard library is needed. Part of aoe3-scenarios, by DaferLopez. MIT License.
"""
import json
import math
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import aoe3_scenario_editor as ed  # noqa: E402

LIBRARY = json.load(open(os.path.join(HERE, "trigger_library.json"), encoding="utf-8"))
UNIT_PARAM, EVENT_PARAM = 4, 8                 # list of unit refs; id of a trigger
REQUIRED = {4, 5, 6, 9, 13, 17, 18, 25}         # units, location, player, camera track, unit type, army, camera, objective


class Group(list):
    """Several effects that travel together (for example a dialogue line plus its highlight)."""


def _entry(kind, name, values):
    key = f"{kind}|{name}"
    if key not in LIBRARY:
        near = [k[2:] for k in LIBRARY if k[0] == kind and name.lower() in k.lower()]
        raise KeyError(f"unknown {'effect' if kind == 'E' else 'condition'}: {name!r}. Similar: {near}")
    rec = LIBRARY[key]
    if "hex" not in rec:
        raise KeyError(f"{name!r} is reference-only: there is no byte template for it")
    data, is_effect = bytes.fromhex(rec["hex"]), kind == "E"
    types = {p["key"]: p["type"] for p in rec["params"]}
    unknown = set(values) - set(types)
    if unknown:
        raise KeyError(f"{name!r} has no parameter {sorted(unknown)}; it has {list(types)}")
    # The templates carry leftover example values: never let one through for something that matters.
    links = name in ("Fire Event", "Disable Trigger", "Activate Trigger")
    missing = [k for k, t in types.items() if k not in values and (t in REQUIRED or (t == EVENT_PARAM and links))]
    if missing:
        raise ValueError(f"{name!r}: missing {missing}. All its parameters: {list(types)}")
    values = {**{k: -1 for k, t in types.items() if t == EVENT_PARAM}, **values}
    simple = {}
    for k, v in values.items():
        if types[k] == UNIT_PARAM:
            refs = v if isinstance(v, (list, tuple, set)) else [v]
            data = ed.plantilla_con_unidades(data, is_effect, k, [str(r) for r in refs])
        else:
            simple[k] = ("true" if v else "false") if isinstance(v, bool) else str(v)
    if simple:
        data = ed.plantilla_con_valores(data, is_effect, simple)
    return data


def _rotation(heading, tilt):
    """Camera rotation. heading: degrees, 0 looks towards +z and 90 towards +x. tilt: degrees downwards."""
    a, b = math.radians(heading) / 2, math.radians(tilt) / 2
    return math.cos(a) * math.sin(b), math.sin(a) * math.cos(b), -math.sin(a) * math.sin(b), math.cos(a) * math.cos(b)


class Scenario:
    def __init__(self, path):
        self._raw = ed.leer_escenario(path)
        self._new, self._next_id, self._next_slot, self._new_groups = {}, None, 0, {}
        ok, why = ed.estructura_editable(self.raw)
        if not ok:
            raise ValueError(f"cannot edit the triggers ({why}). Open the scenario in the game's editor, save it and retry.")
        self.terrain = ed.leer_mapa(self.raw)["terreno"]
        self._groups = {g["nombre"]: g["id"] for g in ed.grupos_de(self.raw)}
        self.refresh_units()

    # ---- the file, and the triggers still in memory --------------------
    @property
    def raw(self):
        """The scenario's bytes. Reading it writes the pending triggers first."""
        self.flush()
        return self._raw

    @raw.setter
    def raw(self, data):
        if self._new or self._new_groups:
            raise RuntimeError("there are pending triggers: call flush() or read s.raw before replacing it")
        self._raw = data
        self._next_id = None

    def _begin(self):
        if self._next_id is None:
            st = ed._estructura_triggers(self._raw)
            self._next_id = ed._id_libre(st)
            self._next_slot = ed._slot_libre(st)
            self._next_group = max([st["sig_grupo"]] + [g["gid"] + 1 for g in st["grupos"]])
            self._names = {t["nombre"] for t in st["triggers"]}

    def _rewrite(self, drop=()):
        """Writes the whole trigger block once: the triggers in the file (minus `drop`) plus the pending ones."""
        raw, u = self._raw, ed._u32b
        st = ed._estructura_triggers(raw)
        kept = [raw[t["ini"]:t["fin"]] for t in st["triggers"] if t["id"] not in drop]
        for tid, t in self._new.items():
            kept.append(u(7) + u(tid) + u(t["group"]) + u(4) + ed.codificar("w", t["name"]) + struct.pack("<i", t["slot"])
                        + bytes([0, t["active"], 0, 0, 0, 0, 0, 0, 0])
                        + u(len(t["c"])) + b"".join(t["c"]) + u(len(t["e"])) + b"".join(t["e"]))
        groups = [(g["gid"], raw[g["ini"]:g["n_pos"]], [i for i in g["ids"] if i not in drop]) for g in st["grupos"]]
        groups += [(gid, u(1) + u(gid) + ed.codificar("a", name), []) for name, gid in self._new_groups.items()]
        members = {gid: ids for gid, _head, ids in groups}
        for tid, t in self._new.items():
            members[t["group"]].append(tid)
        block = b"".join(kept) + u(len(groups)) + b"".join(h + u(len(ids)) + b"".join(u(i) for i in ids) for _g, h, ids in groups)
        patches = [(st["cuenta_pos"], len(kept))]
        if self._next_id is not None:
            patches += [(st["sig_id_pos"], max(st["sig_id"], self._next_id)), (st["sig_slot_pos"], max(st["sig_slot"], self._next_slot)),
                        (st["sig_grupo_pos"], max(st["sig_grupo"], self._next_group))]
        out, _ = ed._splice(raw, [(st["cuenta_pos"] + 4, st["final"], block)], patches)
        ed._verificar_resultado(out, len(kept))
        self._raw, self._new, self._new_groups = out, {}, {}

    def flush(self):
        if self._new or self._new_groups:
            self._rewrite()

    # ---- reading -------------------------------------------------------
    def refresh_units(self):
        """Placed units: {'id' (for armies), 'ref' (for triggers), 'jugador' (player), 'nombre' (proto), 'x','y','z'}."""
        self.units = ed.unidades_colocadas(self.raw)
        self.by_ref = {u["ref"]: u for u in self.units if u["ref"] is not None}

    def find(self, proto=None, player=None, near=None, radius=None):
        out = [u for u in self.units if (proto is None or u["nombre"] == proto) and (player is None or u["jugador"] == player)]
        if near is not None:
            d = lambda u: ((u["x"] - near[0]) ** 2 + (u["z"] - near[1]) ** 2) ** 0.5  # noqa: E731
            out = sorted((u for u in out if radius is None or d(u) <= radius), key=d)
        return out

    def ref(self, proto, player=None):
        """Trigger ref of the only unit of that type; fails if there are none or several."""
        f = self.find(proto, player)
        if len(f) != 1:
            raise ValueError(f"{proto}: expected exactly one, found {[(u['ref'], u['jugador'], u['x'], u['z']) for u in f]}")
        return f[0]["ref"]

    def point(self, x, z):
        """'x, y, z' text for any location parameter, with the real terrain height."""
        return f"{x:.2f}, {ed.altura_en(self.terrain, x, z):.2f}, {z:.2f}"

    def is_water(self, x, z):
        t = self.terrain
        i, j = int(x / t["metros"]), int(z / t["metros"])
        return t["agua"][i * t["alto"] + j] != 255

    def triggers(self):
        return ed.leer_triggers(self.raw)["triggers"]

    def camera_tracks(self):
        return [t["nombre"] for t in ed.seguimientos_camara(self.raw)]

    # ---- conditions and effects ----------------------------------------
    def cond(self, name, **values):
        return _entry("C", name, values)

    def eff(self, name, **values):
        return _entry("E", name, values)

    def timer(self, seconds):
        return self.cond("Timer", Param1=int(seconds))

    def fire(self, trigger_id):
        return self.eff("Fire Event", EventID=trigger_id)

    def disable(self, trigger_id):
        """Not reliable alone: pair it with a switch (see set_var / var_is)."""
        return self.eff("Disable Trigger", EventID=trigger_id)

    def set_var(self, name, value):
        return self.eff("Quest Var Set", QVName=name, Value=value)

    def add_var(self, name, value=1):
        return self.eff("Quest Var Modify", QVName=name, Oper="+", Value=value)

    def var_is(self, name, value, op="=="):
        return self.cond("Quest Var Check", QuestVar=name, Op=op, Value=value)

    def controls(self, on):
        return self.eff("User Controls", Active=on)

    def say(self, text, portrait="", speaker=None, seconds=None):
        """One dialogue line; highlights the speaker's unit if its ref is given."""
        out = Group([self.eff("Play Dialog", Sound="default", EventID=-1, Ignore=False, Subtitle=text, Portrait=portrait)])
        if speaker is not None:
            out.append(self.eff("Highlight Units", SrcObject=speaker, Duration=seconds or ed.segundos_lectura(text)))
        return out

    def close_dialog(self):
        return self.say(" ")

    def camera(self, x, z, height=55):
        """Instant cut to the game's normal camera angle, looking at (x, z)."""
        k = height * 0.482245 / 0.731354
        return self.eff("Camera Cut", CameraInfo=f"vector({x-k:.1f},{height+ed.altura_en(self.terrain, x, z):.1f},{z-k:.1f}), "
                        "vector(0.482245,-0.731354,0.482245), vector(0.517145,0.681998,0.517145), vector(0.707107,0.000000,-0.707107)")

    # ---- building ------------------------------------------------------
    def group(self, name):
        if name not in self._groups:
            self._begin()
            name = ed._validar_nombre_grupo({"grupos": [{"nombre": n, "gid": g} for n, g in self._groups.items()]}, name)
            self._groups[name] = self._new_groups[name] = self._next_group
            self._next_group += 1
        return self._groups[name]

    def trigger(self, name, group, conditions=(), effects=(), active=False):
        """Creates a trigger and returns its id. Inactive by default: something must fire it."""
        gid = self.group(group)
        self._begin()
        ed.validar_nombre_trigger(name)
        if name in self._names:
            raise ValueError(f"there is already a trigger called {name!r}")
        tid, slot = self._next_id, -1
        if not active:
            slot = self._next_slot
            self._next_slot += 1
        self._next_id += 1
        self._names.add(name)
        self._new[tid] = {"name": name, "group": gid, "slot": slot, "active": 1 if active else 0, "c": [], "e": []}
        for c in conditions:
            self._put(tid, False, c)
        self.add(tid, effects)
        return tid

    def _put(self, tid, is_effect, data):
        if tid not in self._new:                    # already in the file
            self.flush()
            self._raw, _ = ed.agregar_entrada(self._raw, tid, is_effect, data)
            return
        _info, end = ed._t_entrada(data + b"\0" * 8, 0, is_effect, [])
        if end != len(data):
            raise ValueError(f"trigger {self._new[tid]['name']}: damaged {'effect' if is_effect else 'condition'} block")
        self._new[tid]["e" if is_effect else "c"].append(data)

    def add(self, trigger_id, effects):
        for e in effects:
            for x in (e if isinstance(e, Group) else [e]):
                self._put(trigger_id, True, x)

    def conversation(self, base, group, lines, then=(), delay=1):
        """lines = [(text, portrait, speaker_ref or None)]. Each line waits until the previous one can be read.
        `then` = effects that run when the last box closes. Returns the id of the first trigger (fire it)."""
        nxt = self.trigger(f"{base}_End", group, [self.timer(ed.segundos_lectura(lines[-1][0]))], [self.close_dialog()] + list(then))
        for i in range(len(lines) - 1, -1, -1):
            wait = ed.segundos_lectura(lines[i - 1][0]) if i else delay
            nxt = self.trigger(f"{base}_{i+1}", group, [self.timer(wait)], [self.say(*lines[i]), self.fire(nxt)])
        return nxt

    def objective(self, name, text, hint="", primary=True):
        """Hidden objective; returns its id. Use show_objective / complete_objective as effects."""
        self._raw, _, oid = ed.crear_objetivo(self._raw, name)
        for field, value in (("texto", text), ("pista", hint)):
            if value:
                o = next(o for o in ed.leer_objetivos(self._raw)["objetivos"] if o["id"] == oid)
                self._raw = ed.aplicar_cambios(self._raw, [(o[field], value)])
        self._raw, _ = ed.cambiar_banderas_objetivo(self._raw, oid, visible=False, principal=primary)
        return oid

    def show_objective(self, oid):
        return Group([self.eff("Objective : Show", Objective=oid), self.eff("Objective : Discover", Objective=oid, PlaySound=True)])

    def complete_objective(self, oid, hide=True):
        out = Group([self.eff("Objective : Complete", Objective=oid, ForceComplete=False, PlaySound=True)])
        if hide:
            out.insert(0, self.eff("Objective : Hide", Objective=oid))
        return out

    def army(self, player, name, units=()):
        """Creates an army and returns 'player,id'. `units` are refs of placed units (converted to ids here)."""
        self._raw, _, aid = ed.crear_ejercito(self._raw, player, name)
        if units:
            self._raw, _ = ed.poner_unidades_ejercito(self._raw, player, aid, [self.by_ref[r]["id"] for r in units])
        return f"{player},{aid}"

    def spawn(self, army, x, z, troops, heading=0):
        """troops = [(proto, count)]. The first one empties the army, the rest are added."""
        return Group(self.eff("Army Deploy", SrcArmy=army, ProtoName=p, Location=self.point(x, z), Count=n, Heading=heading, Clear=i == 0)
                     for i, (p, n) in enumerate(troops))

    def march(self, army, x, z, attack=True, run=False):
        return self.eff("Army Move", SrcArmy=army, DstPoint=self.point(x, z), EventID=-1, AttackMove=attack, Run=run, RunSpeed="1.0")

    def send(self, army, x, z, plan, attack=True, reach=50, priority=100):
        """Moves an army of a computer player and makes it stay: without the plan, its AI can cancel the move.
        Use a new plan name each time, and end the previous plan first with stop_plan."""
        return Group([self.march(army, x, z, attack=attack),
                      self.eff("AI Create Defend Plan", SrcArmy=army, PlanName=plan, Area=self.point(x, z), EngageRange=reach,
                               EvaluationFrequency=5, GatherDistance=20, Priority=priority)])

    def stop_plan(self, player, plan):
        return self.eff("AI Kill Plan", Player=player, PlanName=plan)

    def diplomacy(self, a, b, status):
        """status = Ally, Neutral or Enemy, in both directions."""
        return Group([self.eff("Diplomacy", Player1=a, Status=status, Player2=b), self.eff("Diplomacy", Player1=b, Status=status, Player2=a)])

    def lose_if_falls(self, ref, group, won="Won", lost="Lost", then=()):
        """Defeat when a hero dies OR is knocked out: explorers and heroes fall unconscious, so Is Dead alone
        never happens. Set both variables to 0 at the start, and `won` to 1 when the player wins."""
        ids = []
        for name, condition in (("Dead", self.cond("Is Dead", SrcObject=ref)), ("Down", self.cond("Percent Damaged", SrcObject=ref, Op=">=", Percent=99))):
            ids.append(self.trigger(f"Lose_{ref}_{name}", group, [condition, self.var_is(won, 0), self.var_is(lost, 0)],
                                    [self.set_var(lost, 1)] + list(then) + [self.eff("You Lose")], active=True))
        return ids

    def clear_triggers(self, groups=None):
        """Removes every trigger (or only those in the named groups): regenerate on top of an edited map."""
        self.flush()
        drop = {i for g in ed.grupos_de(self._raw) if groups is None or g["nombre"] in groups for i in g["ids"]}
        if groups is None:
            drop |= {t["id"] for t in ed._estructura_triggers(self._raw)["triggers"]}
        if drop:
            self._rewrite(drop)
        self._next_id = None

    # ---- cameras -------------------------------------------------------
    def shot(self, x, y, z, heading, tilt):
        """Instant cut to any camera position. y is the real height; see _rotation for the angles."""
        a, b, c, w = _rotation(heading, tilt)
        v = lambda t: "vector(" + ",".join(f"{k:.6f}" for k in t) + ")"  # noqa: E731
        return self.eff("Camera Cut", CameraInfo=", ".join((
            v((x, y, z)), v((2 * (a * c + w * b), 2 * (b * c - w * a), 1 - 2 * (a * a + b * b))),
            v((2 * (a * b - w * c), 1 - 2 * (a * a + c * c), 2 * (b * c + w * a))),
            v((1 - 2 * (b * b + c * c), 2 * (a * b + w * c), 2 * (a * c - w * b))))))

    def play_track(self, name):
        if name not in self.camera_tracks():
            raise ValueError(f"no camera track called {name!r}; there are {self.camera_tracks()}")
        return self.eff("Camera Track", TrackName=name, EventID=-1, BlendWithGameCamera=False, BlendTime=0)

    def straight_track(self, name, start, end, seconds, heading=None, tilt=None, points=9):
        """Rewrites a camera track that already exists as a straight move at constant speed.
        start, end = (x, y, z). Without heading and tilt it keeps the angle of the track's first point.
        New tracks cannot be created: make one with two points in the editor and shape it here."""
        self.flush()
        raw, label = self._raw, name.encode("latin-1") + b"\0"
        p = raw.rfind(label)
        first = p + len(label)
        if name not in self.camera_tracks() or raw[first:first + 3] != b"BC4":
            raise ValueError(f"cannot find the points of the track {name!r}")
        size, old = 58, struct.unpack_from("<I", raw, p - 12)[0]
        if any(raw[first + size * i:first + size * i + 3] != b"BC4" for i in range(old)):
            raise ValueError(f"the points of {name!r} are not in the expected format")
        block = raw.rfind(b"CT", 0, p)
        length = lambda q: struct.unpack_from("<I", raw, q + 2)[0]  # noqa: E731
        while block > 0 and raw[block + 6 + length(block):block + 8 + length(block)] != b"CM":
            block = raw.rfind(b"CT", 0, block)
        if block <= 0:
            raise ValueError("cannot find the camera block")
        out = b""
        for i in range(points):
            t, b = i / (points - 1), bytearray(raw[first:first + size])
            struct.pack_into("<3f", b, 10, *[start[k] + (end[k] - start[k]) * t for k in range(3)])
            if heading is not None:
                struct.pack_into("<4f", b, 22, *_rotation(heading, 20 if tilt is None else tilt))
            struct.pack_into("<f", b, 38, 1000.0 * seconds * t)
            out += bytes(b)
        work = bytearray(raw)
        struct.pack_into("<I", work, block + 2, length(block) + size * (points - old))
        struct.pack_into("<I", work, p - 12, points)
        struct.pack_into("<f", work, p - 8, 1000.0 * seconds)
        new, _ = ed._splice(bytes(work), [(first, first + size * old, out)], [])
        n = struct.unpack_from("<I", new, block + 2)[0]
        if new[block + 6 + n:block + 8 + n] != b"CM":
            raise IOError(f"the track {name!r} was not written correctly")
        self._raw = new

    def change_speed(self, proto, player, delta):
        """Adds delta (m/s) to the speed of a unit type of one player, in this scenario only."""
        return self.eff("Modify Protounit", ProtoUnit=proto, PlayerID=player, Field=1, Delta=round(delta, 3))

    # ---- saving --------------------------------------------------------
    def set_active_player(self, player=1):
        """The player you control when testing is whoever was selected in the editor on the last save."""
        p = self.raw.rfind(b"PI\x04\x00\x00\x00")
        if p < 0 or len(self.raw) - p > 4096:
            return False
        b = bytearray(self.raw)
        struct.pack_into("<I", b, p + 6, player)
        self.raw = bytes(b)
        return True

    def save(self, path, active_player=1, overwrite=False):
        if os.path.exists(path) and not overwrite:
            raise FileExistsError(f"{path} already exists: save with a new version number")
        if active_player:
            self.set_active_player(active_player)
        ed.escribir_escenario(path, self.raw)
        if ed.leer_escenario(path) != self.raw:
            raise IOError("the saved file does not read back the same")
        return path


def valid_name(name):
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name))
