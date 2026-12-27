"""Limpia los «catálogos» de un escenario .age3Yscn para que cargue sin mods que ya no se usan.

Un escenario guarda una foto de lo que había en el juego al guardarlo:
  - SH: lista de civilizaciones (con su ciudad natal y mazos);
  - PT: lista de unidades (protos); el índice es el «tipo» de cada unidad colocada (Z1);
  - TM ×3: tipos de unidad, tecnologías y poderes.
Si el escenario se guardó con mods de civilizaciones (Korean, Argentina, Gran Colombia, Hungarian…),
esas listas los nombran y el juego da «error al cargar» en un PC sin esos mods.

Este script toma como referencia un escenario guardado SOLO con los mods que se van a exigir
y genera:
  - variante A: solo la lista de civilizaciones (SH) sin las civs que no existen en la referencia;
    las civs cuyo mazo nombra tecnologías inexistentes se cambian por la entrada de la referencia;
  - variante B: A + las cuatro tablas (PT y TM) copiadas de la referencia, con el tipo de cada
    unidad colocada reasignado por nombre y el número de protos de la cabecera FH actualizado.
No modifica el archivo original. Comprueba el resultado volviéndolo a leer.

Uso:
  python clean_catalogs.py <escenario> <referencia> <carpeta_salida> [--tables]
La variante B solo se genera con --tables; con la A basta en los casos probados en el juego.

English: a scenario stores the list of civilizations of every mod that was active when it was saved, and
fails to load on PCs without them. This removes the ones missing from a reference scenario, which must be
saved with only the mods you will require. Use the "A" output. Part of aoe3-scenarios, by DaferLopez.
"""
import os
import re
import struct
import sys
import zlib

FIRMA = b"l33t"


# ---------------------------------------------------------------- contenedor
def leer(ruta):
    datos = open(ruta, "rb").read()
    if datos[:4] != FIRMA:
        raise ValueError(f"{ruta}: no empieza con 'l33t'")
    return zlib.decompress(datos[8:])


def escribir(ruta, raw):
    cuerpo = FIRMA + struct.pack("<I", len(raw)) + zlib.compress(raw, 6)
    crc = zlib.crc32(cuerpo + b"\x00\x00\x00\x00") & 0xFFFFFFFF
    with open(ruta, "wb") as f:
        f.write(cuerpo + struct.pack("<I", crc))


def u32(d, p):
    return struct.unpack_from("<I", d, p)[0]


def imprimible(d, p):
    return 32 < d[p] < 127 and 32 < d[p + 1] < 127


# ---------------------------------------------------------------- estructura
def hijos(d, ini, fin):
    """Bloques consecutivos etiqueta(2) + u32 tamaño entre ini y fin."""
    out, p = [], ini
    while p + 6 <= fin and imprimible(d, p):
        s = u32(d, p + 2)
        if p + 6 + s > fin:
            break
        out.append((d[p:p + 2], p, s))
        p += 6 + s
    return out, p


def bloques_superiores(d):
    """Hijos de BG (empiezan tras BG + tamaño + u32 versión)."""
    out, p = hijos(d, 10, len(d) - 1)
    return {e.decode(): (p, s) for e, p, s in out}, out


def hijos_j1(d):
    sup, _ = bloques_superiores(d)
    j1, s = sup["J1"]
    out, p = hijos(d, j1 + 10, j1 + 6 + s)
    if p != j1 + 6 + s:
        raise ValueError("J1 no se pudo recorrer completo")
    return j1, out


def lista_civs(d):
    """Bloque SH: [(nombre, ini, fin)]."""
    sup, _ = bloques_superiores(d)
    p, s = sup["SH"]
    n, q, fin, ent = u32(d, p + 14), p + 18, p + 6 + s, []
    for _ in range(n):
        if d[q:q + 2] != b"SH":
            raise ValueError("SH interno inesperado")
        largo = 6 + u32(d, q + 2)
        ln = u32(d, q + 10)
        ent.append((d[q + 14:q + 14 + 2 * ln].decode("utf-16-le").rstrip("\x00"), q, q + largo))
        q += largo
    if q != fin:
        raise ValueError("SH no cuadra")
    return p, ent


def tabla(d, p):
    """Tabla PT/TM en p: (nombres, fin)."""
    n, q, nombres = u32(d, p + 10), p + 14, []
    for _ in range(n):
        ln = u32(d, q)
        nombres.append(d[q + 4:q + 3 + ln].decode("latin-1"))
        q += 4 + ln
    if q != p + 6 + u32(d, p + 2):
        raise ValueError("tabla que no cuadra")
    return nombres, q


def tablas(d):
    _, kids = hijos_j1(d)
    return [(e, p, s) for e, p, s in kids if e in (b"PT", b"TM")]


def unidades(d):
    """Posiciones de los dos u32 «tipo» de cada unidad colocada (Z1)."""
    _, kids = hijos_j1(d)
    z = [p for e, p, s in kids if e == b"Z1"][0]
    fin, n, p = z + 6 + u32(d, z + 2), u32(d, z + 6), z + 15
    res = []
    for i in range(n):
        if d[p:p + 2] != b"H1" or d[p + 6:p + 8] != b"EN":
            raise ValueError(f"unidad {i}: registro inesperado")
        e, fin_h = p + 12, p + 6 + u32(d, p + 2)
        un = e + u32(d, p + 8)
        if d[un:un + 2] != b"UN":
            un += 1
            if d[un:un + 2] != b"UN":
                raise ValueError(f"unidad {i}: sin UN")
        t = un + 6 + u32(d, un + 2)
        # En algunos registros (puestos comerciales con referencia de 5 cifras) va un u32 extra
        # antes del tipo (p. ej. 300002): en ese caso el tipo es el siguiente u32.
        if u32(d, t) > 65535:
            t += 4
        res.append(t)
        if i == n - 1:
            break
        p = d.find(b"H1", fin_h, min(fin, fin_h + 65536))
        while p >= 0 and d[p + 6:p + 8] != b"EN":
            p = d.find(b"H1", p + 1, min(fin, fin_h + 65536))
        if p < 0:
            raise ValueError("no encuentro la siguiente unidad")
    return res


# ---------------------------------------------------------------- reconstrucción
def reemplazar(d, cambios):
    """cambios = [(ini, fin, bytes)] sin solaparse. Devuelve bytes nuevos y función de remapeo."""
    cambios = sorted(cambios)
    out, cur, mapa = bytearray(), 0, []
    for ini, fin, b in cambios:
        mapa.append((cur, ini, len(out)))
        out += d[cur:ini]
        out += b
        cur = fin
    mapa.append((cur, len(d), len(out)))
    out += d[cur:]

    def nueva_pos(p):
        for a, b, n in mapa:
            if a <= p < b:
                return n + (p - a)
        raise ValueError(f"posición {p} dentro de un cambio")
    return out, nueva_pos


def limpiar(orig, ref, con_tablas):
    sup_o, _ = bloques_superiores(orig)
    sup_r, _ = bloques_superiores(ref)
    tecnos_ref = set(tabla(ref, tablas(ref)[2][1])[0])
    civs_ref = {n: (i, f) for n, i, f in lista_civs(ref)[1]}
    tecnos_orig = set(tabla(orig, tablas(orig)[2][1])[0])
    faltan_tec = tecnos_orig - tecnos_ref
    informe = []

    # --- SH
    p_sh, civs = lista_civs(orig)
    cuerpo = bytearray()
    n = 0
    for nombre, i, f in civs:
        if nombre not in civs_ref:
            informe.append(f"civ quitada de la lista: {nombre}")
            continue
        entrada = orig[i:f]
        texto = entrada.decode("utf-16-le", "ignore") + entrada.decode("latin-1")
        malas = sorted({t for t in faltan_tec if re.search(r"(?<![A-Za-z0-9_])" + re.escape(t) + r"(?![A-Za-z0-9_])", texto)})
        if malas:
            ri, rf = civs_ref[nombre]
            entrada = ref[ri:rf]
            informe.append(f"civ {nombre}: mazo con {len(malas)} cartas de mods ausentes ({', '.join(malas[:6])}…) → entrada de la referencia")
        cuerpo += entrada
        n += 1
    cab = orig[p_sh + 6:p_sh + 14] + struct.pack("<I", n)
    nuevo_sh = b"SH" + struct.pack("<I", len(cab) + len(cuerpo)) + cab + bytes(cuerpo)
    cambios = [(p_sh, p_sh + 6 + sup_o["SH"][1], nuevo_sh)]

    j1, _ = hijos_j1(orig)
    if con_tablas:
        to, tr = tablas(orig), tablas(ref)
        if [e for e, _, _ in to] != [e for e, _, _ in tr]:
            raise ValueError("las tablas no coinciden en orden")
        protos_o = tabla(orig, to[0][1])[0]
        protos_r = tabla(ref, tr[0][1])[0]
        idx_r = {nm: k for k, nm in enumerate(protos_r)}
        # unidades: tipo viejo -> tipo nuevo
        pos_tipos = unidades(orig)
        tipos_nuevos = []
        for t in pos_tipos:
            viejo = u32(orig, t)
            nombre = protos_o[viejo]
            if nombre not in idx_r:
                raise ValueError(f"una unidad colocada es '{nombre}', que no existe en la referencia")
            tipos_nuevos.append((t, idx_r[nombre]))
        for (e, po, so), (_, pr, sr) in zip(to, tr):
            cambios.append((po, po + 6 + so, ref[pr:pr + 6 + sr]))
        informe.append(f"tablas PT/TM copiadas de la referencia ({len(protos_o)} → {len(protos_r)} protos); "
                       f"{len(pos_tipos)} unidades reasignadas por nombre")

    nuevo, np_ = reemplazar(orig, cambios)
    delta = len(nuevo) - len(orig)
    # tamaños: BG (todo), J1 (si cambiaron tablas)
    struct.pack_into("<I", nuevo, 2, len(nuevo) - 7)
    if con_tablas:
        dj = sum(len(b) - (f - i) for i, f, b in cambios if i > j1)
        pj = np_(j1)
        struct.pack_into("<I", nuevo, pj + 2, u32(orig, j1 + 2) + dj)
        for t, v in tipos_nuevos:
            pt = np_(t)
            struct.pack_into("<I", nuevo, pt, v)
            if u32(orig, t + 4) == u32(orig, t):        # el tipo va repetido
                struct.pack_into("<I", nuevo, pt + 4, v)
        # cabecera FH: número de protos
        fh = 10
        n_old = len(tabla(orig, tablas(orig)[0][1])[0])
        fh_fin = fh + 6 + u32(orig, fh + 2)
        k = orig.find(struct.pack("<I", n_old), fh, fh_fin)
        if k >= 0:
            struct.pack_into("<I", nuevo, np_(k), len(protos_r))
    return bytes(nuevo), informe, delta


def verificar(nuevo, orig, ref, con_tablas):
    bloques_superiores(nuevo)
    j1, _ = hijos_j1(nuevo)
    civs = [n for n, _, _ in lista_civs(nuevo)[1]]
    civs_ref = {n for n, _, _ in lista_civs(ref)[1]}
    assert all(c in civs_ref for c in civs), "quedan civs que no existen"
    if con_tablas:
        po = tabla(orig, tablas(orig)[0][1])[0]
        pn = tabla(nuevo, tablas(nuevo)[0][1])[0]
        a = [po[u32(orig, t)] for t in unidades(orig)]
        b = [pn[u32(nuevo, t)] for t in unidades(nuevo)]
        assert a == b, "las unidades no quedaron con el mismo tipo"
    return len(civs)


def main(argv):
    full = "--tables" in argv
    argv = [a for a in argv if a != "--tables"]
    if len(argv) != 4:
        print(__doc__)
        return 1
    ruta, ruta_ref, salida = argv[1:]
    orig, ref = leer(ruta), leer(ruta_ref)
    base = os.path.splitext(os.path.basename(ruta))[0]
    os.makedirs(salida, exist_ok=True)
    for letra, con in (("A", False), ("B", True)) if full else (("A", False),):
        nuevo, informe, delta = limpiar(orig, ref, con)
        n = verificar(nuevo, orig, ref, con)
        destino = os.path.join(salida, f"{base} {letra}.age3Yscn")
        escribir(destino, nuevo)
        assert leer(destino) == nuevo
        print(f"{destino}: {n} civs, {delta:+} bytes")
        for linea in informe:
            print("   ", linea)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
