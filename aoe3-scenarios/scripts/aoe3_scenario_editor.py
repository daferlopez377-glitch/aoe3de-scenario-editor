#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AoE3 Scenario String Editor
===========================

Editor de textos para escenarios de Age of Empires III: Definitive Edition
(.age3Yscn). Permite:

  1. Pasar los textos del escenario a JSON (o editarlos en una interfaz gráfica).
  2. Editar el JSON con cualquier editor de texto / Excel / traductor.
  3. Volver a generar el archivo .age3Yscn que lee el juego.

Formato del archivo (según el análisis del escenario "3rd_Crusade_Solo"):
  - Bytes 0-3  : firma ASCII "l33t"
  - Bytes 4-7  : tamaño de los datos descomprimidos (uint32 little-endian)
  - Bytes 8..  : flujo zlib COMPLETO con los datos del escenario
  - Últimos 4  : trailer = CRC32 (polinomio estándar, igual que zlib.crc32) de
                 todo el archivo con esos 4 bytes puestos en cero, uint32
                 little-endian. El juego lo valida al cargar [verificado].
  - Los textos están guardados como [uint32 nº de caracteres][UTF-16LE]
    (cadenas "anchas", sin nulo final) o como [uint32 nº de bytes][8 bits + nulo]
    (cadenas "de 8 bits", experimentales).

Uso:
    python aoe3_scenario_editor.py                      -> abre la interfaz gráfica
    python aoe3_scenario_editor.py gui [escenario]
    python aoe3_scenario_editor.py info      ESC
    python aoe3_scenario_editor.py exportar  ESC [-o textos.json] [--todo] [--ascii] [--buscar PALABRA]
    python aoe3_scenario_editor.py importar  ESC textos.json [-o SALIDA] [--sobrescribir]
    python aoe3_scenario_editor.py probar    ESC            -> autopruebas de ida y vuelta

IMPORTANTE: trabaja siempre con una copia de seguridad del escenario original.
La edición cambia la longitud de los textos y el formato interno no está
documentado oficialmente: el comando "probar" valida la coherencia del archivo,
pero la prueba definitiva es abrir el resultado en el editor del juego.

Solo usa la biblioteca estándar de Python (la GUI usa tkinter).

Autor: DavidLopez  (by DavidLopez)
Versión 6: lectura y edición de `slot` y `activo` en la cabecera de cada trigger
(ver contexto v5, sección 7.8).
Versión 7 (contexto v12): lee también los triggers del formato antiguo (TR versión 9) y
las listas de varias unidades; arregla la lectura de PADUA (byte 01 tras «EventID») y de los
textos con botón «ID»; «activo» es un solo byte (antes se escribían 4 y se pisaba el +6);
mantiene el contador de «siguiente slot» (TR+22); la biblioteca guarda parámetros y XS.
Versión 7.1: grupos del juego (crear_grupo, renombrar_grupo, borrar_grupo, mover_a_grupo;
TR+26 = siguiente id de grupo), nuevo_trigger dentro de un grupo, plantilla_con_valores y
enlazar_fire_event.
Versión 7.3: objetivos (leer_objetivos, crear_objetivo, borrar_objetivo, cambiar_banderas_objetivo).
Versión 7.4: leer_objetivos guarda los ids de la tabla de textos (campañas oficiales) y ya no exige 0.
Versión 7.5: crear_conversacion (asistente), segundos_lectura, remapeo de cambios hechos en varios
pasos y plantilla_con_valores deja en 0 el id de tabla de los textos escritos a mano.
Versión 7.7: crear_receta (victoria por tiempo, derrota, oleadas, contador, cerrar diálogo).
Versión 7.8: resumen_importable e importar_triggers (copiar triggers de otro escenario).
Versión 8.1: leer_ejercitos (bloques KA de cada jugador; solo lectura).
Versión 8.2: crear_ejercito y poner_unidades_ejercito (bloques KB, P3, BP, PL, J1 y BG).
"""
from __future__ import annotations

# ---------------------------------------------------------------------------
# Autoría: este proyecto («Escribano de escenarios» para AoE3 DE) es obra de
# DavidLopez. Si lo compartes o lo modificas, conserva este crédito.
# ---------------------------------------------------------------------------
__author__ = "DavidLopez"
__version__ = "8.6"
AUTOR = "DavidLopez"

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import unicodedata
import zlib
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

FIRMA = b"l33t"
FORMATO_JSON = "aoe3-scenario-strings/1"
MAX_LONG = 5000          # longitud máxima aceptada para una cadena
NIVEL_ZLIB = 6           # el archivo original usa la cabecera zlib 78 9C (nivel por defecto)

# ---------------------------------------------------------------------------
# Lectura / escritura del contenedor
# ---------------------------------------------------------------------------


def leer_escenario(ruta: str) -> bytes:
    """Lee un .age3Yscn y devuelve los datos descomprimidos."""
    with open(ruta, "rb") as f:
        datos = f.read()
    if datos[:4] != FIRMA:
        raise ValueError("El archivo no empieza con la firma 'l33t': no parece un escenario de AoE3.")
    esperado = struct.unpack_from("<I", datos, 4)[0]
    raw = zlib.decompress(datos[8:])
    if len(raw) != esperado:
        print(f"Aviso: el tamaño descomprimido ({len(raw)}) no coincide con la cabecera ({esperado}).",
              file=sys.stderr)
    return raw


def calcular_trailer(sin_trailer: bytes) -> int:
    """CRC32 del archivo completo con los 4 bytes finales en cero."""
    return zlib.crc32(sin_trailer + b"\x00\x00\x00\x00") & 0xFFFFFFFF


def verificar_trailer(datos: bytes) -> bool:
    """True si los últimos 4 bytes coinciden con el CRC32 esperado."""
    if len(datos) < 12:
        return False
    guardado = struct.unpack_from("<I", datos, len(datos) - 4)[0]
    return guardado == calcular_trailer(datos[:-4])


def empaquetar(raw: bytes, nivel: int = NIVEL_ZLIB) -> bytes:
    """Convierte datos descomprimidos en el contenido de un .age3Yscn
    (cabecera + flujo zlib + trailer CRC32)."""
    cuerpo = FIRMA + struct.pack("<I", len(raw)) + zlib.compress(raw, nivel)
    return cuerpo + struct.pack("<I", calcular_trailer(cuerpo))


def escribir_escenario(ruta: str, raw: bytes) -> None:
    with open(ruta, "wb") as f:
        f.write(empaquetar(raw))


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# ---------------------------------------------------------------------------
# Detección de cadenas
# ---------------------------------------------------------------------------


@dataclass
class Cadena:
    offset: int          # posición del prefijo de longitud en los datos descomprimidos
    tipo: str            # 'w' = UTF-16LE sin nulo | 'a' = 8 bits con nulo final
    texto: str
    nbytes: int          # bytes que ocupa en el archivo (prefijo incluido)
    clase: str = "texto"  # 'texto' | 'tecnico' (se rellena en clasificar())

    @property
    def fin(self) -> int:
        return self.offset + self.nbytes


def _car_imprimible(c: int) -> bool:
    if c in (9, 10, 13, 0xA0):
        return True
    if c < 0x20 or 0x7F <= c < 0xA0 or 0xD800 <= c <= 0xDFFF or c in (0xFFFE, 0xFFFF):
        return False
    return chr(c).isprintable()


def codificar(tipo: str, texto: str) -> bytes:
    """Serializa una cadena con su prefijo de longitud."""
    if tipo == "w":
        datos = texto.encode("utf-16le")
        return struct.pack("<I", len(datos) // 2) + datos
    if tipo == "a":
        cuerpo = texto.encode("utf-8") + b"\x00"
        return struct.pack("<I", len(cuerpo)) + cuerpo
    raise ValueError(f"Tipo de cadena desconocido: {tipo}")


def leer_cadena_en(raw: bytes, p: int, tipo: Optional[str] = None,
                   permitir_ascii: bool = True) -> Optional[Cadena]:
    """Intenta interpretar una cadena válida que empiece (prefijo) en 'p'."""
    n = len(raw)
    if p < 0 or p + 6 > n:
        return None
    largo = struct.unpack_from("<I", raw, p)[0]
    if not 1 <= largo <= MAX_LONG:
        return None
    # --- UTF-16LE ---
    if tipo in (None, "w") and largo >= 2 and p + 4 + 2 * largo <= n:
        ini = p + 4
        fin = ini + 2 * largo
        c0 = raw[ini] | (raw[ini + 1] << 8)
        c1 = raw[fin - 2] | (raw[fin - 1] << 8)
        if _car_imprimible(c0) and _car_imprimible(c1):
            cuerpo = raw[ini:fin]
            try:
                s = cuerpo.decode("utf-16le")
            except UnicodeDecodeError:
                s = None
            if s is not None and all(_car_imprimible(ord(ch)) for ch in s):
                return Cadena(p, "w", s, 4 + 2 * largo)
    # --- 8 bits + nulo ---
    if permitir_ascii and tipo in (None, "a") and largo >= 4 and p + 4 + largo <= n:
        bloque = raw[p + 4:p + 4 + largo]
        if bloque[-1] == 0 and b"\x00" not in bloque[:-1]:
            try:
                s = bloque[:-1].decode("utf-8")
            except UnicodeDecodeError:
                return None
            if all(_car_imprimible(ord(ch)) for ch in s):
                return Cadena(p, "a", s, 4 + largo)
    return None


_CAND = re.compile(rb"(?=(?:[\x01-\xff][\x00-\x13]|\x00[\x01-\x13])\x00\x00)")


def buscar_cadenas(raw: bytes, incluir_ascii: bool = False) -> List[Cadena]:
    """Devuelve todas las cadenas detectadas, ordenadas y sin solaparse."""
    resultado: List[Cadena] = []
    fin_previo = 0
    for m in _CAND.finditer(raw):
        p = m.start()
        if p < fin_previo:
            continue
        c = leer_cadena_en(raw, p, None, incluir_ascii)
        if c is None:
            continue
        resultado.append(c)
        fin_previo = c.fin
    clasificar(resultado)
    return resultado


def segmentos_de_cambios(raw: bytes, cambios: Iterable[Tuple["Cadena", str]]) -> List[Tuple[int, int, int]]:
    """Tramos que aplicar_cambios conserva (ini, fin, nuevo_ini). Los tamaños de bloque que corrige caen dentro
    de esos tramos: buscar_cadenas_incremental los detecta al comparar los bytes."""
    segs, pos, nuevo_pos = [], 0, 0
    for c, texto in sorted(cambios, key=lambda x: x[0].offset):
        if c.offset > pos:
            segs.append((pos, c.offset, nuevo_pos))
            nuevo_pos += c.offset - pos
        nuevo_pos += len(codificar(c.tipo, texto))
        pos = c.fin
    if pos < len(raw):
        segs.append((pos, len(raw), nuevo_pos))
    return segs


def _componer_segmentos(largo: int, cadena: List[List[Tuple[int, int, int]]]) -> List[Tuple[int, int, int]]:
    """Encadena varias listas de tramos conservados: dice dónde quedó cada trozo del original al final."""
    piezas = [(0, largo, 0)]
    for segs in cadena:
        nuevas = []
        for oa, ob, cp in piezas:
            for ini, fin, nuevo in segs:
                lo, hi = max(cp, ini), min(cp + (ob - oa), fin)
                if lo < hi:
                    nuevas.append((oa + (lo - cp), oa + (hi - cp), nuevo + (lo - ini)))
        piezas = sorted(nuevas)
    return piezas


def buscar_cadenas_incremental(viejo: bytes, viejas: List[Cadena], nuevo: bytes, cadena_segs: List[List[Tuple[int, int, int]]],
                               incluir_ascii: bool = False, bloque: int = 4096) -> List[Cadena]:
    """8.12 Mismo resultado que buscar_cadenas(nuevo) sin recorrer todo el archivo (1,2 s en 2RAPA NUI): las cadenas
    de los tramos que no cambiaron se mueven a su sitio nuevo y solo se vuelve a buscar en lo que cambió.
    1. Tramos conservados (por los segmentos) y comprobados byte a byte por bloques: lo distinto (p. ej. los tamaños
       de bloque que se corrigen) cuenta como cambiado.
    2. Se vuelve a buscar desde el final de la última cadena que termina antes de (zona cambiada − la cadena más
       larga posible), porque un candidato anterior podría llegar con su longitud hasta la zona cambiada.
    3. Después de la zona se sigue buscando hasta encontrar una cadena idéntica a una de las conservadas (misma
       posición y tamaño): desde ahí la búsqueda completa haría exactamente lo mismo."""
    piezas = _componer_segmentos(len(viejo), cadena_segs)
    iguales = []
    for oa, ob, np_ in piezas:            # 1. solo lo que sigue idéntico
        a = oa
        while a < ob:
            b = min(ob, a + bloque)
            if viejo[a:b] == nuevo[np_ + (a - oa):np_ + (b - oa)]:
                if iguales and iguales[-1][1] == a and iguales[-1][2] + (a - iguales[-1][0]) == np_ + (a - oa):
                    iguales[-1] = (iguales[-1][0], b, iguales[-1][2])
                else:
                    iguales.append((a, b, np_ + (a - oa)))
            a = b
    # cadenas viejas que caen enteras en un tramo idéntico, en su posición nueva
    import bisect
    inicios = [p[0] for p in iguales]
    conservadas = []
    for c in viejas:
        k = bisect.bisect_right(inicios, c.offset) - 1
        if k >= 0 and iguales[k][0] <= c.offset and c.fin <= iguales[k][1]:
            conservadas.append(Cadena(iguales[k][2] + (c.offset - iguales[k][0]), c.tipo, c.texto, c.nbytes))
    conservadas.sort(key=lambda c: c.offset)
    # zonas cambiadas del archivo nuevo = lo que no cubre ningún tramo idéntico
    sucias, cur = [], 0
    for _oa, _ob, np_ in sorted(iguales, key=lambda p: p[2]):
        if np_ > cur:
            sucias.append((cur, np_))
        cur = max(cur, np_ + (_ob - _oa))
    if cur < len(nuevo):
        sucias.append((cur, len(nuevo)))
    if not sucias:
        clasificar(conservadas)
        return conservadas
    alcance = 4 + 2 * MAX_LONG + 8        # lo más que puede ocupar una cadena
    pos_cons = {(c.offset, c.nbytes) for c in conservadas}
    offs = [c.offset for c in conservadas]
    resultado: List[Cadena] = []
    i_cons = 0                            # siguiente conservada aún no usada
    for ds, de in sucias:
        if resultado and resultado[-1].fin > de:
            continue                      # ya cubierta al sincronizar la zona anterior
        # 2. arranque: copiar las conservadas que terminan antes de (ds − alcance)
        limite = ds - alcance
        while i_cons < len(conservadas) and conservadas[i_cons].fin <= limite:
            c = conservadas[i_cons]
            if not resultado or c.offset >= resultado[-1].fin:
                resultado.append(c)
            i_cons += 1
        p = resultado[-1].fin if resultado else 0
        fin_previo = p
        # 3. buscar hasta sincronizar después de la zona cambiada
        sincronizado = False
        for m in _CAND.finditer(nuevo, p):
            q = m.start()
            if q < fin_previo:
                continue
            c = leer_cadena_en(nuevo, q, None, incluir_ascii)
            if c is None:
                continue
            resultado.append(c)
            fin_previo = c.fin
            if q >= de and (c.offset, c.nbytes) in pos_cons:
                sincronizado = True
                break
        # saltar las conservadas ya superadas
        i_cons = bisect.bisect_left(offs, fin_previo)
        if not sincronizado:
            break                         # se llegó al final del archivo
    else:
        for c in conservadas[i_cons:]:
            if c.offset >= resultado[-1].fin:
                resultado.append(c)
    clasificar(resultado)
    return resultado


# ---------------------------------------------------------------------------
# Clasificación: ¿texto "humano" o dato técnico?
# ---------------------------------------------------------------------------

_PALABRA_CAP = re.compile(r"^[A-ZÀ-Ý][a-zà-ÿ'’\-]{2,}$")
_ARCHIVO = re.compile(r"\.(xml|xmb|tga|ddt|bin|age3\w*|txt|wav|mp3|bik)\b", re.I)
_LETRAS_DIGITOS = re.compile(r"[A-Za-z]\d+(?:\b|$)")


def _parece_frase(s: str) -> bool:
    """Oraciones (mensajes, descripciones de objetivos...): llevan palabras en minúscula
    o puntuación final, por lo que nunca se tratan como tablas de datos."""
    if not re.search(r"\s", s):
        return False
    return bool(re.search(r"(?:^|\s)[a-zà-ÿ]{2,}\b", s)) or s.endswith(("!", ".", "?", ":"))


def _es_tecnico(s: str) -> bool:
    if len(s) < 3:
        return True
    if "\\" in s or _ARCHIVO.search(s) or re.search(r"/\d+/\d+", s):
        return True
    if re.match(r"^\w+\(", s):               # llamadas tipo XS: trChatSend...(
        return True
    if not re.search(r"\s", s):
        # Una sola palabra: solo es texto si parece un nombre propio normal
        return not _PALABRA_CAP.match(s)
    if _LETRAS_DIGITOS.search(s) and len(s.split()) <= 4:   # "Great Lakes Ice2"
        return True
    return not re.search(r"[A-Za-zÀ-ÿ]{2,}", s)


def clasificar(cadenas: List[Cadena], ventana: int = 1000, umbral: int = 30) -> None:
    """Marca cada cadena como 'texto' o 'tecnico'. Las tablas densas de datos
    (p. ej. listas de tipos de agua) se marcan como técnicas. La densidad se
    calcula por separado para cada tipo de cadena (UTF-16 / 8 bits)."""
    for c in cadenas:
        c.clase = "tecnico" if _es_tecnico(c.texto) else "texto"
    for tipo in ("w", "a"):
        grupo = [c for c in cadenas if c.tipo == tipo]
        j = 0
        k = 0
        n = len(grupo)
        for c in grupo:
            while grupo[j].offset < c.offset - ventana:
                j += 1
            while k < n and grupo[k].offset <= c.offset + ventana:
                k += 1
            if k - j >= umbral and not _parece_frase(c.texto):
                c.clase = "tecnico"


# ---------------------------------------------------------------------------
# Aplicar cambios y JSON
# ---------------------------------------------------------------------------


# Bloques con tamaño que envuelven textos. Cada etiqueta de esta lista fue
# confirmada con el juego real (comparando guardados con textos de distinto
# largo): J1, W7 y OM envuelven los objetivos; TR envuelve los triggers.
# El bloque BG (todo el archivo) se trata aparte: su tamaño es len(datos) - 7.
ETIQUETAS_VERIFICADAS = (b"J1", b"W7", b"OM", b"TR")
# Bloques pequeños dentro de otros (etiqueta → distancia máxima hacia atrás donde buscarlos).
# P5 (8.14): sub-bloque de cada jugador que envuelve la civilización y el script de IA. Sin
# corregirlo, el juego dice «error al cargar» al cambiar el script por uno de otro largo.
# PL: la lista de jugadores entera (dentro de J1), termina donde empieza 'PS'.
# BP: cada jugador (P1..P9 dentro); termina en 01 + 'BP' del siguiente, o en 'PS' el último.
# Las tres comprobadas con el juego (8.14): sin BP, un script de otro largo da «error al cargar».
ETIQUETAS_INTERNAS = {b"P5": 1024, b"BP": 20000, b"PL": 1_000_000}
_ALNUM = frozenset(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")

# Avisos de la última llamada a aplicar_cambios (textos en zonas no verificadas).
AVISOS: List[str] = []


def _bloques_que_envuelven(raw: bytes, inicio: int, fin: int) -> List[Tuple[bytes, int, int, int]]:
    """Bloques verificados (etiqueta, posición, tamaño, final) que contienen
    por completo el rango [inicio, fin). El final del bloque debe caer justo
    donde empieza otra etiqueta de 2 caracteres: así se descartan falsos positivos."""
    largo = len(raw)
    encontrados = []
    for etiqueta in ETIQUETAS_VERIFICADAS:
        i = raw.rfind(etiqueta, 0, inicio)
        while i >= 0:
            if i + 6 <= largo:
                tam = struct.unpack_from("<I", raw, i + 2)[0]
                final = i + 6 + tam
                if (tam >= 16 and i + 6 <= inicio and fin <= final <= largo - 2
                        and raw[final] in _ALNUM and raw[final + 1] in _ALNUM):
                    encontrados.append((etiqueta, i, tam, final))
            i = raw.rfind(etiqueta, 0, i)
    for etiqueta, alcance in ETIQUETAS_INTERNAS.items():
        desde = max(0, inicio - alcance)
        i = raw.rfind(etiqueta, desde, inicio)
        while i >= 0:
            if i + 6 <= largo:
                tam = struct.unpack_from("<I", raw, i + 2)[0]
                final = i + 6 + tam
                if (16 <= tam <= alcance and i + 6 <= inicio and fin <= final <= largo - 3
                        and ((raw[final] in _ALNUM and raw[final + 1] in _ALNUM) or raw[final:final + 3] == b"\x01BP")):
                    encontrados.append((etiqueta, i, tam, final))
                    break
            i = raw.rfind(etiqueta, desde, i)
    return encontrados


def _corregir_tamanos(raw: bytes, salida: bytearray, ediciones: List[Tuple[int, int, int]]) -> None:
    """Suma a cada bloque que envuelve un texto editado la diferencia de bytes.
    'ediciones' = [(offset_original, fin_original, delta)]. Modifica 'salida'."""
    bloques: Dict[Tuple[int, int], Tuple[bytes, int, int]] = {}
    for inicio, fin, _ in ediciones:
        cubierto = False
        for etiqueta, pos, tam, final in _bloques_que_envuelven(raw, inicio, fin):
            bloques[(pos, final)] = (etiqueta, tam, final)
            cubierto = True
        if not cubierto:
            AVISOS.append(f"El texto en el offset {inicio} no está dentro de ningún bloque verificado "
                          f"({', '.join(e.decode() for e in ETIQUETAS_VERIFICADAS)}): "
                          "puede que el juego rechace el archivo si el largo cambió.")
    for (pos, final), (etiqueta, tam, _) in bloques.items():
        dentro = sum(d for i, f, d in ediciones if pos + 6 <= i and f <= final)
        desplazamiento = sum(d for i, f, d in ediciones if f <= pos)
        struct.pack_into("<I", salida, pos + desplazamiento + 2, tam + dentro)
    # Bloque BG: envuelve todo el archivo (su tamaño es largo - 7).
    if raw[:2] == b"BG" and struct.unpack_from("<I", raw, 2)[0] == len(raw) - 7:
        struct.pack_into("<I", salida, 2, len(salida) - 7)


def aplicar_cambios(raw: bytes, cambios: Iterable[Tuple[Cadena, str]]) -> bytes:
    """Sustituye cadenas (original, nuevo_texto), recalcula sus prefijos y
    corrige los tamaños de los bloques que las envuelven."""
    del AVISOS[:]
    cambios = sorted(cambios, key=lambda x: x[0].offset)
    salida = bytearray()
    pos = 0
    ediciones: List[Tuple[int, int, int]] = []
    for c, nuevo in cambios:
        if c.offset < pos:
            raise ValueError(f"Cambios solapados en el offset {c.offset}")
        salida += raw[pos:c.offset]
        nuevos_bytes = codificar(c.tipo, nuevo)
        salida += nuevos_bytes
        delta = len(nuevos_bytes) - (c.fin - c.offset)
        if delta:
            ediciones.append((c.offset, c.fin, delta))
        pos = c.fin
    salida += raw[pos:]
    if ediciones:
        _corregir_tamanos(raw, salida, ediciones)
    return bytes(salida)


# ---------------------------------------------------------------------------
# Triggers (bloque TR, versión 10 del formato)
# ---------------------------------------------------------------------------
#
# Estructura confirmada comparando escenarios guardados por el editor oficial:
#   'TR' + tamaño | versión(10) | ... | siguiente_id | ... | n_triggers | ...
#   trigger  := 7, id, 0, 2, NOMBRE(UTF-16) | -1, u8, u32, u32 | n_cond, cond* | n_efec, efecto*
#   entrada  := 3, nombre(8 bits), etiqueta(8 bits), n_params, param*, resto
#   param    := 5, clave, etiqueta, tipo, 1, VALOR(UTF-16)+ [, byte suelto]
#   condición: resto = bloque_script          efecto: resto = 'true', n, bloque_script*n, byte
#   bloque_script := script(8 bits), k, bloque_script*k, byte
# Solo se leen y editan los NOMBRES de trigger y los VALORES de los parámetros
# (cadenas UTF-16). Todo lo demás se conserva tal cual.


class ErrorTriggers(Exception):
    pass


# Marcas de cada formato del bloque TR (contexto v12: 7.2, 7.18 y 7.22).
#   v10 (escenarios guardados por el juego actual): trigger 7 | id | X | k | nombre UTF-16 |
#        slot (i32) + 9 bytes; cada condición/efecto empieza con 3 y cada parámetro con 5.
#   v9 (formato antiguo, p. ej. las campañas originales): trigger 6 | id | X | k | nombre de 8 bits |
#        slot (i32) + 5 bytes; condición/efecto con 2 y parámetro con 4. [verificado en datos, v7.0]
# En los dos, X vale 0, 1 o 2 (no se exige) y el byte +5 tras el slot es «activo».
FORMATOS_TR = {
    10: {"version": 10, "trigger": 7, "entrada": 3, "param": 5, "nombre": "w", "cabecera": 13,
         "cuenta": 30, "primero": 34, "ajuste_fin": 0},
    9: {"version": 9, "trigger": 6, "entrada": 2, "param": 4, "nombre": "a", "cabecera": 9,
        "cuenta": 22, "primero": 26, "ajuste_fin": -1},
}
FMT10 = FORMATOS_TR[10]


def _tu32(raw: bytes, p: int) -> int:
    if p < 0 or p + 4 > len(raw):
        raise ErrorTriggers("fin de datos inesperado")
    return struct.unpack_from("<I", raw, p)[0]


def _t_a(raw: bytes, p: int) -> Tuple[str, int]:
    largo = _tu32(raw, p)
    if not 1 <= largo <= 4000 or p + 4 + largo > len(raw):
        raise ErrorTriggers(f"texto de 8 bits no válido en {p}")
    cuerpo = raw[p + 4:p + 4 + largo]
    if cuerpo[-1] != 0 or 0 in cuerpo[:-1]:
        raise ErrorTriggers(f"texto de 8 bits sin nulo final en {p}")
    return cuerpo[:-1].decode("latin-1"), p + 4 + largo


def _t_es_a(raw: bytes, p: int) -> bool:
    try:
        _t_a(raw, p)
        return True
    except ErrorTriggers:
        return False


def _t_w(raw: bytes, p: int) -> Tuple[Cadena, int]:
    largo = _tu32(raw, p)
    if largo > 5000 or p + 4 + 2 * largo > len(raw):
        raise ErrorTriggers(f"texto UTF-16 no válido en {p}")
    try:
        texto = raw[p + 4:p + 4 + 2 * largo].decode("utf-16le")
    except UnicodeDecodeError:
        raise ErrorTriggers(f"texto UTF-16 mal formado en {p}")
    return Cadena(p, "w", texto, 4 + 2 * largo), p + 4 + 2 * largo


def _t_siguiente_ok(raw: bytes, p: int, fmt: dict = FMT10) -> bool:
    try:
        return (_tu32(raw, p) == fmt["param"] and _t_es_a(raw, p + 4)) or _t_es_a(raw, p)
    except ErrorTriggers:
        return False


def _t_bloque_script(raw: bytes, p: int, nombre: str, prof: int = 0,
                     scripts: Optional[List[str]] = None, fmt: dict = FMT10) -> int:
    if prof > 6:
        raise ErrorTriggers("bloques de script anidados de más")
    texto, p = _t_a(raw, p)
    if scripts is not None and texto:
        scripts.append(texto)
    # Variante vista en «Unit Build Building» (guardado por el juego con SrcObject sin elegir):
    # tras el texto del script va u8 = 1, u32 n (1..4) y n cadenas 'a' con nombres de parámetro
    # (p. ej. «SrcObject»), y NO hay byte final. En el formato normal, tras el texto va un u32 k
    # (k pequeño), así que raw[p+1:p+5] nunca vale 1..4 en ese caso.
    if p + 9 <= len(raw) and raw[p] == 1 and 1 <= _tu32(raw, p + 1) <= 4 and _t_es_a(raw, p + 5):
        n_nombres = _tu32(raw, p + 1)
        p += 5
        for _ in range(n_nombres):
            _, p = _t_a(raw, p)
        return p
    k = _tu32(raw, p)
    p += 4
    if k > 16:
        raise ErrorTriggers(f"{nombre}: cantidad de sub-scripts rara en {p}")
    for _ in range(k):
        p = _t_bloque_script(raw, p, nombre, prof + 1, scripts, fmt)
    return p + 1


def _t_entrada(raw: bytes, p: int, es_efecto: bool, cadenas: List[Cadena],
               fmt: dict = FMT10) -> Tuple[dict, int]:
    if _tu32(raw, p) != fmt["entrada"]:
        raise ErrorTriggers(f"se esperaba el inicio de una condición/efecto en {p}")
    nombre, p = _t_a(raw, p + 4)
    etiqueta, p = _t_a(raw, p)
    n = _tu32(raw, p)
    p += 4
    if n > 64:
        raise ErrorTriggers(f"{nombre}: cantidad de parámetros rara ({n})")
    params = []
    for _ in range(n):
        if _tu32(raw, p) != fmt["param"]:
            raise ErrorTriggers(f"{nombre}: se esperaba un parámetro en {p}")
        clave, p = _t_a(raw, p + 4)
        etq, p = _t_a(raw, p)
        tipo = _tu32(raw, p)
        marca = _tu32(raw, p + 4)
        p += 8
        valores: List[Cadena] = []
        sin_valor = marca == 0
        lista = None
        if sin_valor:
            # Parámetro sin valor elegido (p. ej. «Unidades de origen» de Unit Build Building, que se
            # eligen en el editor del juego): marca 0 y NINGUNA cadena. Se muestra vacío y no se edita.
            valores.append(Cadena(p, "w", "", 0))
        elif 2 <= marca <= 5000:
            # La «marca» es la cantidad de valores: una selección de varias unidades guarda un id por
            # valor (p. ej. «Source Units» = 1671, 1682, 1656). Se muestra la lista y no se edita.
            q = p
            try:
                lista = []
                for _ in range(marca):
                    c, q = _t_w(raw, q)
                    lista.append(c)
                p = q
            except ErrorTriggers:
                lista = None
            if lista is not None:
                sin_valor = True
                valores.append(Cadena(lista[0].offset, "w", ", ".join(c.texto for c in lista), 0))
        if not sin_valor and lista is None and tipo == 0x16 and marca == 1:
            # Texto con botón «ID» (Subtítulo de Play Dialog, Mensaje, Main Text…): u32 con el id de
            # la tabla de textos (0 = ninguno) y luego el texto. Un texto corto como «No» parecía una
            # cadena de 8 bits y cortaba la lectura (Choice Dialog).
            p += 4
            c, p = _t_w(raw, p)
            valores.append(c)
        elif not sin_valor and lista is None:
            while True:
                c, p = _t_w(raw, p)
                valores.append(c)
                if c.texto != "":
                    break
                if _tu32(raw, p) == fmt["param"] and _t_es_a(raw, p + 4):
                    break
                if _t_es_a(raw, p):
                    break
        # Byte suelto que siguen algunos tipos de parámetro: 00 casi siempre, pero 01 tras el
        # «EventID» de «Army Move» en PADUA (era lo que impedía leer sus triggers).
        if (not _t_siguiente_ok(raw, p, fmt) and p < len(raw) and raw[p] in (0, 1)
                and _t_siguiente_ok(raw, p + 1, fmt)):
            p += 1
        if not sin_valor:
            cadenas.append(valores[-1])
        params.append({"clave": clave, "etiqueta": etq, "tipo": tipo, "valor": valores[-1],
                       "sin_valor": sin_valor, "lista": lista is not None})
    scripts: List[str] = []
    if es_efecto:
        marca, q = _t_a(raw, p)
        if marca not in ("true", "false"):
            raise ErrorTriggers(f"{nombre}: estructura de efecto desconocida en {p}")
        ns = _tu32(raw, q)
        p = q + 4
        if ns > 16:
            raise ErrorTriggers(f"{nombre}: cantidad de scripts rara ({ns})")
        for _ in range(ns):
            p = _t_bloque_script(raw, p, nombre, scripts=scripts, fmt=fmt)
        p += 1
    else:
        p = _t_bloque_script(raw, p, nombre, scripts=scripts, fmt=fmt)
    # v10: la condición termina en XS + 5 ceros y el efecto en XS + 6; en v9 falta el último byte
    # (XS + 4 y XS + 5). [verificado en datos, v7.0]
    p += fmt["ajuste_fin"]
    return {"nombre": nombre, "etiqueta": etiqueta, "params": params, "scripts": scripts}, p


def _t_trigger(raw: bytes, p: int, cadenas: List[Cadena], fmt: dict = FMT10) -> Tuple[dict, int]:
    if _tu32(raw, p) != fmt["trigger"]:
        raise ErrorTriggers(f"se esperaba el inicio de un trigger en {p}")
    tid = _tu32(raw, p + 4)
    if fmt["nombre"] == "w":
        nombre, p = _t_w(raw, p + 16)
        cadenas.append(nombre)
    else:
        texto, fin = _t_a(raw, p + 16)
        nombre = Cadena(p + 16, "a", texto, fin - (p + 16))
        p = fin
        if texto.isascii():   # los nombres de 8 bits solo se editan si son ASCII (se escriben en UTF-8)
            cadenas.append(nombre)
    # Cabecera tras el nombre: slot (i32), u8, activo (u32), ... (7.8 y 7.18 del contexto).
    slot = struct.unpack_from("<i", raw, p)[0]
    activo = raw[p + 5]
    p += fmt["cabecera"]
    nc = _tu32(raw, p)
    p += 4
    if nc > 5000:
        raise ErrorTriggers("cantidad de condiciones rara")
    condiciones = []
    for _ in range(nc):
        e, p = _t_entrada(raw, p, False, cadenas, fmt)
        condiciones.append(e)
    ne = _tu32(raw, p)
    p += 4
    if ne > 5000:   # IWIWID trae un trigger con 509 efectos
        raise ErrorTriggers("cantidad de efectos rara")
    efectos = []
    for _ in range(ne):
        e, p = _t_entrada(raw, p, True, cadenas, fmt)
        efectos.append(e)
    return {"id": tid, "nombre": nombre, "slot": slot, "activo": activo,
            "condiciones": condiciones, "efectos": efectos}, p


def _bloques_tr(raw: bytes):
    """(posición, tamaño, final, formato) de cada candidato a bloque TR de versión 9 o 10."""
    largo = len(raw)
    for m in re.finditer(b"TR", raw):
        i = m.start()
        if i + 40 > largo:
            continue
        tam = struct.unpack_from("<I", raw, i + 2)[0]
        final = i + 6 + tam
        if tam < 40 or final > largo - 2 or raw[final] not in _ALNUM or raw[final + 1] not in _ALNUM:
            continue
        fmt = FORMATOS_TR.get(struct.unpack_from("<I", raw, i + 6)[0])
        if fmt is not None:
            yield i, tam, final, fmt


def leer_triggers(raw: bytes) -> dict:
    """Lee los triggers del escenario (datos descomprimidos), en formato 10 o 9.

    Devuelve {'estado': 'ok'|'ninguno'|'error', 'version', 'mensaje',
              'triggers': [...], 'cadenas': [Cadena editables]}. Con la versión 9 solo se leen
    y se editan valores; la estructura (añadir, borrar, mover) es solo para la versión 10."""
    error = ""
    for i, tam, final, fmt in _bloques_tr(raw):
        cadenas: List[Cadena] = []
        try:
            cuenta = _tu32(raw, i + fmt["cuenta"])
            if cuenta > 5000:
                raise ErrorTriggers("cantidad de triggers rara")
            p = i + fmt["primero"]
            triggers = []
            for _ in range(cuenta):
                t, p = _t_trigger(raw, p, cadenas, fmt)
                triggers.append(t)
            if p > final:
                raise ErrorTriggers("la lectura se pasó del final del bloque")
        except ErrorTriggers as e:
            error = str(e)
            continue
        mensaje = ""
        if fmt["version"] == 9:
            mensaje = ("Formato antiguo de triggers (versión 9): puedes leerlos y editar sus valores, pero no "
                       "añadir, borrar ni mover. Para eso, ábrelo y guárdalo en el editor del juego (lo pasa a la "
                       "versión 10).")
        return {"estado": "ok", "version": fmt["version"], "mensaje": mensaje, "triggers": triggers,
                "cadenas": cadenas}
    if error:
        return {"estado": "error", "version": 0, "triggers": [], "cadenas": [],
                "mensaje": f"No pude leer los triggers de este escenario ({error})."}
    return {"estado": "ninguno", "version": 0, "triggers": [], "cadenas": [],
            "mensaje": "No encontré triggers en este escenario."}


# ---------------------------------------------------------------------------
# Estructura de triggers: añadir, duplicar, borrar y reordenar
# ---------------------------------------------------------------------------
#
# Reglas deducidas de escenarios guardados por el editor oficial (ver contexto):
#   - Cabecera de TR: +6 versión(10) | +18 siguiente_id | +30 n_triggers | +34 primer trigger.
#   - Un trigger nuevo es una copia de otro con otro id y nombre, añadida al final de la lista.
#   - Tras los triggers va la lista de grupos: n_grupos | por grupo: u32, u32, nombre(8 bits),
#     n_ids, ids*n. Los ids de los triggers borrados NO se reutilizan (los ids de Rapa Nui
#     son 0,1,2,3,8 y el siguiente es 9).
#   - Cada cambio suma/resta bytes al bloque TR y al bloque BG (tamaño = largo - 7).
# Nada de esto se ha probado todavía abriendo el resultado en el juego.


def _u32b(valor: int) -> bytes:
    return struct.pack("<I", valor)


def _estructura_triggers(raw: bytes) -> dict:
    """Posiciones exactas de todo lo que hace falta para cambiar la estructura de los triggers.
    Lanza ErrorTriggers si el bloque no es el esperado (versión 10 con grupos reconocibles)."""
    largo = len(raw)
    ultimo_error = "no encontré el bloque de triggers (versión 10)"
    for m in re.finditer(b"TR", raw):
        i = m.start()
        if i + 40 > largo:
            continue
        tam = struct.unpack_from("<I", raw, i + 2)[0]
        final = i + 6 + tam
        if tam < 40 or final > largo - 2 or raw[final] not in _ALNUM or raw[final + 1] not in _ALNUM:
            continue
        if struct.unpack_from("<I", raw, i + 6)[0] != 10:
            continue
        try:
            cuenta = _tu32(raw, i + 30)
            if cuenta > 5000:
                raise ErrorTriggers("cantidad de triggers rara")
            p = i + 34
            triggers = []
            for _ in range(cuenta):
                ini = p
                tid = _tu32(raw, p + 4)
                if _tu32(raw, p) != 7:
                    raise ErrorTriggers(f"se esperaba el inicio de un trigger en {p}")
                nombre, q = _t_w(raw, p + 16)
                slot_pos = q          # cabecera de 13 bytes: slot (i32) | u8 | activo (u32) | u32
                q += 13
                nc_pos = q
                nc = _tu32(raw, q)
                q += 4
                condiciones = []
                for _ in range(nc):
                    e_ini = q
                    e, q = _t_entrada(raw, q, False, [])
                    e.update(ini=e_ini, fin=q, es_efecto=False)
                    condiciones.append(e)
                ne_pos = q
                ne = _tu32(raw, q)
                q += 4
                efectos = []
                for _ in range(ne):
                    e_ini = q
                    e, q = _t_entrada(raw, q, True, [])
                    e.update(ini=e_ini, fin=q, es_efecto=True)
                    efectos.append(e)
                triggers.append({"id": tid, "ini": ini, "fin": q, "nombre": nombre.texto,
                                 "slot_pos": slot_pos, "activo_pos": slot_pos + 5,
                                 "slot": struct.unpack_from("<i", raw, slot_pos)[0],
                                 "activo": raw[slot_pos + 5],
                                 "nombre_ini": nombre.offset, "nombre_fin": nombre.fin,
                                 "cabecera_fin": nc_pos, "nc_pos": nc_pos, "ne_pos": ne_pos,
                                 "condiciones": condiciones, "efectos": efectos})
                p = q
            fin_triggers = p
            # Lista de grupos
            ng = _tu32(raw, p)
            if ng > 200:
                raise ErrorTriggers("cantidad de grupos rara")
            q = p + 4
            grupos = []
            for _ in range(ng):
                # Grupo: u32 1 | u32 id del grupo | nombre (8 bits) | n_ids | ids. El grupo 0 es
                # «Sin agrupar»; cada trigger está en un solo grupo (contexto v13, 7.27).
                a, b = _tu32(raw, q), _tu32(raw, q + 4)
                g_ini = q
                nombre_g, q2 = _t_a(raw, q + 8)
                n_pos = q2
                n_ids = _tu32(raw, q2)
                if n_ids > 100000:
                    raise ErrorTriggers("cantidad de ids en el grupo rara")
                ids_ini = q2 + 4
                ids = [_tu32(raw, ids_ini + 4 * k) for k in range(n_ids)]
                q = ids_ini + 4 * n_ids
                grupos.append({"nombre": nombre_g, "n_pos": n_pos, "ids_ini": ids_ini,
                               "ids_fin": q, "ids": ids, "a": a, "b": b, "gid": b,
                               "ini": g_ini, "nombre_ini": g_ini + 8})
            if q != final:
                raise ErrorTriggers("los grupos no terminan donde termina el bloque TR")
            return {"tr": i, "tam": tam, "final": final, "cuenta_pos": i + 30,
                    "sig_id_pos": i + 18, "sig_id": _tu32(raw, i + 18),
                    "sig_slot_pos": i + 22, "sig_slot": _tu32(raw, i + 22),
                    "sig_grupo_pos": i + 26, "sig_grupo": _tu32(raw, i + 26), "ng_pos": fin_triggers,
                    "triggers": triggers, "fin_triggers": fin_triggers, "grupos": grupos}
        except ErrorTriggers as exc:
            ultimo_error = str(exc)
            continue
    raise ErrorTriggers(ultimo_error)


def estructura_editable(raw: bytes) -> Tuple[bool, str]:
    """(True, '') si se puede cambiar la estructura de los triggers; si no, el motivo."""
    try:
        _estructura_triggers(raw)
        return True, ""
    except ErrorTriggers as exc:
        if any(fmt["version"] == 9 for *_x, fmt in _bloques_tr(raw)):
            return False, ("los triggers están en el formato antiguo (versión 9); ábrelo y guárdalo en el editor "
                           "del juego para pasarlo a la versión 10")
        return False, str(exc)


def _splice(raw: bytes, reemplazos: List[Tuple[int, int, bytes]], parches: List[Tuple[int, int]],
            movidos: Optional[List[Tuple[int, int, int]]] = None) -> Tuple[bytes, List[Tuple[int, int, int]]]:
    """Aplica reemplazos [(ini, fin, bytes)] (ordenados, sin solaparse) y parches u32 [(pos, valor)]
    (posiciones del original, fuera de los reemplazos). Corrige los tamaños de los bloques que
    envuelven la zona y el de BG. Devuelve (nuevo, segmentos); cada segmento (ini, fin, nuevo_ini)
    dice dónde quedó cada trozo conservado del original."""
    reemplazos = sorted(reemplazos, key=lambda r: r[0])
    delta = sum(len(b) - (f - i) for i, f, b in reemplazos)
    zona_ini = min(i for i, _, _ in reemplazos)
    zona_fin = max(f for _, f, _ in reemplazos)
    salida = bytearray(raw)
    for pos, valor in parches:
        struct.pack_into("<I", salida, pos, valor & 0xFFFFFFFF)
    if delta:
        for etiqueta, pos, tam, _final in _bloques_que_envuelven(raw, zona_ini, zona_fin):
            struct.pack_into("<I", salida, pos + 2, tam + delta)
    segmentos: List[Tuple[int, int, int]] = []
    resultado = bytearray()
    cur = 0
    for ini, fin, b in reemplazos:
        if ini > cur:
            segmentos.append((cur, ini, len(resultado)))
            resultado += salida[cur:ini]
        resultado += b
        cur = fin
    if cur < len(salida):
        segmentos.append((cur, len(salida), len(resultado)))
        resultado += salida[cur:]
    if raw[:2] == b"BG" and struct.unpack_from("<I", raw, 2)[0] == len(raw) - 7:
        struct.pack_into("<I", resultado, 2, len(resultado) - 7)
    segmentos.extend(movidos or [])
    segmentos.sort()
    return bytes(resultado), segmentos


def remapear_offset(segmentos, offset: int) -> Optional[int]:
    """Nueva posición de una cadena del original tras un cambio de estructura (None si se borró).
    'segmentos' puede ser {"cadena": [segmentos1, segmentos2, ...]} si el cambio se hizo en varios pasos."""
    if isinstance(segmentos, dict):
        for seg in segmentos["cadena"]:
            offset = remapear_offset(seg, offset)
            if offset is None:
                return None
        return offset
    for ini, fin, nuevo in segmentos:
        if ini <= offset < fin:
            return nuevo + (offset - ini)
    return None


def _buscar_trigger(est: dict, tid: int) -> dict:
    for t in est["triggers"]:
        if t["id"] == tid:
            return t
    raise ValueError(f"No existe el trigger con ID {tid}.")


def _verificar_resultado(nuevo: bytes, esperado_triggers: int) -> None:
    try:
        est = _estructura_triggers(nuevo)
    except ErrorTriggers as exc:
        raise ValueError(f"El cambio dejó los triggers ilegibles ({exc}); no se aplicó.")
    if len(est["triggers"]) != esperado_triggers:
        raise ValueError("El cambio no dejó la cantidad esperada de triggers; no se aplicó.")
    if nuevo[:2] == b"BG" and struct.unpack_from("<I", nuevo, 2)[0] != len(nuevo) - 7:
        raise ValueError("El tamaño total quedó mal calculado; no se aplicó.")


def _grupo_de(est: dict, tid: int) -> Optional[dict]:
    for g in est["grupos"]:
        if tid in g["ids"]:
            return g
    return est["grupos"][0] if est["grupos"] else None


def _trigger_nuevo_bytes(raw: bytes, origen: dict, nuevo_id: int, nombre: Optional[str], vacio: bool,
                         slot: Optional[int] = None) -> bytes:
    """Copia de un trigger con otro id y (opcional) otro nombre. Si 'vacio', sin condiciones ni efectos."""
    b = bytearray(raw[origen["ini"]:origen["fin"]])
    if vacio:
        b = bytearray(raw[origen["ini"]:origen["nc_pos"]]) + _u32b(0) + _u32b(0)
    struct.pack_into("<I", b, 4, nuevo_id)
    if slot is not None:
        struct.pack_into("<i", b, origen["slot_pos"] - origen["ini"], slot)
    if nombre is not None:
        ini = origen["nombre_ini"] - origen["ini"]
        fin = origen["nombre_fin"] - origen["ini"]
        b[ini:fin] = codificar("w", nombre)
    return bytes(b)


def _alta_trigger(raw: bytes, est: dict, trigger_bytes: bytes, nuevo_id: int, grupo: Optional[dict],
                  slot: Optional[int] = None):
    # El tercer campo de la cabecera es el id del grupo del trigger (ver más abajo, «Grupos»): si no se
    # escribe, el editor del juego lo pone en «Sin agrupar» aunque esté en la lista de otro grupo.
    trigger_bytes = bytearray(trigger_bytes)
    struct.pack_into("<I", trigger_bytes, 8, grupo["gid"] if grupo is not None else 0)
    trigger_bytes = bytes(trigger_bytes)
    reemplazos = [(est["fin_triggers"], est["fin_triggers"], trigger_bytes)]
    parches = [(est["cuenta_pos"], len(est["triggers"]) + 1),
               (est["sig_id_pos"], max(est["sig_id"], nuevo_id + 1))]
    if slot is not None and slot >= est["sig_slot"]:
        parches.append((est["sig_slot_pos"], slot + 1))
    if grupo is not None:
        parches.append((grupo["n_pos"], len(grupo["ids"]) + 1))
        reemplazos.append((grupo["ids_fin"], grupo["ids_fin"], _u32b(nuevo_id)))
    nuevo, segmentos = _splice(raw, reemplazos, parches)
    _verificar_resultado(nuevo, len(est["triggers"]) + 1)
    return nuevo, segmentos


def _id_libre(est: dict) -> int:
    mayor = max((t["id"] for t in est["triggers"]), default=-1)
    return max(est["sig_id"], mayor + 1)


# El juego convierte cada trigger en una regla XS con su nombre («rule <nombre>»). Con espacios, tildes o
# signos no compila: «S iTaukei FIN» dio «XS: Error 0272: expected 'priority', … and found 'iTaukei'» al
# abrir 1RAPA NUI 19 [error visto en el juego, 29-10-2026; el arreglo «S_iTaukei_FIN» sin probar aún].
_NOMBRE_TRIGGER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def nombre_trigger_valido(nombre: str) -> bool:
    return bool(_NOMBRE_TRIGGER.fullmatch(nombre or ""))


def sugerir_nombre_trigger(nombre: str) -> str:
    """«S iTaukei FIN» → «S_iTaukei_FIN»; quita tildes y cambia el resto de signos por _."""
    s = unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^A-Za-z0-9_]+", "_", s).strip("_") or "Trigger"
    return "T_" + s if s[0].isdigit() else s


def validar_nombre_trigger(nombre: str) -> str:
    if not (nombre or "").strip():
        raise ValueError("El trigger necesita un nombre.")
    if not nombre_trigger_valido(nombre):
        raise ValueError(f"«{nombre}» no sirve como nombre de trigger: el juego lo usa como nombre de regla XS "
                         f"y solo admite letras sin tilde, números y _ (sin espacios ni empezar por número). "
                         f"Prueba «{sugerir_nombre_trigger(nombre)}».")
    return nombre


def duplicar_trigger(raw: bytes, tid: int, nombre: Optional[str] = None):
    """Copia el trigger 'tid' (con sus condiciones y efectos). Devuelve (nuevo_raw, segmentos, nuevo_id)."""
    est = _estructura_triggers(raw)
    origen = _buscar_trigger(est, tid)
    nuevo_id = _id_libre(est)
    if nombre is None:
        nombre = sugerir_nombre_trigger(origen["nombre"]) + "_copia"
    validar_nombre_trigger(nombre)
    # Si el original ya tiene slot propio (>= 0), la copia recibe uno nuevo y único: dos triggers
    # con el mismo slot pueden romper los Activate Trigger (7.8). Con -1 se deja -1, como el editor.
    slot = _slot_libre(est) if origen["slot"] >= 0 else None
    b = _trigger_nuevo_bytes(raw, origen, nuevo_id, nombre, vacio=False, slot=slot)
    nuevo, seg = _alta_trigger(raw, est, b, nuevo_id, _grupo_de(est, tid), slot)
    return nuevo, seg, nuevo_id


def nuevo_trigger(raw: bytes, nombre: Optional[str] = None, grupo: Optional[int] = None):
    """Trigger vacío (sin condiciones ni efectos). Toma las marcas internas de un trigger con nombre
    por defecto («Trigger_n») si hay alguno, o del primero. 'grupo' = id del grupo donde va (None =
    el primero, «Sin agrupar»). Devuelve (nuevo_raw, segmentos, nuevo_id)."""
    est = _estructura_triggers(raw)
    nuevo_id = _id_libre(est)
    if nombre is None:
        nombre = f"Trigger_{nuevo_id}"
    validar_nombre_trigger(nombre)
    if est["triggers"]:
        plantilla = next((t for t in est["triggers"] if re.fullmatch(r"Trigger_\d+", t["nombre"])), est["triggers"][0])
        b = _trigger_nuevo_bytes(raw, plantilla, nuevo_id, nombre, vacio=True, slot=-1)
    else:
        # 8.12 Primer trigger de un escenario sin ninguno: cabecera como la que escribe el editor del juego en los
        # escenarios del usuario [verificado en datos: 7 | id | grupo | 4 | nombre | slot -1 | 9 bytes con
        # activo en el +1 | n_cond 0 | n_efec 0]. Antes había que crear uno en el juego primero.
        b = (_u32b(7) + _u32b(nuevo_id) + _u32b(0) + _u32b(4) + codificar("w", nombre) + struct.pack("<i", -1)
             + bytes([0, 1, 0, 0, 0, 0, 0, 0, 0]) + _u32b(0) + _u32b(0))
    destino = _grupo_por_id(est, grupo) if grupo is not None else (est["grupos"][0] if est["grupos"] else None)
    nuevo, seg = _alta_trigger(raw, est, b, nuevo_id, destino)
    return nuevo, seg, nuevo_id


# ---------------------------------------------------------------------------
# Grupos de triggers (los del «Group Editor» del juego) y enlaces con «Fire Event»
# ---------------------------------------------------------------------------
#
# Lista de grupos al final de TR: n_grupos | por grupo: u32 1 | u32 id | nombre (8 bits) | n_ids | ids.
# TR+26 = siguiente id de grupo (V14: 8 con ids 0..7; V12: 3; PADUA: 1) [verificado en datos, v13].
# Cada trigger está en un solo grupo; el 0 es «Sin agrupar». Crear, renombrar o borrar grupos desde
# código: [sin probar en el juego].
# EL GRUPO TAMBIÉN VA EN LA CABECERA DEL TRIGGER [verificado en datos, 25-10-2026]: el tercer u32
# (trigger + 8, el «X» que valía 0, 1 o 2) es el id de su grupo; coincide en todos los triggers de
# age3zhb1 (157), age3ycc1a1 (87) y de los escenarios del usuario guardados por el juego. El editor
# del juego coloca cada trigger según ese campo: con 0 lo muestra en «Sin agrupar» aunque esté en la
# lista de otro grupo, y al guardar lo añade también a la lista de «Sin agrupar» (duplicado).


def _grupo_por_id(est: dict, gid: int) -> dict:
    for g in est["grupos"]:
        if g["gid"] == gid:
            return g
    raise ValueError(f"No existe el grupo con ID {gid}.")


def _validar_nombre_grupo(est: dict, nombre: str, excepto: Optional[int] = None) -> str:
    nombre = (nombre or "").strip()
    if not nombre:
        raise ValueError("El grupo necesita un nombre.")
    if len(nombre) > 60 or not all(32 <= ord(c) < 127 for c in nombre):
        raise ValueError("El nombre del grupo solo puede llevar letras sin tilde ni ñ, números y signos (hasta 60).")
    if any(g["nombre"].lower() == nombre.lower() and g["gid"] != excepto for g in est["grupos"]):
        raise ValueError(f"Ya hay un grupo llamado «{nombre}».")
    return nombre


def grupos_de(raw: bytes) -> List[dict]:
    """[{id, nombre, ids}] en el orden del archivo."""
    est = _estructura_triggers(raw)
    return [{"id": g["gid"], "nombre": g["nombre"], "ids": list(g["ids"])} for g in est["grupos"]]


def crear_grupo(raw: bytes, nombre: str):
    """Añade un grupo vacío al final de la lista. Devuelve (nuevo_raw, segmentos, id_del_grupo)."""
    est = _estructura_triggers(raw)
    nombre = _validar_nombre_grupo(est, nombre)
    gid = max([est["sig_grupo"]] + [g["gid"] + 1 for g in est["grupos"]])
    registro = _u32b(1) + _u32b(gid) + codificar("a", nombre) + _u32b(0)
    parches = [(est["ng_pos"], len(est["grupos"]) + 1), (est["sig_grupo_pos"], gid + 1)]
    nuevo, seg = _splice(raw, [(est["final"], est["final"], registro)], parches)
    _verificar_resultado(nuevo, len(est["triggers"]))
    if not any(g["gid"] == gid for g in _estructura_triggers(nuevo)["grupos"]):
        raise ValueError("El grupo no quedó escrito bien; no se aplicó.")
    return nuevo, seg, gid


def renombrar_grupo(raw: bytes, gid: int, nombre: str):
    est = _estructura_triggers(raw)
    g = _grupo_por_id(est, gid)
    nombre = _validar_nombre_grupo(est, nombre, excepto=gid)
    ini = g["nombre_ini"]
    fin = ini + 4 + _tu32(raw, ini)
    nuevo, seg = _splice(raw, [(ini, fin, codificar("a", nombre))], [])
    _verificar_resultado(nuevo, len(est["triggers"]))
    return nuevo, seg


def borrar_grupo(raw: bytes, gid: int):
    """Quita el grupo; sus triggers pasan al primer grupo («Sin agrupar»). No borra triggers."""
    est = _estructura_triggers(raw)
    g = _grupo_por_id(est, gid)
    base = est["grupos"][0]
    if g is base:
        raise ValueError(f"«{base['nombre']}» no se puede eliminar: es donde van los triggers sin grupo.")
    # La inserción va ANTES en la lista: si el grupo borrado empieza justo donde acaba «Sin agrupar»,
    # las dos operaciones caen en la misma posición y _splice las aplica en este orden.
    reemplazos = []
    parches = [(est["ng_pos"], len(est["grupos"]) - 1)]
    if g["ids"]:
        reemplazos.append((base["ids_fin"], base["ids_fin"], b"".join(_u32b(i) for i in g["ids"])))
        parches.append((base["n_pos"], len(base["ids"]) + len(g["ids"])))
        for t in est["triggers"]:
            if t["id"] in g["ids"]:
                parches.append((t["ini"] + 8, base["gid"]))     # grupo en la cabecera del trigger
    reemplazos.append((g["ini"], g["ids_fin"], b""))
    nuevo, seg = _splice(raw, reemplazos, parches)
    _verificar_resultado(nuevo, len(est["triggers"]))
    return nuevo, seg


def mover_a_grupo(raw: bytes, tid: int, gid: int):
    """Pasa el trigger 'tid' al grupo 'gid' (al final de su lista) y lo quita de cualquier otro grupo.
    (El editor del juego puede dejar un trigger en dos grupos a la vez, p. ej. en «Sin agrupar» y en el
    suyo: visto en «1RAPA NUI V15_cine2», 25-10-2026. Aquí se limpian todos los grupos sobrantes.)"""
    est = _estructura_triggers(raw)
    t = _buscar_trigger(est, tid)
    destino = _grupo_por_id(est, gid)
    en = [g for g in est["grupos"] if tid in g["ids"]]
    if en == [destino] and destino["ids"].count(tid) == 1 and _tu32(raw, t["ini"] + 8) == gid:
        return raw, [(0, len(raw), 0)]
    reemplazos, parches = [], [(t["ini"] + 8, gid)]           # grupo en la cabecera del trigger
    for g in est["grupos"]:
        if tid not in g["ids"]:
            continue
        quitar = [k for k, i in enumerate(g["ids"]) if i == tid]
        if g is destino:
            quitar = quitar[1:]            # se queda una sola vez en su grupo
        for k in quitar:
            reemplazos.append((g["ids_ini"] + 4 * k, g["ids_ini"] + 4 * k + 4, b""))
        n_final = len(g["ids"]) - len(quitar)
        if g is destino and not g["ids"].count(tid):
            n_final += 1
        if quitar or g is destino:
            parches.append((g["n_pos"], n_final))
    if destino not in en:
        reemplazos.append((destino["ids_fin"], destino["ids_fin"], _u32b(tid)))
        parches.append((destino["n_pos"], len(destino["ids"]) + 1))
    nuevo, seg = _splice(raw, reemplazos, parches)
    _verificar_resultado(nuevo, len(est["triggers"]))
    est2 = _estructura_triggers(nuevo)
    quedan = [g for g in est2["grupos"] if tid in g["ids"]]
    if len(quedan) != 1 or quedan[0]["gid"] != gid or quedan[0]["ids"].count(tid) != 1:
        raise ValueError("El trigger no quedó solo en su grupo; no se aplicó.")
    if _tu32(nuevo, _buscar_trigger(est2, tid)["ini"] + 8) != gid:
        raise ValueError("El grupo no quedó escrito en la cabecera del trigger; no se aplicó.")
    return nuevo, seg


def plantilla_con_unidades(datos: bytes, es_efecto: bool, clave: str, refs: List[str]) -> bytes:
    """8.8: copia de un bloque con la LISTA de unidades de un parámetro (las que se eligen en el editor del
    juego: «Is Dead», «Convert», «Destroy»…). Formato [verificado en datos]: u32 cantidad | un texto (w) por
    unidad; con 1 unidad es como un valor normal (Highlight Units de V15_cine2)."""
    e, fin = _t_entrada(datos, 0, es_efecto, [])
    if fin != len(datos):
        raise ValueError("La plantilla no es un bloque completo.")
    p = next((p for p in e["params"] if p["clave"] == clave), None)
    if p is None or p["tipo"] == 0x16:
        raise ValueError(f"La plantilla no tiene una lista de unidades «{clave}».")
    ini = p["valor"].offset - 4          # la cantidad va justo antes del primer valor (o del hueco si no hay)
    q = ini + 4
    for _ in range(_tu32(datos, ini)):
        _c, q = _t_w(datos, q)
    salida = datos[:ini] + _u32b(len(refs)) + b"".join(codificar("w", str(x)) for x in refs) + datos[q:]
    e2, fin2 = _t_entrada(salida, 0, es_efecto, [])
    if fin2 != len(salida):
        raise ValueError("No pude escribir la lista de unidades.")
    return salida


def plantilla_con_valores(datos: bytes, es_efecto: bool, valores: Dict[str, str]) -> bytes:
    """Copia de un bloque (condición/efecto) con otros valores en los parámetros indicados por su
    clave (p. ej. {'EventID': '41'}). Solo cambia parámetros de un valor de texto."""
    e, fin = _t_entrada(datos, 0, es_efecto, [])
    if fin != len(datos):
        raise ValueError("La plantilla no es un bloque completo.")
    cambios = []
    for p in e["params"]:
        if p["clave"] in valores:
            if p["sin_valor"] or p.get("lista"):
                raise ValueError(f"El parámetro «{p['clave']}» no es un valor de texto simple.")
            c = p["valor"]
            ini = c.offset
            if p["tipo"] == 0x16:
                ini -= 4   # texto con botón «ID»: se escribe a mano, así que el id de la tabla queda en 0
                cambios.append((ini, c.fin, _u32b(0) + codificar("w", str(valores[p["clave"]]))))
            else:
                cambios.append((ini, c.fin, codificar("w", str(valores[p["clave"]]))))
    faltan = set(valores) - {p["clave"] for p in e["params"]}
    if faltan:
        raise ValueError("La plantilla no tiene: " + ", ".join(sorted(faltan)))
    salida = bytearray(datos)
    for ini, f, b in sorted(cambios, reverse=True):
        salida[ini:f] = b
    return bytes(salida)


def enlazar_fire_event(raw: bytes, origen: int, destino: int, plantilla: bytes):
    """Añade al final del trigger 'origen' un efecto «Fire Event» que enciende 'destino'.
    'plantilla' = bytes de un «Fire Event» guardado por el editor (biblioteca). Devuelve (nuevo, seg)."""
    est = _estructura_triggers(raw)
    _buscar_trigger(est, origen)
    _buscar_trigger(est, destino)
    if origen == destino:
        raise ValueError("Un trigger no se puede enlazar consigo mismo.")
    datos = plantilla_con_valores(plantilla, True, {"EventID": str(destino)})
    return agregar_entrada(raw, origen, True, datos)


# ---------------------------------------------------------------------------
# Asistente de conversaciones (receta de la v12: 7.25 y Apéndice B5)
# ---------------------------------------------------------------------------
#
# Trigger que la arranca (existente o nuevo) + [User Controls false] + un «Fire Event» por hijo (8.10, contexto 7.44).
# Hijo n: inactivo, slot nuevo, condición Timer = segundos desde que lo enciende el Fire Event (todos se
# encienden a la vez, así que los Timer son acumulados) y un efecto «Play Dialog» con su retrato.
# Último hijo «_Fin»: devuelve el control (si se quitó) y un «Play Dialog» con un espacio cierra el cuadro.
# [verificado en datos; en el juego falta confirmar que el Timer cuenta desde la activación (7.25, punto 7)]

def segundos_lectura(texto: str) -> int:
    """Estimación de la v12: 4 s + 0,07 s por carácter, redondeado hacia arriba."""
    import math
    return int(math.ceil(4 + 0.07 * len(texto.strip())))


def crear_conversacion(raw: bytes, spec: dict, plantillas: Dict[str, bytes]):
    """spec = {
        "origen": {"tipo": "existente", "id": n} | {"tipo": "nuevo", "nombre": s, "segundos": n},
        "base": prefijo de los hijos ("Inter" -> Inter_D1, Inter_D2…, Inter_Fin),
        "grupo": id de grupo para los triggers nuevos (None = el del trigger de origen),
        "cine": bool, "barras": bool, "cerrar_con_espacio": bool (sin cine), "inicio": segundos del 1.er diálogo,
        "lineas": [{"texto": s, "retrato": s, "segundos": n}]}   (el texto ya lleva «Nombre: …» si se quiso)
    plantillas = {"timer", "dialogo", "cine", "fire"} (bytes de la biblioteca).
    Devuelve (nuevo_raw, segmentos_encadenados, resumen)."""
    lineas = spec.get("lineas") or []
    if not lineas:
        raise ValueError("La conversación no tiene líneas.")
    for k in ("timer", "dialogo", "fire") + (("cine",) if spec.get("cine") else ()):
        if not plantillas.get(k):
            raise ValueError(f"Falta la plantilla «{k}» en la biblioteca.")
    base = (spec.get("base") or "Conv").strip()
    cadena: List = []
    r = raw

    def paso(res):
        nonlocal r
        r = res[0]
        cadena.append(res[1])
        return res[2:]

    timer = lambda s: plantilla_con_valores(plantillas["timer"], False, {"Param1": str(int(s))})  # noqa: E731
    dialogo = lambda sub, ret: plantilla_con_valores(plantillas["dialogo"], True,  # noqa: E731
                                                     {"Sound": "default", "EventID": "-1", "Ignore": "false",
                                                      "Subtitle": sub, "Portrait": ret})
    cine = lambda enter: plantilla_con_valores(plantillas["cine"], True, {"Active": "false" if enter else "true"})  # noqa: E731

    o = spec.get("origen") or {}
    est0 = _estructura_triggers(r)
    if o.get("tipo") == "nuevo":
        grupo_o = spec.get("grupo")
        (pid,) = paso(nuevo_trigger(r, (o.get("nombre") or base).strip(), grupo=grupo_o))
        paso(cambiar_campos_trigger(r, pid, slot=-1, activo=True))
        paso(agregar_entrada(r, pid, False, timer(o.get("segundos", 10))))
    else:
        pid = int(o.get("id"))
        _buscar_trigger(est0, pid)
    est = _estructura_triggers(r)
    grupo = spec.get("grupo")
    if grupo is None:
        g = next((g for g in est["grupos"] if pid in g["ids"]), None)
        grupo = g["gid"] if g else None

    t = int(spec.get("inicio", 1))
    hijos = []
    for i, ln in enumerate(lineas, 1):
        texto = str(ln.get("texto", ""))
        dur = int(ln.get("segundos") or segundos_lectura(texto))
        (cid,) = paso(nuevo_trigger(r, f"{base}_D{i}", grupo=grupo))
        paso(cambiar_campos_trigger(r, cid, slot=_slot_libre(_estructura_triggers(r)), activo=False))
        paso(agregar_entrada(r, cid, False, timer(t)))
        paso(agregar_entrada(r, cid, True, dialogo(texto, str(ln.get("retrato", "")))))
        hijos.append({"id": cid, "nombre": f"{base}_D{i}", "segundo": t, "duracion": dur})
        t += dur
    # (User Controls, a diferencia de Cinematic Mode, no cierra el cuadro de diálogo: hace falta el diálogo de un espacio)
    fin_efectos = [cine(False), dialogo(" ", "")] if spec.get("cine") else ([dialogo(" ", "")] if spec.get("cerrar_con_espacio") else [])
    if fin_efectos:
        (fid,) = paso(nuevo_trigger(r, f"{base}_Fin", grupo=grupo))
        paso(cambiar_campos_trigger(r, fid, slot=_slot_libre(_estructura_triggers(r)), activo=False))
        paso(agregar_entrada(r, fid, False, timer(t)))
        for ef_fin in fin_efectos:
            paso(agregar_entrada(r, fid, True, ef_fin))
        hijos.append({"id": fid, "nombre": f"{base}_Fin", "segundo": t, "duracion": 0})
    if spec.get("cine"):
        paso(agregar_entrada(r, pid, True, cine(True)))
    for h in hijos:
        paso(enlazar_fire_event(r, pid, h["id"], plantillas["fire"]))
    _verificar_resultado(r, len(est0["triggers"]) + len(hijos) + (1 if o.get("tipo") == "nuevo" else 0))
    return r, {"cadena": cadena}, {"origen": pid, "hijos": hijos, "total": t}


# ---------------------------------------------------------------------------
# 8.8 Escenas: una escena completa como cadena RECTA de triggers, con las reglas probadas en Rapa Nui
# (contexto v13, 7.40 y V16/19):
#  - camino recto: cada trigger enciende solo al siguiente (consejo del foro para que vuelva el minimapa);
#  - cada diálogo en su trigger, con Timer = lo que tarda en leerse el anterior (4 s + 0,07 s por letra);
#  - cinemática con «User Controls» (false / true), nunca «Cinematic Mode»: en una Batalla histórica este deja la
#    partida sin minimapa ni menús [confirmado en el juego, 31-10-2026; contexto 7.44];
#  - el trigger que devuelve el control solo lleva «User Controls true» + Fire Event;
#  - lo hostil (diplomacia «Enemy», ataques) y los objetivos van DESPUÉS, 1 s tras devolver el control
#    (en el mismo instante el aviso del objetivo sale con «super long description»);
#  - el cuadro de diálogo se cierra con un diálogo de un espacio.
# ---------------------------------------------------------------------------
def crear_escena(raw: bytes, spec: dict, pl: Dict[str, bytes]):
    """spec = {nombre, grupo | grupo_nuevo, cine: bool, camara: ref de unidad | "",
       inicio: {tipo: partida|trigger|llegar|ejercito_muerto, segundos, id, unidad, jugador, tipo_unidad, dist, ejercito},
       pasos: [{tipo: dialogo|esperar|mover|resaltar, …}], final: [{tipo: objetivo|completar|enemigos|mover|encender|victoria|derrota, …}]}
    pl = plantillas de la biblioteca por clave («E|Play Dialog»…). Devuelve (raw, segmentos, resumen)."""
    cadena: List = []
    r = raw

    def paso(res):
        nonlocal r
        r = res[0]
        cadena.append(res[1])
        return res[2:]

    def tpl(clave: str, es_efecto: bool, valores: Dict[str, object]) -> bytes:
        if not pl.get(clave):
            raise ValueError(f"Falta en la biblioteca la plantilla «{clave.split('|')[1]}». Abre un escenario que la use.")
        return plantilla_con_valores(pl[clave], es_efecto, {k: str(v) for k, v in valores.items()})

    est0 = _estructura_triggers(r)
    usados = {t["nombre"].lower() for t in est0["triggers"]}
    base = sugerir_nombre_trigger(str(spec.get("nombre") or "Escena"))
    k = 2
    while any(n.startswith(base.lower() + "_") or n == base.lower() for n in usados):
        base, k = f"{sugerir_nombre_trigger(str(spec.get('nombre') or 'Escena'))}{k}", k + 1
    grupo = spec.get("grupo")
    nuevo_g = str(spec.get("grupo_nuevo") or "").strip()
    if grupo is None and nuevo_g:
        ya = next((g for g in est0["grupos"] if g["nombre"].lower() == nuevo_g.lower()), None)
        grupo = ya["gid"] if ya is not None else paso(crear_grupo(r, nuevo_g))[0]
    cine = bool(spec.get("cine"))
    camara = str(spec.get("camara") or "").strip()
    ini = spec.get("inicio") or {"tipo": "partida", "segundos": 0}
    creados: List[dict] = []

    def trigger(sufijo: str, condiciones: List[bytes], efectos: List[bytes], activo: bool = False) -> int:
        nombre = f"{base}_{sufijo}"
        (tid,) = paso(nuevo_trigger(r, nombre, grupo=grupo))
        slot = -1 if activo else _slot_libre(_estructura_triggers(r))
        paso(cambiar_campos_trigger(r, tid, slot=slot, activo=activo))
        for c in condiciones:
            paso(agregar_entrada(r, tid, False, c))
        for e in efectos:
            paso(agregar_entrada(r, tid, True, e))
        creados.append({"id": tid, "nombre": nombre})
        return tid

    timer = lambda s: tpl("C|Timer", False, {"Param1": int(max(0, s))})  # noqa: E731
    dialogo = lambda texto, retrato: tpl("E|Play Dialog", True, {"Sound": "default", "EventID": "-1", "Ignore": "false",  # noqa: E731
                                                                 "Subtitle": texto, "Portrait": retrato})
    modo_cine = lambda on: tpl("E|User Controls", True, {"Active": "false" if on else "true"})  # noqa: E731
    camara_fija = lambda on: tpl("E|Camera Face Unit", True, {"DstObject": camara, "Timer_ms": 5000 if on else 1000,  # noqa: E731
                                                            "Enable": "true" if on else "false", "EventID": "-1"})

    def mover(p: dict) -> bytes:
        return tpl("E|Army Move", True, {"SrcArmy": p["ejercito"], "DstPoint": p["punto"], "EventID": "-1",
                                         "AttackMove": "true" if p.get("atacar") else "false", "Run": "false", "RunSpeed": "1.0"})

    # 1. Trigger de inicio: la condición elegida; quita el control al jugador y fija la cámara.
    tipo_ini = ini.get("tipo", "partida")
    if tipo_ini == "llegar":
        cond = [tpl("C|Units in Area", False, {"DstObject": ini["unidad"], "Player": ini.get("jugador", 1), "UnitType": ini.get("tipo_unidad") or "Unit",
                                               "Dist": ini.get("dist", 20), "Op": ">=", "Count": 1})]
    elif tipo_ini == "ejercito_muerto":
        cond = [tpl("C|Army Is Dead", False, {"SrcArmy": ini["ejercito"]})]
    else:
        cond = [timer(int(ini.get("segundos", 0)))]
    efectos_ini = ([modo_cine(True)] if cine else []) + ([camara_fija(True)] if camara else [])
    actual = trigger("Inicio", cond, efectos_ini, activo=tipo_ini != "trigger")
    origen = None
    if tipo_ini == "trigger":
        origen = int(ini["id"])
        _buscar_trigger(_estructura_triggers(r), origen)
        paso(enlazar_fire_event(r, origen, actual, pl["E|Fire Event"]))

    def encadenar(sufijo: str, espera: int, efectos: List[bytes]) -> int:
        nonlocal actual
        nuevo = trigger(sufijo, [timer(espera)], efectos)
        paso(enlazar_fire_event(r, actual, nuevo, pl["E|Fire Event"]))
        actual = nuevo
        return nuevo

    # 2. Pasos «durante»: cadena recta; «esperar» se suma a la espera del paso siguiente.
    espera, n, hubo_dialogo, t = 1, 0, False, 0
    for p in spec.get("pasos") or []:
        tp = p.get("tipo")
        if tp == "esperar":
            espera += max(0, int(p.get("segundos", 0)))
            continue
        n += 1
        if tp == "dialogo":
            texto = str(p.get("texto", "")).strip()
            encadenar(f"D{n}", espera, [dialogo(texto, str(p.get("retrato", "")))])
            t += espera
            espera, hubo_dialogo = segundos_lectura(texto), True
        elif tp == "mover":
            encadenar(f"P{n}", espera, [mover(p)])
            t += espera
            espera = 1
        elif tp == "resaltar":
            encadenar(f"P{n}", espera, [tpl("E|Highlight Units", True, {"SrcObject": p["unidad"], "Duration": int(p.get("segundos", 8))})])
            t += espera
            espera = 1
        else:
            raise ValueError(f"Paso desconocido: {tp}")

    # 3. Fin: con cinemática, un trigger que SOLO devuelve el control; un diálogo de un espacio cierra el cuadro.
    final = spec.get("final") or []
    if cine:
        encadenar("FinCine", espera, [modo_cine(False)])
        t += espera
        espera = 1
    efectos_fin: List[bytes] = []
    if camara:
        efectos_fin.append(camara_fija(False))
    if hubo_dialogo:
        efectos_fin.append(dialogo(" ", ""))
    enciende: List[int] = []
    for f in final:
        tf = f.get("tipo")
        if tf == "objetivo":
            efectos_fin += [tpl("E|Objective : Discover", True, {"Objective": f["objetivo"], "PlaySound": "true"}),
                            tpl("E|Objective : Show", True, {"Objective": f["objetivo"]})]
        elif tf == "completar":
            efectos_fin.append(tpl("E|Objective : Complete", True, {"Objective": f["objetivo"], "ForceComplete": "false", "PlaySound": "true"}))
        elif tf == "enemigos":
            a, b = f.get("jugador1", 1), f.get("jugador2", 2)
            efectos_fin += [tpl("E|Diplomacy", True, {"Player1": a, "Status": "Enemy", "Player2": b}),
                            tpl("E|Diplomacy", True, {"Player1": b, "Status": "Enemy", "Player2": a})]
        elif tf == "mover":
            efectos_fin.append(mover(f))
        elif tf == "encender":
            enciende.append(int(f["id"]))
        elif tf == "victoria":
            efectos_fin.append(tpl("E|You Win", True, {"DirectToMenu": "false"}))
        elif tf == "derrota":
            efectos_fin.append(tpl("E|You Lose", True, {}))
        else:
            raise ValueError(f"Acción final desconocida: {tf}")
    if efectos_fin or enciende:
        fin = encadenar("Final", espera, efectos_fin)
        t += espera
        est = _estructura_triggers(r)
        for d in enciende:
            _buscar_trigger(est, d)
            paso(enlazar_fire_event(r, fin, d, pl["E|Fire Event"]))
    _verificar_resultado(r, len(est0["triggers"]) + len(creados))
    return r, {"cadena": cadena}, {"creados": creados, "total": t, "origen": origen}


# ---------------------------------------------------------------------------
# Ejércitos (solo lectura) [formato verificado en datos en 1RAPA NUI V14, v13]
# ---------------------------------------------------------------------------
#
# Un bloque 'P3' por jugador con ejércitos; dentro, 'KB' con una cabecera de marcas y, justo antes de
# los ejércitos: u32 jugador | u32 siguiente_id | u32 n_ejercitos. Cada ejército:
#   'KA' + u32 tamaño | u32 6 | nombre (8 bits) | u32 id | i32 -1 | u32 n | u32 n2 | n ids de unidad
#   | u32 ? | u32 ? | u32 ? | 17 bytes
# Los «SelectionArmy-0…9» son los grupos de selección del jugador (no ejércitos del Army Editor).
# En los triggers un ejército se escribe «jugador,id» (p. ej. 0,16 = «Lagartos» de Gaia).

def leer_ejercitos(raw: bytes) -> List[dict]:
    """[{jugador, id, nombre, unidades: [ids], seleccion: bool, pos}] de todos los bloques de ejércitos."""
    salida: List[dict] = []
    p = raw.find(b"KA")
    vistos = set()
    while p >= 0:
        try:
            if p not in vistos and _tu32(raw, p + 6) == 6:
                # inicio de una lista: los 12 bytes anteriores son jugador | siguiente_id | n
                jugador, sig, n = _tu32(raw, p - 12), _tu32(raw, p - 8), _tu32(raw, p - 4)
                if jugador <= 16 and 0 < n <= 500 and sig < 100000:
                    q = p
                    lista = []
                    for _ in range(n):
                        if raw[q:q + 2] != b"KA" or _tu32(raw, q + 6) != 6:
                            raise ErrorTriggers("lista de ejércitos rara")
                        fin = q + 6 + _tu32(raw, q + 2)
                        nombre, r = _t_a(raw, q + 10)
                        aid = _tu32(raw, r)
                        nu = _tu32(raw, r + 8)
                        if nu > 5000 or r + 16 + 4 * nu > fin:
                            raise ErrorTriggers("unidades del ejército raras")
                        unidades = [_tu32(raw, r + 16 + 4 * k) for k in range(nu)]
                        lista.append({"jugador": jugador, "id": aid, "nombre": nombre, "unidades": unidades,
                                      "seleccion": nombre.startswith("SelectionArmy-"), "pos": q})
                        vistos.add(q)
                        q = fin
                    salida.extend(lista)
        except ErrorTriggers:
            pass
        p = raw.find(b"KA", p + 1)
    return salida


# Crear ejércitos y cambiar sus unidades [verificado en datos comparando Ejercito_0/1/2, guardados por
# el editor del juego]: el registro KA va al final de la lista del jugador; la cabecera pasa a
# siguiente_id + 1 y n + 1; crecen KB, P3, BP, PL (que lo envuelven, en ese orden), J1 y BG.

def _envolvente(raw: bytes, pos: int, etq: bytes) -> int:
    """Posición del bloque 'etq' más cercano que contiene 'pos'. (KB no termina justo antes de otra
    etiqueta: P3 lleva datos detrás; por eso solo se exige que contenga 'pos' y quepa en el archivo.)"""
    i = raw.rfind(etq, 0, pos)
    while i >= 0 and pos - i < 20_000_000:
        fin = i + 6 + _tu32(raw, i + 2)
        if pos <= fin <= len(raw):
            return i
        i = raw.rfind(etq, 0, i)
    raise ErrorTriggers(f"no encontré el bloque {etq.decode()} que envuelve los ejércitos")


def _cambio_ejercitos(raw: bytes, pos: int, quitar: int, nuevo_bytes: bytes, parches: List[Tuple[int, int]]):
    """Reemplaza raw[pos:pos+quitar] y suma la diferencia a KB, P3, BP y PL (J1 y BG los corrige _splice)."""
    delta = len(nuevo_bytes) - quitar
    for etq in (b"KB", b"P3", b"BP", b"PL"):
        i = _envolvente(raw, pos, etq)
        parches.append((i + 2, _tu32(raw, i + 2) + delta))
    return _splice(raw, [(pos, pos + quitar, nuevo_bytes)], parches)


def _lista_jugador(raw: bytes, jugador: int) -> List[dict]:
    lista = [e for e in leer_ejercitos(raw) if e["jugador"] == jugador]
    if not lista:
        raise ValueError(f"El jugador {jugador} no tiene lista de ejércitos en este escenario "
                         "(créale uno en el Army Editor del juego primero).")
    return sorted(lista, key=lambda e: e["pos"])


def crear_ejercito(raw: bytes, jugador: int, nombre: str):
    """Ejército vacío al final de la lista del jugador. Devuelve (nuevo, segmentos, id)."""
    nombre = (nombre or "").strip()
    if not nombre or len(nombre) > 60 or not all(32 <= ord(c) < 127 for c in nombre):
        raise ValueError("El nombre del ejército solo puede llevar letras sin tilde ni ñ, números, espacios y signos.")
    lista = _lista_jugador(raw, jugador)
    if any(e["nombre"].lower() == nombre.lower() for e in lista):
        raise ValueError(f"El jugador {jugador} ya tiene un ejército «{nombre}».")
    cab = lista[0]["pos"] - 12
    aid, n = _tu32(raw, cab + 4), _tu32(raw, cab + 8)
    # Los dos u32 tras las unidades: se copian de un ejército del usuario si hay (sentido sin confirmar).
    modelo = next((e for e in reversed(leer_ejercitos(raw)) if not e["seleccion"]), None)
    x = y = 0
    if modelo:
        r = modelo["pos"] + 10 + 4 + len(modelo["nombre"]) + 1 + 4 + 8 + 4 * len(modelo["unidades"]) + 4
        x = y = _tu32(raw, r)
    cuerpo = (_u32b(6) + codificar("a", nombre) + _u32b(aid) + struct.pack("<i", -1) + _u32b(0) + _u32b(0)
              + _u32b(x) + _u32b(y) + _u32b(0) + bytes(17))
    registro = b"KA" + _u32b(len(cuerpo)) + cuerpo
    ult = lista[-1]
    pos = ult["pos"] + 6 + _tu32(raw, ult["pos"] + 2)
    nuevo, seg = _cambio_ejercitos(raw, pos, 0, registro, [(cab + 4, aid + 1), (cab + 8, n + 1)])
    if not any(e["jugador"] == jugador and e["id"] == aid and e["nombre"] == nombre for e in leer_ejercitos(nuevo)):
        raise ValueError("El ejército no quedó escrito bien; no se aplicó.")
    _verificar_ejercitos(raw, nuevo)
    return nuevo, seg, aid


def poner_unidades_ejercito(raw: bytes, jugador: int, aid: int, unidades: List[int]):
    """Cambia la lista de unidades (números de unidades colocadas en el mapa). Devuelve (nuevo, segmentos)."""
    e = next((x for x in _lista_jugador(raw, jugador) if x["id"] == aid), None)
    if e is None:
        raise ValueError(f"No existe el ejército {jugador},{aid}.")
    if len(unidades) > 5000 or any(not (0 <= int(u) < 2 ** 31) for u in unidades):
        raise ValueError("Lista de unidades no válida.")
    r = e["pos"] + 10 + 4 + len(e["nombre"]) + 1 + 4 + 4          # posición de n
    viejo_fin = r + 8 + 4 * len(e["unidades"])
    bloque = _u32b(len(unidades)) + _u32b(len(unidades)) + b"".join(_u32b(int(u)) for u in unidades)
    tam_ka = _tu32(raw, e["pos"] + 2) + len(bloque) - (viejo_fin - r)
    nuevo, seg = _cambio_ejercitos(raw, r, viejo_fin - r, bloque, [(e["pos"] + 2, tam_ka)])
    e2 = next((x for x in leer_ejercitos(nuevo) if x["jugador"] == jugador and x["id"] == aid), None)
    if not e2 or e2["unidades"] != [int(u) for u in unidades]:
        raise ValueError("Las unidades no quedaron escritas bien; no se aplicó.")
    _verificar_ejercitos(raw, nuevo)
    return nuevo, seg


def _verificar_ejercitos(viejo: bytes, nuevo: bytes) -> None:
    if nuevo[:2] == b"BG" and struct.unpack_from("<I", nuevo, 2)[0] != len(nuevo) - 7:
        raise ValueError("El tamaño total quedó mal calculado; no se aplicó.")
    for leer in (_estructura_triggers, leer_objetivos):
        try:
            leer(viejo)
        except ErrorTriggers:
            continue
        try:
            leer(nuevo)
        except ErrorTriggers as exc:
            raise ValueError(f"El cambio dejó ilegible otra parte del escenario ({exc}); no se aplicó.")


# ---------------------------------------------------------------------------
# Mapa: terreno y unidades colocadas (solo lectura) [verificado en datos en Ejercito_2 (V14), v13]
# ---------------------------------------------------------------------------
#
# Dentro de J1:
#   'PT' | u32 0 | u32 n | n nombres (u32 largo + ascii + 0): tabla de protos del escenario, en el orden
#        del juego + mods; el «tipo» de cada unidad es un índice de esta tabla (1030 = ypMonitorLizard).
#   'TN' | u8 | 'T3' | u32 versión | 'TT' (nombres de terreno) | u32 ancho | u32 alto (casillas) | f32 metros
#        por casilla (2.0) | f32 | 'TT' (1 B/casilla) | 'TS' (u16/casilla) | 'WC' (u32/vértice) | 'WI' |
#        'WT' (1 B/casilla: 255 = tierra, otro valor = agua) | u32 n_vértices | n f32 alturas.
#        Rejillas por filas: la FILA es x y el largo de fila es el lado z: vértice = (x/m) * (alto+1) + (z/m),
#        casilla = (x/m) * alto + (z/m). Es decir, «ancho» va en x y «alto» en z (comprobado con la altura
#        de las unidades en un mapa de 155x165: error 0,16 m frente a 2,2 m con la otra orientación).
#   'Z1' | u32 n | u32 1 | u8 | n registros 'H1' separados casi siempre por u8 0 | u32 id del siguiente
#        (algunos llevan datos extra, como un nombre UTF-16). Cada 'H1':
#        'EN' (76 u 80) | u32 id | u32 0 | u32 jugador | u32 k (12 o 16) | k bytes | f32 x, y, z | giro 3x3 …
#        | [1 byte, solo en versiones recientes] | 'UN' (u32 largo + nombre interno) | u32 tipo | u32 tipo …
#   DOS NUMERACIONES [verificado en datos en Ejercito_2]: los EJÉRCITOS guardan el id de EN (Lagartos 0,16
#   = 17 ypMonitorLizard); los TRIGGERS (parámetros de unidad, p. ej. «Units in Area» DstObject 2899)
#   usan el número escrito en UN (2899 = CinematicBlock del jugador 1, registro EN 707).
# En los triggers un punto se escribe «x, y, z» con y = altura.

def _bloque_valido(raw: bytes, p: int, fin_max: int) -> bool:
    return p + 6 <= fin_max and raw[p] in _ALNUM and raw[p + 1] in _ALNUM and p + 6 + _tu32(raw, p + 2) <= fin_max


def tabla_protos(raw: bytes) -> List[str]:
    """Nombres de proto del escenario en su orden (el índice es el «tipo» de las unidades colocadas)."""
    for m in re.finditer(b"PT", raw):
        p = m.start()
        if p + 22 > len(raw) or _tu32(raw, p + 6) != 0:
            continue
        n, q, fin = _tu32(raw, p + 10), p + 14, p + 6 + _tu32(raw, p + 2)
        if not (0 < n < 100000) or fin > len(raw):
            continue
        nombres = []
        try:
            for _ in range(n):
                ln = _tu32(raw, q)
                if not (1 <= ln <= 200) or q + 4 + ln > fin or raw[q + 3 + ln] != 0:
                    raise ValueError
                nombres.append(raw[q + 4:q + 3 + ln].decode("latin-1")); q += 4 + ln
        except (ValueError, struct.error):
            continue
        return nombres
    return []


def _terreno(raw: bytes) -> Optional[dict]:
    for m in re.finditer(b"T3", raw):
        t3 = m.start()
        if raw[t3 - 7:t3 - 5] != b"TN" or raw[t3 + 10:t3 + 12] != b"TT":
            continue
        fin = t3 + 6 + _tu32(raw, t3 + 2)
        if fin > len(raw):
            continue
        q = t3 + 10 + 6 + _tu32(raw, t3 + 12)
        ancho, alto = _tu32(raw, q), _tu32(raw, q + 4)
        metros = struct.unpack_from("<f", raw, q + 8)[0]
        if not (8 <= ancho <= 4096 and 8 <= alto <= 4096 and 0.1 < metros < 100):
            continue
        q += 16
        bloques = {}
        while _bloque_valido(raw, q, fin) and raw[q:q + 2] not in bloques:
            bloques[raw[q:q + 2]] = q
            q += 6 + _tu32(raw, q + 2)
            if b"WT" in bloques:
                break
        nv = (ancho + 1) * (alto + 1)
        if b"WT" not in bloques or _tu32(raw, q) != nv or q + 4 + 4 * nv > fin:
            continue
        wt = bloques[b"WT"]
        return {"ancho": ancho, "alto": alto, "metros": metros,
                "alturas": struct.unpack_from(f"<{nv}f", raw, q + 4),
                "agua": raw[wt + 10:wt + 10 + ancho * alto] if _tu32(raw, wt + 6) == ancho * alto else b""}
    return None


def unidades_colocadas(raw: bytes, protos: Optional[List[str]] = None) -> List[dict]:
    """[{id, ref, jugador, tipo, nombre, x, y, z}] de las unidades puestas en el mapa (bloque Z1).
    id = número para los ejércitos; ref = número para los triggers (None si su nombre UN no es un número)."""
    protos = tabla_protos(raw) if protos is None else protos
    for m in re.finditer(b"Z1", raw):
        z = m.start()
        if raw[z + 15:z + 17] != b"H1":
            continue
        fin, n, p = z + 6 + _tu32(raw, z + 2), _tu32(raw, z + 6), z + 15
        if fin > len(raw):
            continue
        salida = []
        try:
            for _ in range(n):
                if raw[p:p + 2] != b"H1" or raw[p + 6:p + 8] != b"EN":
                    raise ValueError
                e, fin_h = p + 12, p + 6 + _tu32(raw, p + 2)
                un = e + _tu32(raw, p + 8)
                if raw[un:un + 2] != b"UN":
                    un += 1                             # en los escenarios DE recientes va 1 byte suelto
                    if raw[un:un + 2] != b"UN":
                        raise ValueError
                tipo = _tu32(raw, un + 6 + _tu32(raw, un + 2))
                ln = _tu32(raw, un + 6)
                nombre_un = raw[un + 10:un + 10 + ln].split(b"\0")[0].decode("latin-1") if ln < 64 else ""
                x, y, zz = struct.unpack_from("<3f", raw, e + 16 + _tu32(raw, e + 12))
                salida.append({"id": _tu32(raw, e), "ref": int(nombre_un) if nombre_un.isdigit() else None,
                               "jugador": _tu32(raw, e + 8), "tipo": tipo,
                               "nombre": protos[tipo] if tipo < len(protos) else f"tipo {tipo}",
                               "x": round(x, 2), "y": round(y, 2), "z": round(zz, 2)})
                if len(salida) == n:
                    break
                # Entre registros suele haber u8 0 | u32 id del siguiente, pero algunos llevan datos
                # extra (p. ej. un nombre UTF-16): se busca el siguiente 'H1' seguido de 'EN'.
                p = raw.find(b"H1", fin_h, min(fin, fin_h + 65536))
                while p >= 0 and raw[p + 6:p + 8] != b"EN":
                    p = raw.find(b"H1", p + 1, min(fin, fin_h + 65536))
                if p < 0:
                    raise ValueError
        except (ValueError, struct.error):
            continue
        return salida
    return []


def leer_mapa(raw: bytes) -> dict:
    """Terreno (tamaño, alturas por vértice, agua por casilla) y unidades colocadas."""
    protos = tabla_protos(raw)
    return {"terreno": _terreno(raw), "unidades": unidades_colocadas(raw, protos), "n_protos": len(protos)}


def altura_en(terreno: dict, x: float, z: float) -> float:
    """Altura del terreno en (x, z) interpolando entre los 4 vértices de la casilla."""
    lado, m = terreno["alto"] + 1, terreno["metros"]
    fx = min(max(x / m, 0.0), terreno["ancho"] - 1e-6)
    fz = min(max(z / m, 0.0), terreno["alto"] - 1e-6)
    i, j = int(fx), int(fz)
    a = terreno["alturas"]
    h00, h01, h10, h11 = a[i * lado + j], a[i * lado + j + 1], a[(i + 1) * lado + j], a[(i + 1) * lado + j + 1]
    dx, dz = fx - i, fz - j
    return (h00 * (1 - dx) + h10 * dx) * (1 - dz) + (h01 * (1 - dx) + h11 * dx) * dz


def imagen_terreno(terreno: dict) -> bytes:
    """PNG del relieve (un píxel por vértice): agua en azul, tierra de verde a marrón con sombreado.
    Filas de la imagen = z (de arriba abajo, invertido para que el norte quede arriba), columnas = x."""
    W, H, lado = terreno["ancho"], terreno["alto"], terreno["alto"] + 1
    a, agua, m = terreno["alturas"], terreno["agua"], terreno["metros"]
    secos = [a[i * lado + j] for i in range(W) for j in range(H) if not agua or agua[i * H + j] == 255]
    lo, hi = (min(secos), max(secos)) if secos else (min(a), max(a))
    filas = bytearray()
    for jz in range(H, -1, -1):
        filas.append(0)
        for ix in range(W + 1):
            h = a[ix * lado + jz]
            ci, cj = min(ix, W - 1), min(jz, H - 1)
            es_agua = bool(agua) and agua[ci * H + cj] != 255
            # sombreado: luz desde el noroeste
            dx = a[min(ix + 1, W) * lado + jz] - a[max(ix - 1, 0) * lado + jz]
            dz = a[ix * lado + min(jz + 1, H)] - a[ix * lado + max(jz - 1, 0)]
            luz = max(0.55, min(1.25, 1.0 + (-dx + dz) / (4 * m) * 0.9))
            if es_agua:
                prof = max(0.0, min(1.0, (lo - h) / 6 + 0.3))
                r, g, b = 70 - 40 * prof, 130 - 50 * prof, 185 - 35 * prof
                luz = 1.0
            else:
                t = (h - lo) / (hi - lo) if hi > lo else 0.0
                paleta = ((96, 140, 72), (140, 160, 90), (170, 150, 105), (140, 115, 90), (220, 215, 205))
                k = min(int(t * 4), 3); f = t * 4 - k
                r, g, b = (paleta[k][c] * (1 - f) + paleta[k + 1][c] * f for c in range(3))
            filas += bytes(max(0, min(255, int(v * luz))) for v in (r, g, b))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", W + 1, H + 1, 8, 2, 0, 0, 0))
            + ch(b"IDAT", zlib.compress(bytes(filas), 6)) + ch(b"IEND", b""))


# ---------------------------------------------------------------------------
# Copiar triggers de otro escenario (importar)
# ---------------------------------------------------------------------------
#
# Se copian los bytes de cada trigger tal cual (versión 10) y solo se cambian: el id (uno libre del
# destino), el slot (uno nuevo si tenía), los parámetros que apuntan a triggers (tipo 8: EventID de
# Fire Event, Desenc. de Play Dialog, Event de Counter…: al id nuevo si el destino también se copia, si
# no a -1) y los valores que el usuario pida reemplazar (unidades, ejércitos, objetivos, puntos).

CLASES_REFERENCIA = {4: "unidad", 17: "ejercito", 25: "objetivo", 5: "punto"}


def _referencias_trigger(t: dict) -> List[dict]:
    """[{clase, valor, clave}] de los parámetros que apuntan a cosas del mapa (sin listas)."""
    salida = []
    for e in t["condiciones"] + t["efectos"]:
        for p in e["params"]:
            clase = CLASES_REFERENCIA.get(p["tipo"])
            if not clase or p.get("sin_valor") or p.get("lista") or not p["valor"].texto.strip():
                continue
            salida.append({"clase": clase, "valor": p["valor"].texto.strip(), "clave": p["clave"]})
    return salida


def resumen_importable(raw: bytes) -> dict:
    """Lo que se puede copiar de un escenario: triggers con grupo, enlaces y referencias."""
    est = _estructura_triggers(raw)
    lectura = leer_triggers(raw)
    por_id = {t["id"]: t for t in lectura["triggers"]}
    grupo_de = {i: g["nombre"] for g in est["grupos"] for i in g["ids"]}
    triggers = []
    for t in est["triggers"]:
        lt = por_id[t["id"]]
        enlaces = []
        for e in lt["efectos"] + lt["condiciones"]:
            for p in e["params"]:
                if p["tipo"] == 8 and not p.get("sin_valor"):
                    try:
                        v = int(p["valor"].texto.strip())
                    except ValueError:
                        continue
                    if v >= 0:
                        enlaces.append(v)
        triggers.append({"id": t["id"], "nombre": t["nombre"], "activo": t["activo"], "grupo": grupo_de.get(t["id"], ""),
                         "condiciones": [e["nombre"] for e in lt["condiciones"]], "efectos": [e["nombre"] for e in lt["efectos"]],
                         "enlaces": enlaces, "referencias": _referencias_trigger(lt)})
    return {"triggers": triggers, "grupos": [g["nombre"] for g in est["grupos"]]}


def importar_triggers(raw: bytes, raw_origen: bytes, ids: List[int], reemplazos: Dict[Tuple[str, str], str]):
    """Copia los triggers 'ids' de raw_origen al final de raw. reemplazos = {(clase, valor): nuevo}.
    Devuelve (nuevo_raw, segmentos_encadenados, {"mapa": {id_viejo: id_nuevo}, "avisos": [...], "nombres": [...]})."""
    est_o = _estructura_triggers(raw_origen)
    elegidos = [t for t in est_o["triggers"] if t["id"] in set(ids)]
    if not elegidos:
        raise ValueError("No elegiste ningún trigger.")
    grupo_de_o = {i: g["nombre"] for g in est_o["grupos"] for i in g["ids"]}
    cadena: List = []
    r = raw
    est = _estructura_triggers(r)
    n0 = len(est["triggers"])

    def paso(res):
        nonlocal r
        r = res[0]
        cadena.append(res[1])
        return res[2:]

    # 1) Grupos: los del origen, por nombre; se crean los que falten.
    nombres_g = {g["nombre"].lower(): g["gid"] for g in est["grupos"]}
    for t in elegidos:
        ng = grupo_de_o.get(t["id"], "")
        if ng and ng.lower() not in nombres_g and ng.lower() != est_o["grupos"][0]["nombre"].lower():
            (gid,) = paso(crear_grupo(r, ng))
            nombres_g[ng.lower()] = gid
    # 2) Ids nuevos y nombres sin repetir.
    est = _estructura_triggers(r)
    siguiente = _id_libre(est)
    mapa = {}
    for t in elegidos:
        mapa[t["id"]] = siguiente
        siguiente += 1
    usados = {t["nombre"].lower() for t in est["triggers"]}
    avisos: List[str] = []
    nombres: List[str] = []
    # 3) Cada trigger: bytes del origen con id, slot, enlaces y referencias cambiados.
    for t in elegidos:
        b = bytearray(raw_origen[t["ini"]:t["fin"]])
        lt, _fin = _t_trigger(bytes(b), 0, [])
        cambios = []
        nombre = t["nombre"]
        if nombre.lower() in usados:
            k = 2
            while f"{nombre}_{k}".lower() in usados:
                k += 1
            nombre = f"{nombre}_{k}"
            avisos.append(f"Ya había un trigger «{t['nombre']}»: el copiado se llama «{nombre}».")
            c = lt["nombre"]
            cambios.append((c.offset, c.fin, codificar("w", nombre)))
        usados.add(nombre.lower())
        nombres.append(nombre)
        for e in lt["condiciones"] + lt["efectos"]:
            for p in e["params"]:
                if p.get("sin_valor") or p.get("lista"):
                    continue
                c, v = p["valor"], p["valor"].texto.strip()
                if p["tipo"] == 8:
                    try:
                        destino = int(v)
                    except ValueError:
                        continue
                    if destino < 0:
                        continue
                    if destino in mapa:
                        nuevo_v = str(mapa[destino])
                    else:
                        nuevo_v = "-1"
                        nombre_d = next((x["nombre"] for x in est_o["triggers"] if x["id"] == destino), f"ID {destino}")
                        avisos.append(f"«{nombre}»: su «{e['nombre']}» apuntaba a «{nombre_d}», que no se copió; quedó en -1 (ninguno).")
                    if nuevo_v != v:
                        cambios.append((c.offset, c.fin, codificar("w", nuevo_v)))
                    continue
                clase = CLASES_REFERENCIA.get(p["tipo"])
                if clase and (clase, v) in reemplazos and reemplazos[(clase, v)].strip() and reemplazos[(clase, v)].strip() != v:
                    cambios.append((c.offset, c.fin, codificar("w", reemplazos[(clase, v)].strip())))
        for ini, fin, nb in sorted(cambios, key=lambda x: x[0], reverse=True):
            b[ini:fin] = nb
        struct.pack_into("<I", b, 4, mapa[t["id"]])
        # El slot está tras el nombre (que pudo cambiar de largo): se vuelve a leer.
        lt2, _f = _t_trigger(bytes(b), 0, [])
        slot_pos = lt2["nombre"].fin
        slot = None
        if t["slot"] >= 0:
            slot = _slot_libre(_estructura_triggers(r))
            struct.pack_into("<i", b, slot_pos, slot)
        est = _estructura_triggers(r)
        ng = grupo_de_o.get(t["id"], "")
        gid = nombres_g.get(ng.lower()) if ng else None
        grupo = next((g for g in est["grupos"] if g["gid"] == gid), est["grupos"][0] if est["grupos"] else None)
        paso(_alta_trigger(r, est, bytes(b), mapa[t["id"]], grupo, slot))
    _verificar_resultado(r, n0 + len(elegidos))
    return r, {"cadena": cadena}, {"mapa": {str(k): v for k, v in mapa.items()}, "avisos": avisos, "nombres": nombres}


# ---------------------------------------------------------------------------
# Recetas de triggers completos (victoria por tiempo, derrota, oleadas, contador, cerrar diálogo)
# ---------------------------------------------------------------------------
#
# Cada receta crea triggers nuevos a partir de plantillas de la biblioteca. «arranque»:
#   {"tipo": "inicio"}             -> los triggers de entrada empiezan activos (Timer desde el segundo 0)
#   {"tipo": "enlace", "id": n}    -> empiezan inactivos y el trigger n los enciende con Fire Event
#                                     (sus Timer cuentan desde ese momento; hipótesis de la v12)
# Plantillas: timer, always, isalive, isdead, armyisdead, unitsinarea, youwin, youlose,
#             armydeploy, armymove, counter, dialogo, fire.

RECETAS = ("victoria_tiempo", "derrota", "oleadas", "contador", "cerrar_dialogo", "cinematica", "convertir",
           "patrulla", "defensa", "ataque_ia", "reaccion", "escolta", "caceria", "refuerzos", "ruta_ataque", "ordenes_ia")
# 8.11 IA con planes: valores que usan las campañas del juego (197 escenarios leídos): EvaluationFrequency 5 (no el
# 1000 por defecto del editor), Priority 50, GatherDistance 25, EngageRange 25-50. En «AI Create Attack Plan» el
# parámetro Player es el jugador ATACADO, nunca el dueño del ejército (verificado en datos: 63 de 63).
IA_EVAL, IA_PRIORIDAD, IA_REUNION = "5", "50", "25"
DIFICULTADES = {"todas": None, "faciles": ("<=", "1"), "media": ("==", "2"), "dificiles": (">=", "3")}


def plantilla_highlight_units(stop: bytes) -> bytes:
    """«Highlight Units» en formato v10 cuando la biblioteca no lo tiene (solo hay ejemplos v9 en las campañas).
    Cabecera y parámetros como los guarda el editor; la cola (true + 3 scripts) es la de «Stop Current Control
    Actions» (mismo trUnitSelect) con la tercera línea del ejemplo v9. El juego lo aceptó y lo guardó tal cual
    en «1RAPA NUI V15_cine2» (25-10-2026)."""
    a8 = lambda s: _u32b(len(s) + 1) + s.encode("latin-1") + b"\0"  # noqa: E731
    w16 = lambda s: _u32b(len(s)) + s.encode("utf-16-le")  # noqa: E731
    cola = stop[stop.index(b"\x05\x00\x00\x00true\x00"):]
    cola = cola.replace(a8("trUnitCinematicRemoveControlAction();"), a8("trUnitHighlight(%Duration%, false);"))
    param = lambda clave, etq, tipo, valor: (_u32b(FMT10["param"]) + a8(clave) + a8(etq) + _u32b(tipo) + _u32b(1)  # noqa: E731
                                             + w16(valor) + b"\0")
    datos = (_u32b(FMT10["entrada"]) + a8("Highlight Units") + a8("Highlight Units") + _u32b(2)
             + param("SrcObject", "Units", 4, "0") + param("Duration", "Seconds", 2, "10") + cola)
    e, fin = _t_entrada(datos, 0, True, [])
    if fin != len(datos) or e["scripts"][-1] != "trUnitHighlight(%Duration%, false);":
        raise ValueError("No pude armar «Highlight Units».")
    return datos


def mover_trigger_al_principio(raw: bytes, tid: int):
    """Pone el trigger 'tid' el primero de la lista de TR (mismo tamaño; solo cambia el orden). Consejo del
    foro para las cinemáticas: «una entrada limpia a tu primer trigger, con la prioridad arriba del todo»
    (25-10-2026; con eso volvió el minimapa tras el modo cine). Devuelve (nuevo, segmentos)."""
    est = _estructura_triggers(raw)
    t = _buscar_trigger(est, tid)
    p0 = est["triggers"][0]
    if p0["id"] == tid:
        return raw, [(0, len(raw), 0)]
    ti, tf, a = t["ini"], t["fin"], p0["ini"]
    nuevo = raw[:a] + raw[ti:tf] + raw[a:ti] + raw[tf:]
    seg = [(0, a, 0), (ti, tf, a), (a, ti, a + (tf - ti)), (tf, len(raw), tf)]
    est2 = _estructura_triggers(nuevo)
    if est2["triggers"][0]["id"] != tid or len(est2["triggers"]) != len(est["triggers"]):
        raise ValueError("El trigger no quedó el primero; no se aplicó.")
    return nuevo, sorted(seg)


def seguimientos_camara(raw: bytes) -> List[dict]:
    """[{nombre, ms}] de los seguimientos de cámara (bloque CT al final de BG). 'ms' = el float que va justo
    antes del nombre (10000 en «Seguimiento_1» de V15): parece la duración [hipótesis, sin confirmar]."""
    salida: List[dict] = []
    p = raw.rfind(b"CT")
    while p > 0:
        tam = _tu32(raw, p + 2)
        if p + 6 + tam <= len(raw) and tam < 10_000_000 and raw[p + 6 + tam:p + 8 + tam] in (b"CM", b"PI", b"SR", b"AS", b""):
            break
        p = raw.rfind(b"CT", 0, p)
    if p <= 0:
        return salida
    fin = p + 6 + _tu32(raw, p + 2)
    for m in re.finditer(rb"(?s)(....)([A-Za-z_][A-Za-z0-9_ \-]{1,58})\x00", raw[p + 6:fin]):
        q = p + 6 + m.start()
        if _tu32(raw, q) != len(m.group(2)) + 1:
            continue
        ms = struct.unpack_from("<f", raw, q - 4)[0] if q - 4 > p else 0.0
        salida.append({"nombre": m.group(2).decode("latin-1"), "ms": int(ms) if 100 <= ms <= 3_600_000 else None})
    return salida


# 8.13 Efectos que ningún escenario usa (sin plantilla en la biblioteca): se construyen con la definición del juego
# (trigger\triggerdata.xml: parámetros, tipo y la línea XS). Formato de una entrada de efecto [verificado en datos:
# reconstruye byte a byte todas las plantillas de la biblioteca cuyos parámetros son de un solo valor]:
#   u32 3 | nombre (8 bits) | etiqueta (8 bits) | u32 n_params | por parámetro: u32 5 | clave (8 bits) |
#   etiqueta (8 bits) | u32 tipo | u32 1 | valor (UTF-16) | [u8 0 si el tipo es decimal, unidad, punto o evento]
#   | 'true' (8 bits) | u32 n_scripts | por script: script (8 bits) | u32 0 | u8 0 | y al final u8 0
TIPOS_PARAM = {"long": 0, "string": 1, "float": 2, "bool": 3, "area": 5, "player": 6, "sound": 7, "event": 8, "camtrack": 9,
               "tech": 10, "techstatus": 11, "protounit": 13, "resource": 14, "operator": 15, "alliance": 16, "group": 17,
               "camerainfo": 18, "unitstance": 19, "stringid": 22, "pufield": 24, "objective": 25, "traderoute": 26,
               "unittype": 27, "civilization": 29, "pudatafield": 32, "puactionunittypefield": 34, "purelativity": 35,
               "arithmeticoperator": 39, "soundsimple": 41}


TIPOS_CON_BYTE = {2, 4, 5, 8}     # float, unit, area, event [verificado en datos: 113 de 113 en la biblioteca]


def construir_efecto(nombre: str, params: List[Tuple[str, str, int, str]], scripts: List[str],
                     etiqueta: Optional[str] = None) -> bytes:
    """Entrada de efecto nueva: params = [(clave, etiqueta, tipo, valor)]. Solo parámetros de un valor (no listas
    de unidades ni textos con ID de la tabla, tipo 22)."""
    b = _u32b(3) + codificar("a", nombre) + codificar("a", nombre if etiqueta is None else etiqueta) + _u32b(len(params))
    for clave, etq, tipo, valor in params:
        if tipo == 22:
            raise ValueError(f"{nombre}: el parámetro {clave} (texto con ID) no se puede construir así.")
        b += _u32b(5) + codificar("a", clave) + codificar("a", etq) + _u32b(tipo) + _u32b(1) + codificar("w", str(valor))
        if tipo in TIPOS_CON_BYTE:
            b += b"\x00"
    b += codificar("a", "true") + _u32b(len(scripts))
    for s in scripts:
        b += codificar("a", s) + _u32b(0) + b"\x00"
    return b + b"\x00"


def _lista_ejercitos(spec: dict, clave: str = "ejercitos") -> List[str]:
    ejs = [e.strip() for e in str(spec.get(clave) or "").replace(";", "\n").splitlines() if e.strip()]
    for e in ejs:
        if not re.fullmatch(r"\d+,\d+", e):
            raise ValueError(f"«{e}» no es un ejército («jugador,id», p. ej. 2,13).")
    return ejs


def _lista_puntos(texto) -> List[str]:
    pts = [p.strip() for p in str(texto or "").replace(";", "\n").splitlines() if p.strip()]
    for p in pts:
        if not re.fullmatch(r"-?[\d.]+,\s*-?[\d.]+,\s*-?[\d.]+", p):
            raise ValueError(f"«{p}» no es un punto «x, y, z».")
    return pts


def _receta_ia(receta: str, spec: dict, base: str, tpl, trigger, paso, raw_actual) -> str:
    """8.11 Recetas de IA con planes, según los patrones de las campañas del juego (contexto 7.46):
    patrulla en bucle con vuelta segura (age3challenges03), defensa de zonas (zhb2, challenges09), oleadas con plan de
    ataque (zhb4) y reacción que cancela un plan y crea otro (ycc3 «red_ambush», yic3 «BackDoorCounter»)."""
    plan = lambda sufijo: re.sub(r"[^A-Za-z0-9_]", "_", f"{base}_{sufijo}")  # noqa: E731
    conds_extra = []
    dif = DIFICULTADES.get(str(spec.get("dificultad") or "todas"))
    if dif:
        conds_extra.append(tpl("difficulty", False, {"Op": dif[0], "Level": dif[1]}))
    viva = str(spec.get("mientras_vivo") or "").strip()
    if viva:
        conds_extra.append(tpl("isalive", False, {"SrcObject": viva}))

    def defensa(ej: str, punto: str, nombre_plan: str) -> bytes:
        return tpl("defendplan", True, {"SrcArmy": ej, "PlanName": nombre_plan, "Area": punto, "EngageRange": int(spec.get("alcance", 35)),
                                        "EvaluationFrequency": IA_EVAL, "GatherDistance": int(spec.get("reunion", IA_REUNION)),
                                        "Priority": IA_PRIORIDAD})

    def mover(ej: str, punto: str, evento: int = -1, ataque: bool = True) -> bytes:
        return tpl("armymove", True, {"SrcArmy": ej, "DstPoint": punto, "EventID": evento, "AttackMove": "true" if ataque else "false",
                                      "Run": "false", "RunSpeed": "1.0"})

    def aparecer(ej: str, punto: str, primera: bool) -> List[bytes]:
        n_uni = int(spec.get("unidades", 0) or 0)
        if n_uni <= 0:
            return []
        return [tpl("armydeploy", True, {"SrcArmy": ej, "ProtoName": str(spec.get("tipo") or "Musketeer").strip(), "Location": punto,
                                         "Count": n_uni, "Heading": "0", "Clear": "true" if primera else "false"})]

    if receta == "patrulla":
        # Bucle: cada paso manda al ejército al siguiente punto y, al llegar (EventID del Army Move), enciende el
        # siguiente paso. «_Seguro» repite la orden a los N s por si algo la cortó; el paso siguiente lo apaga.
        ejs = _lista_ejercitos(spec)
        pts = _lista_puntos(spec.get("puntos"))
        if len(ejs) != 1:
            raise ValueError("Elige un ejército para la patrulla.")
        if len(pts) < 2:
            raise ValueError("La patrulla necesita al menos 2 puntos.")
        ej, seg = ejs[0], max(5, int(spec.get("seguro", 25)))
        ataque = bool(spec.get("ataque", True))
        pasos = [trigger(f"{base}_{i + 1}", [tpl("always", False, {})] + (conds_extra if i == 0 else []), [], entrada=(i == 0))
                 for i in range(len(pts))]
        seguros = [trigger(f"{base}_{i + 1}_Seguro", [tpl("timer", False, {"Param1": seg})], [], entrada=False, activo=False)
                   for i in range(len(pts))]
        r_pasos = len(pts)
        for i in range(r_pasos):
            sig = pasos[(i + 1) % r_pasos]
            orden = mover(ej, pts[i], sig, ataque)
            for d in (orden, tpl("fire", True, {"EventID": seguros[i]}), tpl("disable", True, {"EventID": seguros[i - 1]})):
                paso(agregar_entrada(raw_actual(), pasos[i], True, d))
            paso(agregar_entrada(raw_actual(), seguros[i], True, orden))
        if spec.get("agresivo", True):
            paso(agregar_entrada(raw_actual(), pasos[0], True, tpl("stance", True, {"SrcArmy": ej, "Stance": "Aggressive"}), 0))
        return f"Patrulla de {ej} por {len(pts)} puntos en bucle; si se atasca, repite la orden a los {seg} s."

    if receta == "defensa":
        ejs, punto = _lista_ejercitos(spec), str(spec.get("punto") or "").strip()
        if not ejs or not punto:
            raise ValueError("Elige los ejércitos y el punto que defienden.")
        origen = str(spec.get("origen_punto") or punto).strip()
        efectos = []
        for i, ej in enumerate(ejs, 1):
            efectos += aparecer(ej, origen, True)
            efectos.append(defensa(ej, punto, plan(i)))
        trigger(base, [tpl("always", False, {})] + conds_extra, efectos)
        return (f"{len(ejs)} ejército(s) defienden ese punto: atacan lo que entre a {int(spec.get('alcance', 35))} m y vuelven a "
                f"{int(spec.get('reunion', IA_REUNION))} m. Planes: {plan(1)}…")

    if receta == "ataque_ia":
        # Oleadas que no van a un punto fijo: el plan de ataque de la IA busca y ataca al jugador objetivo en la zona.
        ejs, destino = _lista_ejercitos(spec), str(spec.get("destino") or "").strip()
        origen = str(spec.get("origen_punto") or "").strip()
        if not ejs or not destino or not origen:
            raise ValueError("Elige ejército, dónde aparecen y la zona que atacan.")
        n_ol = max(1, min(50, int(spec.get("cantidad", 3))))
        t0, cada = int(spec.get("primera", 60)), max(1, int(spec.get("intervalo", 120)))
        if int(spec.get("unidades", 0) or 0) <= 0:
            raise ValueError("Indica cuántas unidades tiene cada oleada.")
        victima = str(int(spec.get("jugador_objetivo", 1)))
        if victima == str(ejs[0].split(",")[0]):
            raise ValueError("El jugador atacado no puede ser el dueño del ejército.")
        for i in range(n_ol):
            ej = ejs[i % len(ejs)]
            trigger(f"{base}_{i + 1}", [tpl("timer", False, {"Param1": t0 + i * cada})] + conds_extra,
                    aparecer(ej, origen, True) + [tpl("attackplan", True, {"SrcArmy": ej, "PlanName": plan(i + 1), "Player": victima,
                                                                            "Area": destino, "EngageRange": int(spec.get("alcance", 50)),
                                                                            "EvaluationFrequency": IA_EVAL, "Priority": IA_PRIORIDAD})])
        return f"{n_ol} oleadas con plan de ataque contra el jugador {victima}: la primera a los {t0} s, una cada {cada} s."

    def cancelar_viejos(dueno: str) -> List[bytes]:
        viejo = str(spec.get("plan_viejo") or "").strip()
        return [tpl("killplan", True, {"Player": dueno, "PlanName": nom})
                for nom in [x.strip() for x in viejo.replace(";", ",").split(",") if x.strip()]]

    def arranque_efectos(condiciones: List[bytes], efectos: List[bytes]) -> None:
        trigger(base, (condiciones or [tpl("always", False, {})]) + conds_extra, efectos)

    # 8.13 Recetas con los efectos de IA que ningún escenario usaba (plantillas construidas con la definición del juego).
    if receta == "escolta":
        # «AI Defend Unit List»: como las torres defendidas de la campaña zhb2 (único uso oficial).
        ejs, protegido = _lista_ejercitos(spec), str(spec.get("protegido") or "").strip()
        if not ejs or not protegido:
            raise ValueError("Elige los ejércitos que escoltan y el ejército protegido.")
        if protegido in ejs:
            raise ValueError("Un ejército no puede escoltarse a sí mismo.")
        arranque_efectos([], [tpl("defendunits", True, {"SrcArmy": ej, "DefendedArmy": protegido, "PlanName": plan(i), "EvaluationFrequency": IA_EVAL,
                                                        "GatherDistance": int(spec.get("reunion", 35)), "Priority": IA_PRIORIDAD})
                              for i, ej in enumerate(ejs, 1)])
        return f"{len(ejs)} ejército(s) escoltan a {protegido}: lo siguen y atacan a quien se le acerque."

    if receta == "caceria":
        ejs, presa = _lista_ejercitos(spec), str(spec.get("presa") or "").strip()
        if not ejs or not presa:
            raise ValueError("Elige los ejércitos que cazan y el ejército que persiguen.")
        if presa in ejs:
            raise ValueError("Un ejército no puede perseguirse a sí mismo.")
        efectos = cancelar_viejos(ejs[0].split(",")[0])
        efectos += [tpl("attackunits", True, {"SrcArmy": ej, "ArmyToAttack": presa, "PlanName": plan(i), "Priority": IA_PRIORIDAD})
                    for i, ej in enumerate(ejs, 1)]
        arranque_efectos([], efectos)
        return f"{len(ejs)} ejército(s) persiguen al ejército {presa} vaya donde vaya [efecto sin uso conocido: sin probar en el juego]."

    if receta == "refuerzos":
        ejs, nombre_plan = _lista_ejercitos(spec), re.sub(r"[^A-Za-z0-9_]", "_", str(spec.get("plan") or "").strip())
        if len(ejs) != 1 or not nombre_plan:
            raise ValueError("Elige un ejército de refuerzo y el nombre del plan al que se suma.")
        ej = ejs[0]
        modo = str(spec.get("cuando") or "tiempo")
        if modo == "muerte":
            vigilado = str(spec.get("vigilado") or "").strip()
            if not vigilado:
                raise ValueError("Elige el ejército cuya muerte trae los refuerzos.")
            conds = [tpl("armyisdead", False, {"SrcArmy": vigilado})]
        else:
            conds = [tpl("timer", False, {"Param1": int(spec.get("segundos", 120))})]
        punto = str(spec.get("origen_punto") or "").strip()
        if int(spec.get("unidades", 0) or 0) > 0 and not punto:
            raise ValueError("Indica dónde aparecen los refuerzos.")
        arranque_efectos(conds, (aparecer(ej, punto, True) if punto else []) + [tpl("addtoplan", True, {"SrcArmy": ej, "PlanName": nombre_plan})])
        return f"Refuerzos: {ej} se suma al plan «{nombre_plan}» " + ("cuando muera ese ejército." if modo == "muerte" else f"a los {int(spec.get('segundos', 120))} s.") \
            + " [efecto sin uso conocido: sin probar en el juego]"

    if receta == "ruta_ataque":
        # Oleada con plan de ataque que sigue un camino: crea la ruta (inicio, puntos, destino), crea el plan y le asigna
        # la última ruta creada. Experimental: ningún escenario del juego usa estos efectos.
        ejs, destino, origen = _lista_ejercitos(spec), str(spec.get("destino") or "").strip(), str(spec.get("origen_punto") or "").strip()
        pts = _lista_puntos(spec.get("puntos"))
        if len(ejs) != 1 or not destino or not origen:
            raise ValueError("Elige el ejército, dónde aparecen y la zona que atacan.")
        if int(spec.get("unidades", 0) or 0) <= 0:
            raise ValueError("Indica cuántas unidades tiene la oleada.")
        ej = ejs[0]; dueno = ej.split(",")[0]; victima = str(int(spec.get("jugador_objetivo", 1)))
        if victima == dueno:
            raise ValueError("El jugador atacado no puede ser el dueño del ejército.")
        efectos = [tpl("ruta", True, {"Player": dueno, "Name": plan("Ruta"), "StartPoint": origen, "DstPoint": destino})]
        efectos += [tpl("rutapunto", True, {"Player": dueno, "Waypoint": p}) for p in pts]
        efectos += aparecer(ej, origen, True)
        efectos.append(tpl("attackplan", True, {"SrcArmy": ej, "PlanName": plan(1), "Player": victima, "Area": destino, "EngageRange": int(spec.get("alcance", 50)),
                                                "EvaluationFrequency": IA_EVAL, "Priority": IA_PRIORIDAD}))
        efectos.append(tpl("planruta", True, {"Player": dueno, "PlanName": plan(1)}))
        arranque_efectos([tpl("timer", False, {"Param1": int(spec.get("primera", 60))})], efectos)
        return f"Oleada con ruta ({len(pts)} puntos de paso) contra el jugador {victima} [EXPERIMENTAL: efectos sin uso conocido]."

    if receta == "ordenes_ia":
        # Órdenes a un jugador controlado por la IA del juego (como el menú de órdenes a un aliado). Solo con jugadores que
        # juegan una partida normal (aldeanos, economía); no mueven un ejército concreto.
        jug, accion = str(int(spec.get("jugador", 2))), str(spec.get("accion") or "")
        if accion == "defender":
            e = tpl("cdefend", True, {"Player": jug, "Area": str(spec.get("punto") or "").strip()})
        elif accion == "atacar":
            e = tpl("cattack", True, {"Player": jug, "ArmyToAttack": str(spec.get("objetivo_ej") or "").strip()})
        elif accion == "entrenar":
            e = tpl("ctrain", True, {"SendToPlayerID": jug, "UnitType": str(spec.get("tipo") or "").strip()})
        elif accion == "puesto":
            e = tpl("cclaim", True, {"SendToPlayerID": jug, "Area": str(spec.get("punto") or "").strip()})
        elif accion == "cancelar":
            e = tpl("ccancel", True, {"SendToPlayerID": jug})
        else:
            raise ValueError("Elige qué se le ordena al jugador.")
        if accion in ("defender", "puesto") and not str(spec.get("punto") or "").strip():
            raise ValueError("Elige el punto.")
        if accion == "atacar" and not str(spec.get("objetivo_ej") or "").strip():
            raise ValueError("Elige el ejército que debe atacar.")
        if accion == "atacar" and str(spec.get("objetivo_ej")).split(",")[0].strip() == jug:
            raise ValueError("Ese ejército es del mismo jugador que recibe la orden: elige uno enemigo.")
        if accion == "entrenar" and not str(spec.get("tipo") or "").strip():
            raise ValueError("Elige el tipo de unidad.")
        arranque_efectos([], [e])
        return f"Orden «{accion}» al jugador {jug} (lo decide su IA)."

    # reaccion: algo pasa → la IA cancela lo que hacía y responde (emboscada, contraataque, socorro).
    ejs, destino = _lista_ejercitos(spec), str(spec.get("destino") or "").strip()
    if not ejs or not destino:
        raise ValueError("Elige qué ejércitos responden y adónde van.")
    d = spec.get("disparador") or {}
    modo, jug = d.get("modo"), str(d.get("jugador") or "1")
    if modo == "zona":
        cond = tpl("unitsinarea", False, {"DstObject": str(d.get("centro") or "").strip(), "Player": jug, "UnitType": str(d.get("tipo") or "Unit"),
                                          "Dist": str(d.get("radio") or 25), "Op": ">=", "Count": "1"})
    elif modo == "visto":
        cond = tpl("armylos", False, {"SrcArmy": str(d.get("ejercito") or "").strip(), "PlayerID": jug})
    elif modo == "dano":
        cond = tpl("percentdamaged", False, {"SrcObject": str(d.get("unidad") or "").strip(), "Op": ">=", "Percent": str(d.get("porcentaje") or 20)})
    elif modo == "muerte":
        cond = tpl("isdead", False, {"SrcObject": str(d.get("unidad") or "").strip()})
    else:
        raise ValueError("Elige qué dispara la reacción.")
    efectos = []
    viejo = str(spec.get("plan_viejo") or "").strip()
    if viejo:
        for nom in [x.strip() for x in viejo.replace(";", ",").split(",") if x.strip()]:
            efectos.append(tpl("killplan", True, {"Player": ejs[0].split(",")[0], "PlanName": nom}))
    for i, ej in enumerate(ejs, 1):
        if spec.get("defender", True):
            efectos.append(defensa(ej, destino, plan(i)))
        efectos.append(mover(ej, destino, -1, True))
    for tid in spec.get("apagar") or []:
        efectos.append(tpl("disable", True, {"EventID": int(tid)}))
    if spec.get("aviso", True):
        efectos.append(tpl("flare", True, {"PlayerID": "1", "Duration": "4", "Position": destino, "Flash": "true"}))
    trigger(base, [cond] + conds_extra, efectos)
    return (f"Reacción: {len(ejs)} ejército(s) acuden atacando" + (" y se quedan defendiendo la zona" if spec.get("defender", True) else "")
            + (f"; cancela {viejo}" if viejo else "") + (f"; apaga {len(spec.get('apagar') or [])} trigger(s)" if spec.get("apagar") else "") + ".")


def crear_receta(raw: bytes, spec: dict, pl: Dict[str, bytes]):
    """Devuelve (nuevo_raw, segmentos_encadenados, {"creados": [{id, nombre}], "mensaje"})."""
    receta = spec.get("receta")
    if receta not in RECETAS:
        raise ValueError("Receta desconocida.")
    base = re.sub(r"[^A-Za-z0-9_]", "_", str(spec.get("nombre") or receta).strip()) or receta
    cadena: List = []
    r = raw
    est0 = _estructura_triggers(r)
    creados: List[dict] = []

    def paso(res):
        nonlocal r
        r = res[0]
        cadena.append(res[1])
        return res[2:]

    def tpl(clave: str, es_efecto: bool, valores: Dict[str, str]) -> bytes:
        if not pl.get(clave):
            raise ValueError(f"Falta en la biblioteca la plantilla «{clave}». Abre un escenario que la use.")
        return plantilla_con_valores(pl[clave], es_efecto, {k: str(v) for k, v in valores.items()})

    arr = spec.get("arranque") or {"tipo": "inicio"}
    enlace = arr.get("tipo") == "enlace"
    origen = int(arr["id"]) if enlace else None
    if enlace:
        _buscar_trigger(est0, origen)
    grupo = spec.get("grupo")
    # Grupo nuevo con nombre (regla del usuario: los triggers siempre en un grupo con sentido). Si ya hay uno
    # con ese nombre, se usa ese.
    nuevo_g = str(spec.get("grupo_nuevo") or "").strip()
    if grupo is None and nuevo_g:
        ya = next((g for g in est0["grupos"] if g["nombre"].lower() == nuevo_g.lower()), None)
        if ya is not None:
            grupo = ya["gid"]
        else:
            (grupo,) = paso(crear_grupo(r, nuevo_g))
    if grupo is None and enlace:
        g = next((g for g in est0["grupos"] if origen in g["ids"]), None)
        grupo = g["gid"] if g else None

    def trigger(nombre: str, condiciones: List[bytes], efectos: List[bytes], entrada: bool = True,
                activo: Optional[bool] = None) -> int:
        """Crea un trigger. 'entrada' = lo arranca la receta (activo desde el inicio o encendido por el enlace)."""
        (tid,) = paso(nuevo_trigger(r, nombre, grupo=grupo))
        if activo is None:
            activo = entrada and not enlace
        slot = _slot_libre(_estructura_triggers(r)) if not activo else -1
        paso(cambiar_campos_trigger(r, tid, slot=slot, activo=activo))
        for c in condiciones:
            paso(agregar_entrada(r, tid, False, c))
        for e in efectos:
            paso(agregar_entrada(r, tid, True, e))
        creados.append({"id": tid, "nombre": nombre, "entrada": entrada})
        return tid

    def vigilancia(v: dict, viva: bool) -> bytes:
        """Condición que vigila una unidad, un ejército o un tipo de unidad en un área."""
        modo = v.get("modo")
        if modo == "unidad":
            return tpl("isalive" if viva else "isdead", False, {"SrcObject": str(v["unidad"]).strip()})
        if modo == "ejercito":
            if viva:
                raise ValueError("Con un ejército solo se puede vigilar que esté muerto (Army Is Dead).")
            return tpl("armyisdead", False, {"SrcArmy": str(v["ejercito"]).strip()})
        if modo == "area":
            return tpl("unitsinarea", False, {"DstObject": str(v["centro"]).strip(), "Player": str(v.get("jugador", 1)),
                                              "UnitType": str(v.get("tipo") or "Unit").strip(), "Dist": str(v.get("radio", 20)),
                                              "Op": ">=" if viva else "<", "Count": "1"})
        raise ValueError("Elige qué se vigila: una unidad, un ejército o un tipo de unidad en un área.")

    mensaje = ""
    if receta == "victoria_tiempo":
        seg = int(spec.get("segundos", 1800))
        trigger(base, [tpl("timer", False, {"Param1": seg}), vigilancia(spec.get("vigilancia") or {}, True)],
                [tpl("youwin", True, {"DirectToMenu": "false"})])
        mensaje = f"Victoria a los {seg} s si lo vigilado sigue en pie."
    elif receta == "derrota":
        trigger(base, [vigilancia(spec.get("vigilancia") or {}, False)], [tpl("youlose", True, {})])
        mensaje = "Derrota cuando muera lo vigilado."
    elif receta == "oleadas":
        n = max(1, min(50, int(spec.get("cantidad", 3))))
        t0, paso_s = int(spec.get("primera", 60)), max(1, int(spec.get("intervalo", 120)))
        ejercitos = [e.strip() for e in str(spec.get("ejercitos") or "").replace(";", "\n").splitlines() if e.strip()]
        if not ejercitos:
            raise ValueError("Escribe al menos un ejército («jugador,id», p. ej. 2,13).")
        for i in range(n):
            ej, t = ejercitos[i % len(ejercitos)], t0 + i * paso_s
            trigger(f"{base}_{i + 1}", [tpl("timer", False, {"Param1": t})],
                    [tpl("armydeploy", True, {"SrcArmy": ej, "ProtoName": spec.get("tipo", "Musketeer"), "Location": spec["origen_punto"],
                                              "Count": int(spec.get("unidades", 5)), "Heading": "0",
                                              "Clear": "true" if spec.get("borrar") else "false"})])
            trigger(f"{base}_{i + 1}_Ataca", [tpl("timer", False, {"Param1": t + int(spec.get("espera", 2))})],
                    [tpl("armymove", True, {"SrcArmy": ej, "DstPoint": spec["destino"], "EventID": "-1",
                                            "AttackMove": "true" if spec.get("ataque", True) else "false",
                                            "Run": "false", "RunSpeed": "1.0"})])
        mensaje = f"{n} oleadas: la primera a los {t0} s, una cada {paso_s} s."
    elif receta == "contador":
        seg = int(spec.get("segundos", 1800))
        final = spec.get("final", "nada")
        evento = "-1"
        if final in ("victoria", "derrota"):
            evento = str(trigger(f"{base}_Fin", [tpl("always", False, {})],
                                 [tpl("youwin", True, {"DirectToMenu": "false"}) if final == "victoria" else tpl("youlose", True, {})],
                                 entrada=False, activo=False))
        elif final == "enlace":
            _buscar_trigger(_estructura_triggers(r), int(spec["final_id"]))
            evento = str(int(spec["final_id"]))
        nombre_c = re.sub(r"[^A-Za-z0-9_]", "_", str(spec.get("contador") or base))
        trigger(base, [tpl("timer", False, {"Param1": int(spec.get("empieza", 0))})],
                [tpl("counter", True, {"Name": nombre_c, "Start": seg, "Stop": "0",
                                       "Msg": str(spec.get("mensaje") or "Time left"), "Event": evento})])
        mensaje = f"Contador de {seg} s" + {"victoria": " que da la victoria al llegar a 0.", "derrota": " que da la derrota al llegar a 0.",
                                            "enlace": " que enciende un trigger al llegar a 0."}.get(final, ".")
    elif receta == "convertir":
        # 8.8 Convertir grupos con contador (patrón de iTaukei, 1RAPA NUI 19): un trigger por ejército que se
        # cumple cuando la unidad que convierte (p. ej. el chamán) se acerca al ejército; lo pasa al jugador y
        # suma 1 a una variable. «_Fin» completa el objetivo cuando la variable llega al número de grupos.
        # «Army Distance to Unit» no depende de que siga vivo un líder concreto [sin probar en el juego].
        ejercitos = [e.strip() for e in str(spec.get("ejercitos") or "").replace(";", "\n").splitlines() if e.strip()]
        quien = str(spec.get("convierte") or "").strip()
        if not ejercitos:
            raise ValueError("Marca al menos un ejército que convertir.")
        if not quien:
            raise ValueError("Elige en el mapa la unidad que convierte (p. ej. el chamán).")
        jug, radio = str(spec.get("jugador", 1)), str(spec.get("radio", 10))
        var = re.sub(r"[^A-Za-z0-9_]", "_", base)
        for i, ej in enumerate(ejercitos, 1):
            trigger(f"{base}_{i}", [tpl("armydistunit", False, {"SrcArmy": ej, "DstObject": quien, "Op": "<=", "Dist": radio})],
                    [tpl("armyconvert", True, {"SrcArmy": ej, "PlayerID": jug}),
                     tpl("qvmod", True, {"QVName": var, "Oper": "+", "Value": "1"})])
        efectos_fin = []
        if str(spec.get("objetivo") or "").strip():
            efectos_fin.append(tpl("completar", True, {"Objective": str(spec["objetivo"]).strip(), "ForceComplete": "false", "PlaySound": "true"}))
        final = spec.get("final", "nada")
        if final == "victoria":
            efectos_fin.append(tpl("youwin", True, {"DirectToMenu": "false"}))
        elif final == "derrota":
            efectos_fin.append(tpl("youlose", True, {}))
        fin = trigger(f"{base}_Fin", [tpl("qvcheck", False, {"QuestVar": var, "Op": ">=", "Value": str(len(ejercitos))})], efectos_fin)
        if final == "enlace":
            _buscar_trigger(_estructura_triggers(r), int(spec["final_id"]))
            paso(enlazar_fire_event(r, fin, int(spec["final_id"]), pl["fire"]))
        mensaje = f"{len(ejercitos)} grupos que se convierten al acercarse la unidad {quien}; la variable «{var}» los cuenta."
    elif receta in ("patrulla", "defensa", "ataque_ia", "reaccion", "escolta", "caceria", "refuerzos", "ruta_ataque", "ordenes_ia"):
        mensaje = _receta_ia(receta, spec, base, tpl, trigger, paso, lambda: r)
    elif receta == "cerrar_dialogo":
        if not enlace:
            raise ValueError("Para cerrar un diálogo, elige el trigger que lo muestra (arranque «encendido por»).")
        seg = int(spec.get("segundos", 8))
        trigger(base, [tpl("timer", False, {"Param1": seg})], [tpl("dialogo", True, {"Sound": "default", "EventID": "-1",
                                                                                    "Ignore": "false", "Subtitle": " ", "Portrait": ""})])
        mensaje = f"A los {seg} s, un diálogo con un espacio sustituye al cuadro (queda un cuadro pequeño)."
    elif receta == "cinematica":
        # Semilla de cinemática de entrada: el patrón que funcionó en Rapa Nui (V15_cine9-11, 25-10-2026):
        #  Base (Always, activo, el PRIMERO de la lista): texto de lugar/fecha sobre negro (sin modo cine: con él
        #    el Overlay Text no sale) [+ sin bonus del centro urbano] → Base_Inicio.
        #  Base_Inicio (Timer = s de negro): vuelve la imagen, User Controls false, seguimiento → Base_Personajes al acabar.
        #  Base_Personajes (Timer 0): cámara fija en la unidad, primer diálogo, resaltado → Base_Fin.
        #  Base_Fin (Timer N): SOLO User Controls true → Base_Objetivo. (8.10: antes Cinematic Mode, que deja sin
        #    interfaz las Batallas históricas; contexto 7.44.)
        #  Base_Objetivo (Timer 1): suelta la cámara, cierra el diálogo y descubre el objetivo (1 s después: si es en el
        #    mismo instante, el aviso sale con «super long description»).
        lugar =str(spec.get("lugar") or "").strip()
        negro = max(0, int(spec.get("negro", 3)))
        track = str(spec.get("seguimiento") or "").strip()
        unidad = str(spec.get("unidad") or "").strip()
        texto = str(spec.get("dialogo") or "").strip()
        retrato = str(spec.get("retrato") or "").strip()
        resaltado = max(0, int(spec.get("resaltado", 12)))
        duracion = max(1, int(spec.get("duracion", 30)))
        objetivo = str(spec.get("objetivo") or "").strip()
        timer = lambda s: tpl("timer", False, {"Param1": s})  # noqa: E731
        fire = lambda d: tpl("fire", True, {"EventID": d})  # noqa: E731
        cine = lambda on: tpl("cine", True, {"Active": "false" if on else "true"})  # noqa: E731
        cara = lambda on: tpl("camface", True, {"DstObject": unidad, "Timer_ms": "5000" if on else "1000",  # noqa: E731
                                                "Enable": "true" if on else "false", "EventID": "-1"})
        fundido = lambda a_negro: tpl("fade", True, {"R": 0, "G": 0, "B": 0, "Duration": 0 if a_negro else 1000,  # noqa: E731
                                                     "Delay": 0, "Fade": "true" if a_negro else "false", "EventID": "-1"})
        # Del último al primero, para conocer los ids de los enlaces.
        cierre = [tpl("dialogo", True, {"Sound": "default", "EventID": "-1", "Ignore": "false", "Subtitle": " ", "Portrait": ""})] if texto else []
        ef = ([cara(False)] if unidad else []) + cierre + ([tpl("descubrir", True, {"Objective": objetivo, "PlaySound": "true"}),
                                                   tpl("mostrar", True, {"Objective": objetivo})] if objetivo else [])
        t_obj = trigger(f"{base}_Objetivo", [timer(1)], ef, entrada=False, activo=False)
        t_fin = trigger(f"{base}_Fin", [timer(duracion)], [cine(False), fire(t_obj)], entrada=False, activo=False)
        ef = [cara(True)] if unidad else []
        if texto:
            ef.append(tpl("dialogo", True, {"Sound": "default", "EventID": "-1", "Ignore": "false", "Subtitle": texto, "Portrait": retrato}))
        if unidad and resaltado:
            resaltar = pl.get("resaltar") or plantilla_highlight_units(pl["stopcca"])
            ef.append(plantilla_con_valores(resaltar, True, {"SrcObject": unidad, "Duration": str(resaltado)}))
        t_pers = trigger(f"{base}_Personajes", [timer(0)], ef + [fire(t_fin)], entrada=False, activo=False)
        ef = [fundido(False), cine(True)]
        ef.append(tpl("camtrack", True, {"TrackName": track, "EventID": t_pers, "BlendWithGameCamera": "false", "BlendTime": "0"})
                  if track else fire(t_pers))
        t_ini = trigger(f"{base}_Inicio", [timer(negro)], ef, entrada=False, activo=False)
        ef = ([tpl("overlay", True, {"Text": lugar, "Duration": "3.0", "PosX": "-1", "PosY": "-1", "Width": "-1", "Background": "None"})]
              if lugar else []) + [fundido(True)]
        if spec.get("sin_bonus_cu"):
            ef.append(tpl("tcspawn", True, {"Player": "1", "AllowSpawning": "false"}))
        t_ent = trigger(base, [tpl("always", False, {})], ef + [fire(t_ini)])
        if not enlace:
            paso(mover_trigger_al_principio(r, t_ent))
        mensaje = (f"Cinemática «{base}»: {negro} s de negro" + (f" con «{lugar}»" if lugar else "")
                   + (f", seguimiento «{track}»" if track else ", sin seguimiento")
                   + f", {duracion} s hasta devolver el control" + (", objetivo al final" if objetivo else "") + ".")
    if enlace:
        for c in creados:
            if c["entrada"]:
                paso(enlazar_fire_event(r, origen, c["id"], pl.get("fire") or b""))
    _verificar_resultado(r, len(est0["triggers"]) + len(creados))
    return r, {"cadena": cadena}, {"creados": creados, "mensaje": mensaje, "origen": origen}


# ---------------------------------------------------------------------------
# Objetivos (bloque OM, contexto 7.18) [formato verificado en datos en PADUA y en 1RAPA NUI V14]
# ---------------------------------------------------------------------------
#
# 'OM' + u32 tamaño | u32 versión (9) | u32 siguiente_id | u32 n_objetivos | registros | cola
# registro: u32 id | NOMBRE (w) | i32 -1 | u32 0 | u32 id_texto | TEXTO (w) | i32 id_pista | PISTA (w)
#           | 41 bytes de banderas
# cola:     u32 id_meta | META GENERAL (w) | u32 id_título | TÍTULO DEL ESCENARIO (w) | 20 ceros
# Los id_* son de la tabla de textos: 0 en los escenarios del usuario (texto a mano; -1 visto en una
# pista vacía de V14) y, en las campañas oficiales, ids como 84223 con el texto «{84223}».
# Banderas: bytes 4, 5, 10 y 11 = visible desde el inicio [verificado en datos]; byte 13 = principal
# [hipótesis]; byte 6 = 1 en los dos objetivos de Hanu de V14 [significado sin confirmar].
# El bloque está dentro de W7 y J1 (y BG): _splice suma el cambio de tamaño a todos ellos.

OBJ_BYTES_VISIBLE = (4, 5, 10, 11)
OBJ_BYTE_PRINCIPAL = 13
OBJ_BANDERAS_NUEVO = bytes(13) + b"\x01" + bytes(27)   # oculto y principal, como «Raise up the guardians»


def _w_en(raw: bytes, p: int) -> Tuple[Cadena, int]:
    largo = _tu32(raw, p)
    if largo > 20000 or p + 4 + 2 * largo > len(raw):
        raise ErrorTriggers(f"texto de objetivo no válido en {p}")
    return Cadena(p, "w", raw[p + 4:p + 4 + 2 * largo].decode("utf-16le", "replace"), 4 + 2 * largo), p + 4 + 2 * largo


def leer_objetivos(raw: bytes) -> dict:
    """Objetivos, meta y título del escenario. Lanza ErrorTriggers si no encuentra un bloque OM legible."""
    ultimo = "no encontré el bloque de objetivos (OM)"
    p = raw.find(b"OM")
    while p >= 0:
        try:
            tam = _tu32(raw, p + 2)
            fin = p + 6 + tam
            if 48 <= tam and fin <= len(raw) - 2 and raw[fin] in _ALNUM and raw[fin + 1] in _ALNUM \
                    and _tu32(raw, p + 6) == 9:
                q = p + 6
                sig_id, n = _tu32(raw, q + 4), _tu32(raw, q + 8)
                if n > 1000:
                    raise ErrorTriggers("cantidad de objetivos rara")
                n_pos, q = q + 8, q + 12
                objetivos = []
                for _ in range(n):
                    # Los u32 entre textos son ids de la tabla de textos (0 = escrito a mano; en las campañas
                    # oficiales, p. ej. 84223, y el texto guardado es «{84223}»). [verificado en datos, v13]
                    ini = q
                    oid = _tu32(raw, q)
                    nombre, q = _w_en(raw, q + 4)
                    texto_id = struct.unpack_from("<i", raw, q + 8)[0]
                    q += 12
                    texto, q = _w_en(raw, q)
                    pista_id = struct.unpack_from("<i", raw, q)[0]
                    q += 4
                    pista, q = _w_en(raw, q)
                    flags_pos = q
                    q += 41
                    if q > fin:
                        raise ErrorTriggers("un objetivo se pasa del final del bloque")
                    objetivos.append({"id": oid, "ini": ini, "fin": q, "nombre": nombre, "texto": texto, "pista": pista,
                                      "texto_id": texto_id, "pista_id": pista_id,
                                      "flags_pos": flags_pos, "flags": raw[flags_pos:flags_pos + 41]})
                cola = q
                meta_id = struct.unpack_from("<i", raw, q)[0]
                meta, q = _w_en(raw, q + 4)
                titulo_id = struct.unpack_from("<i", raw, q)[0]
                titulo, q = _w_en(raw, q + 4)
                if q + 20 != fin:
                    raise ErrorTriggers("el bloque de objetivos no termina donde se esperaba")
                return {"om": p, "tam": tam, "final": fin, "sig_id": sig_id, "sig_id_pos": p + 10, "n_pos": n_pos,
                        "cola": cola, "objetivos": objetivos, "meta": meta, "titulo": titulo,
                        "meta_id": meta_id, "titulo_id": titulo_id}
        except ErrorTriggers as exc:
            ultimo = str(exc)
        p = raw.find(b"OM", p + 1)
    raise ErrorTriggers(ultimo)


def _objetivo(om: dict, oid: int) -> dict:
    for o in om["objetivos"]:
        if o["id"] == oid:
            return o
    raise ValueError(f"No existe el objetivo con ID {oid}.")


def _verificar_objetivos(nuevo: bytes, esperado: int) -> None:
    try:
        om = leer_objetivos(nuevo)
    except ErrorTriggers as exc:
        raise ValueError(f"El cambio dejó los objetivos ilegibles ({exc}); no se aplicó.")
    if len(om["objetivos"]) != esperado:
        raise ValueError("El cambio no dejó la cantidad esperada de objetivos; no se aplicó.")
    if nuevo[:2] == b"BG" and struct.unpack_from("<I", nuevo, 2)[0] != len(nuevo) - 7:
        raise ValueError("El tamaño total quedó mal calculado; no se aplicó.")
    try:
        _estructura_triggers(nuevo)
    except ErrorTriggers:
        pass   # escenarios sin triggers v10: nada que comprobar


def crear_objetivo(raw: bytes, nombre: str = "Objetivo nuevo"):
    """Añade un objetivo (oculto y principal) al final de la lista. Devuelve (nuevo, segmentos, id)."""
    om = leer_objetivos(raw)
    oid = max([om["sig_id"]] + [o["id"] + 1 for o in om["objetivos"]])
    registro = (_u32b(oid) + codificar("w", nombre) + b"\xff\xff\xff\xff" + bytes(8) + codificar("w", "")
                + _u32b(0) + codificar("w", "") + OBJ_BANDERAS_NUEVO)
    parches = [(om["n_pos"], len(om["objetivos"]) + 1), (om["sig_id_pos"], oid + 1)]
    nuevo, seg = _splice(raw, [(om["cola"], om["cola"], registro)], parches)
    _verificar_objetivos(nuevo, len(om["objetivos"]) + 1)
    return nuevo, seg, oid


def borrar_objetivo(raw: bytes, oid: int):
    """Quita el objetivo; su id no se reutiliza (siguiente_id no cambia). Devuelve (nuevo, segmentos)."""
    om = leer_objetivos(raw)
    o = _objetivo(om, oid)
    nuevo, seg = _splice(raw, [(o["ini"], o["fin"], b"")], [(om["n_pos"], len(om["objetivos"]) - 1)])
    _verificar_objetivos(nuevo, len(om["objetivos"]) - 1)
    return nuevo, seg


def cambiar_banderas_objetivo(raw: bytes, oid: int, visible: Optional[bool] = None,
                              principal: Optional[bool] = None):
    """Visible desde el inicio (bytes 4, 5, 10, 11) y principal (byte 13). No cambia el tamaño."""
    om = leer_objetivos(raw)
    o = _objetivo(om, oid)
    salida = bytearray(raw)
    if visible is not None:
        for b in OBJ_BYTES_VISIBLE:
            salida[o["flags_pos"] + b] = 1 if visible else 0
    if principal is not None:
        salida[o["flags_pos"] + OBJ_BYTE_PRINCIPAL] = 1 if principal else 0
    nuevo = bytes(salida)
    _verificar_objetivos(nuevo, len(om["objetivos"]))
    return nuevo, [(0, len(raw), 0)]


def estado_objetivo(o: dict) -> dict:
    f = o["flags"]
    return {"visible": all(f[b] for b in OBJ_BYTES_VISIBLE), "principal": bool(f[OBJ_BYTE_PRINCIPAL]),
            "otras": [i for i, b in enumerate(f) if b and i not in OBJ_BYTES_VISIBLE + (OBJ_BYTE_PRINCIPAL,)]}



# ---------------------------------------------------------------------------
# Slot y activo de la cabecera del trigger (7.8 del contexto v5)
# ---------------------------------------------------------------------------
#
# Cabecera de 13 bytes tras el nombre: slot (i32) | u8 | activo (u32) | u32.
#   - `activo` 1 = el trigger empieza activo; 0 = solo se enciende con un Activate Trigger.
#   - `slot` -1 es lo normal; el editor del juego escribe slots únicos (2, 3, 4...) en los triggers
#     que son destino de un Activate Trigger. En las pruebas, un Activate Trigger solo funcionó si
#     el destino tenía un slot único. [hipótesis fuerte; escribirlos desde código aún no está
#     probado en el juego]
# Estos cambios no alteran el tamaño del archivo: solo se parchean 4 bytes.

SLOT_MINIMO_DESTINO = 2


def _slot_libre(est: dict) -> int:
    """Siguiente slot único: el mayor existente + 1 (empezando en 2), y nunca menos que el
    contador de «siguiente slot» de TR+22, que el editor del juego va subiendo (7.25)."""
    usados = [t["slot"] for t in est["triggers"] if t["slot"] >= 0]
    mayor = max([SLOT_MINIMO_DESTINO - 1] + usados) + 1
    contador = est.get("sig_slot", 0)
    return max(mayor, contador) if contador < 100000 else mayor


def slot_valido(est: dict, trigger: dict) -> bool:
    """True si el trigger tiene un slot >= 2 que no comparte con ningún otro."""
    s = trigger["slot"]
    if s < SLOT_MINIMO_DESTINO:
        return False
    return sum(1 for t in est["triggers"] if t["slot"] == s) == 1


def _parchear_cabeceras(raw: bytes, cambios: Dict[int, Tuple[Optional[int], Optional[int]]]):
    """cambios = {id_trigger: (slot o None, activo o None)}. Devuelve (nuevo, segmentos)."""
    est = _estructura_triggers(raw)
    salida = bytearray(raw)
    for tid, (slot, activo) in cambios.items():
        t = _buscar_trigger(est, tid)
        if slot is not None:
            struct.pack_into("<i", salida, t["slot_pos"], int(slot))
        if activo is not None:
            # Solo el byte +5: los bytes +6.. son otras banderas (en PADUA el +6 vale 1; 7.18).
            salida[t["activo_pos"]] = 1 if activo else 0
    # TR+22 guarda el «siguiente slot» (7.25, hipótesis fuerte): mantenerlo por encima del mayor usado.
    nuevos_slots = [int(s) for s, _a in cambios.values() if s is not None]
    if nuevos_slots and max(nuevos_slots) >= est["sig_slot"]:
        struct.pack_into("<I", salida, est["sig_slot_pos"], max(nuevos_slots) + 1)
    nuevo = bytes(salida)
    _verificar_resultado(nuevo, len(est["triggers"]))
    est2 = _estructura_triggers(nuevo)
    for tid, (slot, activo) in cambios.items():
        t2 = _buscar_trigger(est2, tid)
        if slot is not None and t2["slot"] != int(slot):
            raise ValueError("El slot no quedó escrito bien; no se aplicó.")
        if activo is not None and t2["activo"] != (1 if activo else 0):
            raise ValueError("El valor «activo» no quedó escrito bien; no se aplicó.")
    return nuevo, [(0, len(raw), 0)]


def cambiar_campos_trigger(raw: bytes, tid: int, slot: Optional[int] = None, activo: Optional[bool] = None):
    """Cambia el slot y/o el campo activo de un trigger. Devuelve (nuevo_raw, segmentos)."""
    if slot is None and activo is None:
        raise ValueError("No hay nada que cambiar.")
    if slot is not None and not (-1 <= int(slot) <= 100000):
        raise ValueError("El slot debe ser -1 o un número entre 0 y 100000.")
    return _parchear_cabeceras(raw, {tid: (slot, activo)})


def asignar_slot_unico(raw: bytes, tid: int):
    """Da al trigger un slot nuevo y único. Devuelve (nuevo_raw, segmentos, slot)."""
    est = _estructura_triggers(raw)
    _buscar_trigger(est, tid)
    slot = _slot_libre(est)
    nuevo, seg = _parchear_cabeceras(raw, {tid: (slot, None)})
    return nuevo, seg, slot


def asignar_slots_destinos(raw: bytes, destinos: List[int]):
    """Asegura que cada trigger de 'destinos' tenga un slot válido (>= 2 y único); los que ya lo
    tienen no se tocan. Devuelve (nuevo_raw, segmentos, [(id, slot_nuevo), ...])."""
    est = _estructura_triggers(raw)
    siguiente = _slot_libre(est)
    cambios: Dict[int, Tuple[Optional[int], Optional[int]]] = {}
    asignados: List[Tuple[int, int]] = []
    for tid in dict.fromkeys(destinos):
        try:
            t = _buscar_trigger(est, tid)
        except ValueError:
            continue
        if slot_valido(est, t):
            continue
        cambios[tid] = (siguiente, None)
        asignados.append((tid, siguiente))
        siguiente += 1
    if not cambios:
        return raw, [(0, len(raw), 0)], []
    nuevo, seg = _parchear_cabeceras(raw, cambios)
    return nuevo, seg, asignados


def resumen_cabeceras(raw: bytes) -> List[dict]:
    """[{id, nombre, slot, activo}] de todos los triggers (para pruebas y diagnóstico)."""
    est = _estructura_triggers(raw)
    return [{"id": t["id"], "nombre": t["nombre"], "slot": t["slot"], "activo": t["activo"]}
            for t in est["triggers"]]


def borrar_trigger(raw: bytes, tid: int):
    """Quita el trigger 'tid'. Su id no se reutiliza. Devuelve (nuevo_raw, segmentos)."""
    est = _estructura_triggers(raw)
    t = _buscar_trigger(est, tid)
    reemplazos = [(t["ini"], t["fin"], b"")]
    parches = [(est["cuenta_pos"], len(est["triggers"]) - 1)]
    for g in est["grupos"]:
        if tid in g["ids"]:
            k = g["ids"].index(tid)
            reemplazos.append((g["ids_ini"] + 4 * k, g["ids_ini"] + 4 * k + 4, b""))
            parches.append((g["n_pos"], len(g["ids"]) - 1))
    nuevo, seg = _splice(raw, reemplazos, parches)
    _verificar_resultado(nuevo, len(est["triggers"]) - 1)
    return nuevo, seg


def _lista_entradas(t: dict, es_efecto: bool):
    return t["efectos"] if es_efecto else t["condiciones"]


def bytes_de_entrada(raw: bytes, tid: int, es_efecto: bool, idx: int) -> bytes:
    est = _estructura_triggers(raw)
    lista = _lista_entradas(_buscar_trigger(est, tid), es_efecto)
    if not 0 <= idx < len(lista):
        raise ValueError("Esa condición o efecto no existe.")
    return raw[lista[idx]["ini"]:lista[idx]["fin"]]


def _ficha_entrada(e: dict, es_efecto: bool, version: int) -> dict:
    """Datos de una condición/efecto para la biblioteca (sin bytes)."""
    return {"es_efecto": es_efecto, "nombre": e["nombre"], "etiqueta": e["etiqueta"], "version": version,
            "ejemplo": [pa["valor"].texto[:120] for pa in e["params"]],
            "params": [{"clave": pa["clave"], "etiqueta": pa["etiqueta"]} for pa in e["params"]],
            "xs": list(e.get("scripts", []))}


def extraer_entradas(raw: bytes) -> List[dict]:
    """Un ejemplar de cada tipo de condición/efecto que usa el escenario (para la biblioteca).

    Con triggers de versión 10 cada ejemplar trae sus bytes ('hex') y se puede insertar en otro
    escenario. Con la versión 9 solo trae nombre, parámetros y código XS: sirve de referencia,
    porque sus bytes no valen para un escenario de versión 10. Se prefiere un ejemplar cuyo bloque
    conserve el nombre del tipo (sin renombrar)."""
    vistos: Dict[Tuple[bool, str], dict] = {}

    def anotar(clave, ficha):
        previo = vistos.get(clave)
        if previo is None or (previo["etiqueta"] != previo["nombre"] and ficha["etiqueta"] == ficha["nombre"]):
            vistos[clave] = ficha

    try:
        est = _estructura_triggers(raw)
    except ErrorTriggers:
        est = None
    if est is not None:
        for t in est["triggers"]:
            for e in t["condiciones"] + t["efectos"]:
                ficha = _ficha_entrada(e, e["es_efecto"], 10)
                ficha["hex"] = raw[e["ini"]:e["fin"]].hex()
                anotar((e["es_efecto"], e["nombre"]), ficha)
        return list(vistos.values())
    r = leer_triggers(raw)
    if r["estado"] != "ok":
        return []
    for t in r["triggers"]:
        for es_efecto, lista in ((False, t["condiciones"]), (True, t["efectos"])):
            for e in lista:
                anotar((es_efecto, e["nombre"]), _ficha_entrada(e, es_efecto, r["version"]))
    return list(vistos.values())


def agregar_entrada(raw: bytes, tid: int, es_efecto: bool, datos: bytes, posicion: Optional[int] = None):
    """Inserta una condición/efecto (bytes tomados de otra) en el trigger 'tid'.
    posicion = índice (None = al final). Devuelve (nuevo_raw, segmentos)."""
    est = _estructura_triggers(raw)
    t = _buscar_trigger(est, tid)
    lista = _lista_entradas(t, es_efecto)
    try:
        _t_entrada(datos, 0, es_efecto, [])
    except ErrorTriggers as exc:
        raise ValueError(f"Los datos del bloque no son válidos ({exc}).")
    if posicion is None or posicion >= len(lista):
        pos = t["ne_pos"] if not es_efecto else t["fin"]
    else:
        pos = lista[max(posicion, 0)]["ini"]
    cont_pos = t["ne_pos"] if es_efecto else t["nc_pos"]
    cont = len(lista) + 1
    nuevo, seg = _splice(raw, [(pos, pos, datos)], [(cont_pos, cont)])
    _verificar_resultado(nuevo, len(est["triggers"]))
    return nuevo, seg


def borrar_entrada(raw: bytes, tid: int, es_efecto: bool, idx: int):
    est = _estructura_triggers(raw)
    t = _buscar_trigger(est, tid)
    lista = _lista_entradas(t, es_efecto)
    if not 0 <= idx < len(lista):
        raise ValueError("Esa condición o efecto no existe.")
    e = lista[idx]
    cont_pos = t["ne_pos"] if es_efecto else t["nc_pos"]
    nuevo, seg = _splice(raw, [(e["ini"], e["fin"], b"")], [(cont_pos, len(lista) - 1)])
    _verificar_resultado(nuevo, len(est["triggers"]))
    return nuevo, seg


def mover_entrada(raw: bytes, tid: int, es_efecto: bool, idx: int, direccion: int):
    """Intercambia la entrada 'idx' con la anterior (direccion=-1) o la siguiente (+1)."""
    est = _estructura_triggers(raw)
    t = _buscar_trigger(est, tid)
    lista = _lista_entradas(t, es_efecto)
    j = idx + direccion
    if not (0 <= idx < len(lista) and 0 <= j < len(lista)) or direccion not in (-1, 1):
        raise ValueError("No se puede mover más en esa dirección.")
    a, b = (lista[min(idx, j)], lista[max(idx, j)])
    ba, bb = raw[a["ini"]:a["fin"]], raw[b["ini"]:b["fin"]]
    movidos = [(a["ini"], a["fin"], a["ini"] + len(bb)), (b["ini"], b["fin"], a["ini"])]
    nuevo, seg = _splice(raw, [(a["ini"], b["fin"], bb + ba)], [], movidos)
    _verificar_resultado(nuevo, len(est["triggers"]))
    return nuevo, seg


def construir_json(raw: bytes, cadenas: List[Cadena], origen: str,
                   nuevos: Optional[Dict[int, str]] = None,
                   todo: bool = False, buscar: str = "") -> dict:
    """Crea el diccionario JSON. 'nuevos' = {offset: texto_editado}."""
    nuevos = nuevos or {}
    filtro = buscar.lower()
    lista = []
    for i, c in enumerate(cadenas):
        if not todo and c.clase != "texto":
            continue
        if filtro and filtro not in c.texto.lower():
            continue
        lista.append({
            "id": i,
            "offset": c.offset,
            "tipo": c.tipo,
            "clase": c.clase,
            "original": c.texto,
            "texto": nuevos.get(c.offset, c.texto),
        })
    return {
        "formato": FORMATO_JSON,
        "archivo_origen": os.path.basename(origen),
        "sha256_datos": sha256(raw),
        "tamano_datos": len(raw),
        "nota": "Edita solo el campo 'texto'. No cambies 'offset', 'tipo' ni 'original'.",
        "total": len(lista),
        "cadenas": lista,
    }


def cambios_desde_json(raw: bytes, datos: dict) -> List[Tuple[Cadena, str]]:
    """Valida el JSON contra el escenario y devuelve [(cadena_original, nuevo_texto)]."""
    if datos.get("formato") != FORMATO_JSON:
        raise ValueError("El JSON no tiene el formato esperado (" + FORMATO_JSON + ").")
    if datos.get("sha256_datos") != sha256(raw):
        print("Aviso: el JSON se exportó de un escenario distinto; se validará cada texto por offset.",
              file=sys.stderr)
    cambios: List[Tuple[Cadena, str]] = []
    for e in datos["cadenas"]:
        nuevo = e["texto"]
        if nuevo == e["original"]:
            continue
        if not isinstance(nuevo, str):
            raise ValueError(f"id {e.get('id')}: 'texto' debe ser una cadena.")
        c = leer_cadena_en(raw, int(e["offset"]), e["tipo"], True)
        if c is None or c.texto != e["original"]:
            raise ValueError(f"id {e.get('id')} (offset {e['offset']}): el texto original no coincide "
                             "con el escenario. ¿Usaste otro archivo?")
        cambios.append((c, nuevo))
    return cambios


def ruta_salida_por_defecto(ruta: str) -> str:
    base, ext = os.path.splitext(ruta)
    return f"{base}_editado{ext}"


def guardar_con_respaldo(ruta: str, raw: bytes) -> Optional[str]:
    """Guarda el escenario; si 'ruta' existe crea un respaldo .bak primero."""
    respaldo = None
    if os.path.exists(ruta):
        respaldo = ruta + ".bak"
        i = 1
        while os.path.exists(respaldo):
            i += 1
            respaldo = f"{ruta}.bak{i}"
        shutil.copy2(ruta, respaldo)
    escribir_escenario(ruta, raw)
    return respaldo


# ---------------------------------------------------------------------------
# Autopruebas
# ---------------------------------------------------------------------------


def autopruebas(ruta: str) -> bool:
    ok = True

    def resultado(nombre: str, cond: bool, detalle: str = "", informativo: bool = False) -> None:
        nonlocal ok
        if not informativo:
            ok = ok and cond
        etiqueta = "OK" if cond else ("INFO" if informativo else "FALLO")
        print(f"[{etiqueta}] {nombre}" + (f" - {detalle}" if detalle else ""))

    with open(ruta, "rb") as f:
        original = f.read()
    raw = leer_escenario(ruta)
    resultado("Descompresión", len(raw) == struct.unpack_from("<I", original, 4)[0], f"{len(raw)} bytes")
    empaq = empaquetar(raw)
    resultado("Recompresión válida", leer_desde_bytes(empaq) == raw)
    resultado("Trailer CRC32 del archivo original es correcto", verificar_trailer(original),
              "la fórmula coincide con el archivo guardado por el juego")
    resultado("Trailer CRC32 del archivo recompuesto es correcto", verificar_trailer(empaq))
    resultado("Recompresión idéntica al archivo original (informativo)", empaq == original,
              "mismos bytes" if empaq == original else "los bytes comprimidos difieren (normal)",
              informativo=True)

    cadenas = buscar_cadenas(raw, incluir_ascii=True)
    textos = [c for c in cadenas if c.clase == "texto"]
    resultado("Cadenas detectadas", len(cadenas) > 0, f"{len(cadenas)} en total, {len(textos)} de texto")

    identico = aplicar_cambios(raw, [(c, c.texto) for c in cadenas]) == raw
    resultado("Re-serializar todas las cadenas reproduce los datos exactos", identico)

    if textos:
        sujeto = textos[len(textos) // 2]
        nuevo = sujeto.texto + " [prueba de longitud mayor]"
        modificado = aplicar_cambios(raw, [(sujeto, nuevo)])
        delta = len(modificado) - len(raw)
        nuevas = buscar_cadenas(modificado, incluir_ascii=True)
        coincide = len(nuevas) == len(cadenas)
        if coincide:
            for a, b in zip(cadenas, nuevas):
                if a.offset == sujeto.offset:
                    coincide &= b.texto == nuevo
                else:
                    coincide &= (a.texto == b.texto and
                                 b.offset == a.offset + (delta if a.offset > sujeto.offset else 0))
        resultado("Edición con cambio de longitud conserva el resto de cadenas", coincide,
                  f"delta = {delta} bytes")
        empaq2 = empaquetar(modificado)
        resultado("Archivo editado se vuelve a leer", leer_desde_bytes(empaq2) == modificado)
        resultado("Trailer CRC32 del archivo editado es correcto", verificar_trailer(empaq2))
        resultado("BG del archivo editado = largo - 7",
                  struct.unpack_from("<I", modificado, 2)[0] == len(modificado) - 7)
        resultado("Sin avisos de bloques no verificados (informativo)", not AVISOS,
                  "; ".join(AVISOS) if AVISOS else "", informativo=True)
    # Slots y activo de los triggers (solo si el escenario tiene triggers versión 10 editables)
    editable, motivo = estructura_editable(raw)
    if editable and _estructura_triggers(raw)["triggers"]:
        try:
            cab = resumen_cabeceras(raw)
            tid = cab[0]["id"]
            r1, _seg, slot = asignar_slot_unico(raw, tid)
            cab1 = {c["id"]: c for c in resumen_cabeceras(r1)}
            resultado("Slot único asignado a un trigger", cab1[tid]["slot"] == slot and slot >= SLOT_MINIMO_DESTINO,
                      f"slot {slot}")
            resultado("Asignar slot no cambia el tamaño", len(r1) == len(raw))
            resultado("El contador de siguiente slot (TR+22) queda por encima del slot asignado",
                      _estructura_triggers(r1)["sig_slot"] == slot + 1, f"TR+22 = {_estructura_triggers(r1)['sig_slot']}")
            r2, _seg = cambiar_campos_trigger(r1, tid, activo=not bool(cab[0]["activo"]))
            resultado("Cambiar «activo» se lee de vuelta", resumen_cabeceras(r2)[0]["activo"] != cab[0]["activo"])
            pos = _estructura_triggers(r1)["triggers"][0]["activo_pos"]
            resultado("Cambiar «activo» solo toca 1 byte de la cabecera",
                      r1[:pos] == r2[:pos] and r1[pos + 1:] == r2[pos + 1:])
            r3, _seg, nid = duplicar_trigger(r2, tid)
            slots = [c["slot"] for c in resumen_cabeceras(r3) if c["slot"] >= 0]
            resultado("Duplicar no repite slots", len(slots) == len(set(slots)), f"{len(slots)} slots con valor")
            resultado("Trailer CRC32 tras cambiar triggers", verificar_trailer(empaquetar(r3)))
        except Exception as exc:  # noqa: BLE001
            resultado("Slots y activo de triggers", False, str(exc))
    else:
        resultado("Slots y activo de triggers (informativo)", False,
                  motivo or "este escenario no tiene triggers versión 10", informativo=True)
    lectura = leer_triggers(raw)
    resultado("Lectura de triggers", lectura["estado"] in ("ok", "ninguno"),
              f"versión {lectura['version']}, {len(lectura['triggers'])} triggers"
              if lectura["estado"] == "ok" else lectura["mensaje"])
    print("\nResultado global:", "TODO OK" if ok else "HAY FALLOS")
    return ok


def leer_desde_bytes(datos: bytes) -> bytes:
    if datos[:4] != FIRMA:
        raise ValueError("Firma incorrecta")
    return zlib.decompress(datos[8:])


# ---------------------------------------------------------------------------
# Línea de comandos
# ---------------------------------------------------------------------------


def cmd_info(args) -> int:
    raw = leer_escenario(args.escenario)
    cad = buscar_cadenas(raw, args.ascii)
    t = sum(1 for c in cad if c.clase == "texto")
    print(f"Archivo           : {args.escenario}")
    print(f"Datos descomprim. : {len(raw)} bytes")
    print(f"SHA-256 (datos)   : {sha256(raw)}")
    print(f"Cadenas detectadas: {len(cad)} ({t} probables textos, {len(cad) - t} técnicas)")
    return 0


def cmd_exportar(args) -> int:
    raw = leer_escenario(args.escenario)
    cad = buscar_cadenas(raw, args.ascii)
    datos = construir_json(raw, cad, args.escenario, todo=args.todo, buscar=args.buscar or "")
    salida = args.salida or os.path.splitext(args.escenario)[0] + "_textos.json"
    with open(salida, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    print(f"{datos['total']} cadenas exportadas a {salida}")
    return 0


def cmd_importar(args) -> int:
    raw = leer_escenario(args.escenario)
    with open(args.json, "r", encoding="utf-8-sig") as f:
        datos = json.load(f)
    cambios = cambios_desde_json(raw, datos)
    if not cambios:
        print("No hay cambios: el JSON es igual al escenario.")
        return 0
    nuevo = aplicar_cambios(raw, cambios)
    destino = args.escenario if args.sobrescribir else (args.salida or ruta_salida_por_defecto(args.escenario))
    respaldo = guardar_con_respaldo(destino, nuevo)
    print(f"{len(cambios)} textos modificados -> {destino}")
    if respaldo:
        print(f"Respaldo del archivo anterior: {respaldo}")
    return 0


def cmd_probar(args) -> int:
    return 0 if autopruebas(args.escenario) else 1


# ---------------------------------------------------------------------------
# Interfaz gráfica (tkinter)
# ---------------------------------------------------------------------------


def lanzar_gui(ruta_inicial: Optional[str] = None) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    class App(tk.Tk):
        def __init__(self) -> None:
            super().__init__()
            self.title("AoE3 Scenario String Editor")
            self.geometry("1100x700")
            self.raw: Optional[bytes] = None
            self.ruta: Optional[str] = None
            self.cadenas: List[Cadena] = []
            self.nuevos: Dict[int, str] = {}      # offset -> texto editado
            self.sel: Optional[int] = None        # índice en self.cadenas

            self.var_filtro = tk.StringVar()
            self.var_tecnicas = tk.BooleanVar(value=False)
            self.var_ascii = tk.BooleanVar(value=False)
            self.var_estado = tk.StringVar(value="Abre un escenario (.age3Yscn).")
            self._crear_widgets()
            self.var_filtro.trace_add("write", lambda *_: self.refrescar())
            self.var_tecnicas.trace_add("write", lambda *_: self.refrescar())
            self.protocol("WM_DELETE_WINDOW", self._cerrar)

        # --- interfaz -----------------------------------------------------
        def _crear_widgets(self) -> None:
            barra = ttk.Frame(self, padding=6)
            barra.pack(fill="x")
            ttk.Button(barra, text="Abrir escenario…", command=self.abrir).pack(side="left")
            ttk.Button(barra, text="Exportar JSON…", command=self.exportar).pack(side="left", padx=4)
            ttk.Button(barra, text="Importar JSON…", command=self.importar).pack(side="left")
            ttk.Button(barra, text="Guardar escenario como…", command=self.guardar).pack(side="left", padx=4)
            ttk.Separator(barra, orient="vertical").pack(side="left", fill="y", padx=8)
            ttk.Label(barra, text="Buscar:").pack(side="left")
            ttk.Entry(barra, textvariable=self.var_filtro, width=28).pack(side="left", padx=4)
            ttk.Checkbutton(barra, text="Mostrar cadenas técnicas", variable=self.var_tecnicas).pack(side="left", padx=6)
            ttk.Checkbutton(barra, text="Incluir 8 bits (experimental)", variable=self.var_ascii,
                            command=self.reescanear).pack(side="left")

            cuerpo = ttk.PanedWindow(self, orient="vertical")
            cuerpo.pack(fill="both", expand=True, padx=6, pady=4)

            marco_lista = ttk.Frame(cuerpo)
            cols = ("n", "offset", "tipo", "estado", "texto")
            self.tabla = ttk.Treeview(marco_lista, columns=cols, show="headings", selectmode="browse")
            for col, ancho, titulo in (("n", 60, "#"), ("offset", 90, "Offset"), ("tipo", 50, "Tipo"),
                                       ("estado", 80, "Estado"), ("texto", 780, "Texto")):
                self.tabla.heading(col, text=titulo)
                self.tabla.column(col, width=ancho, anchor="w", stretch=(col == "texto"))
            sb = ttk.Scrollbar(marco_lista, orient="vertical", command=self.tabla.yview)
            self.tabla.configure(yscrollcommand=sb.set)
            self.tabla.pack(side="left", fill="both", expand=True)
            sb.pack(side="right", fill="y")
            self.tabla.bind("<<TreeviewSelect>>", self.al_seleccionar)
            cuerpo.add(marco_lista, weight=3)

            marco_edit = ttk.LabelFrame(cuerpo, text="Texto seleccionado", padding=6)
            self.caja = tk.Text(marco_edit, height=8, wrap="word", undo=True)
            self.caja.pack(fill="both", expand=True)
            botones = ttk.Frame(marco_edit)
            botones.pack(fill="x", pady=(6, 0))
            ttk.Button(botones, text="Aplicar cambio", command=self.aplicar).pack(side="left")
            ttk.Button(botones, text="Restaurar original", command=self.restaurar).pack(side="left", padx=4)
            cuerpo.add(marco_edit, weight=1)

            ttk.Label(self, textvariable=self.var_estado, anchor="w", relief="sunken").pack(fill="x", side="bottom")

        # --- datos --------------------------------------------------------
        def _hay_escenario(self) -> bool:
            if self.raw is None:
                messagebox.showinfo("Sin escenario", "Primero abre un escenario.")
                return False
            return True

        def abrir(self, ruta: Optional[str] = None) -> None:
            ruta = ruta or filedialog.askopenfilename(
                title="Abrir escenario",
                filetypes=[("Escenarios AoE3", "*.age3Yscn *.age3scn *.age3xscn"), ("Todos", "*.*")])
            if not ruta:
                return
            try:
                self.raw = leer_escenario(ruta)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror("Error al abrir", str(e))
                return
            self.ruta = ruta
            self.nuevos.clear()
            self.reescanear()

        def reescanear(self) -> None:
            if self.raw is None:
                return
            self.config(cursor="watch")
            self.update_idletasks()
            self.cadenas = buscar_cadenas(self.raw, self.var_ascii.get())
            self.config(cursor="")
            self.refrescar()

        def refrescar(self) -> None:
            self.tabla.delete(*self.tabla.get_children())
            filtro = self.var_filtro.get().lower()
            mostradas = 0
            for i, c in enumerate(self.cadenas):
                if c.clase != "texto" and not self.var_tecnicas.get():
                    continue
                actual = self.nuevos.get(c.offset, c.texto)
                if filtro and filtro not in actual.lower() and filtro not in c.texto.lower():
                    continue
                estado = "editado" if c.offset in self.nuevos else ""
                self.tabla.insert("", "end", iid=str(i),
                                  values=(i, c.offset, c.tipo, estado, actual.replace("\n", " ⏎ ")))
                mostradas += 1
            self._estado(f"{os.path.basename(self.ruta or '')}: {len(self.cadenas)} cadenas, "
                         f"{mostradas} mostradas, {len(self.nuevos)} editadas.")

        def _estado(self, txt: str) -> None:
            self.var_estado.set(txt)

        def al_seleccionar(self, _evt=None) -> None:
            sel = self.tabla.selection()
            if not sel:
                return
            self.sel = int(sel[0])
            c = self.cadenas[self.sel]
            self.caja.delete("1.0", "end")
            self.caja.insert("1.0", self.nuevos.get(c.offset, c.texto))

        def aplicar(self) -> None:
            if self.sel is None:
                return
            c = self.cadenas[self.sel]
            nuevo = self.caja.get("1.0", "end-1c")
            if nuevo == c.texto:
                self.nuevos.pop(c.offset, None)
            else:
                self.nuevos[c.offset] = nuevo
            self._refrescar_fila(self.sel)

        def restaurar(self) -> None:
            if self.sel is None:
                return
            c = self.cadenas[self.sel]
            self.nuevos.pop(c.offset, None)
            self.caja.delete("1.0", "end")
            self.caja.insert("1.0", c.texto)
            self._refrescar_fila(self.sel)

        def _refrescar_fila(self, i: int) -> None:
            c = self.cadenas[i]
            if self.tabla.exists(str(i)):
                actual = self.nuevos.get(c.offset, c.texto)
                self.tabla.item(str(i), values=(i, c.offset, c.tipo,
                                                "editado" if c.offset in self.nuevos else "",
                                                actual.replace("\n", " ⏎ ")))
            self._estado(f"{len(self.nuevos)} textos editados sin guardar.")

        # --- JSON y guardado ------------------------------------------------
        def exportar(self) -> None:
            if not self._hay_escenario():
                return
            ruta = filedialog.asksaveasfilename(
                title="Exportar textos a JSON", defaultextension=".json",
                initialfile=os.path.splitext(os.path.basename(self.ruta or "escenario"))[0] + "_textos.json",
                filetypes=[("JSON", "*.json")])
            if not ruta:
                return
            datos = construir_json(self.raw, self.cadenas, self.ruta or "", self.nuevos,
                                   todo=self.var_tecnicas.get(), buscar=self.var_filtro.get())
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=1)
            self._estado(f"{datos['total']} cadenas exportadas a {ruta}")

        def importar(self) -> None:
            if not self._hay_escenario():
                return
            ruta = filedialog.askopenfilename(title="Importar JSON", filetypes=[("JSON", "*.json")])
            if not ruta:
                return
            try:
                with open(ruta, "r", encoding="utf-8-sig") as f:
                    datos = json.load(f)
                cambios = cambios_desde_json(self.raw, datos)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror("Error al importar", str(e))
                return
            for c, nuevo in cambios:
                self.nuevos[c.offset] = nuevo
            self.refrescar()
            self._estado(f"{len(cambios)} cambios importados desde {os.path.basename(ruta)} (sin guardar).")

        def guardar(self) -> None:
            if not self._hay_escenario():
                return
            if not self.nuevos:
                messagebox.showinfo("Sin cambios", "No hay textos editados.")
                return
            ruta = filedialog.asksaveasfilename(
                title="Guardar escenario editado", defaultextension=".age3Yscn",
                initialfile=os.path.basename(ruta_salida_por_defecto(self.ruta or "escenario.age3Yscn")),
                filetypes=[("Escenario AoE3 DE", "*.age3Yscn"), ("Todos", "*.*")])
            if not ruta:
                return
            try:
                por_offset = {c.offset: c for c in self.cadenas}
                cambios = [(por_offset[o], t) for o, t in self.nuevos.items() if o in por_offset]
                nuevo = aplicar_cambios(self.raw, cambios)
                respaldo = guardar_con_respaldo(ruta, nuevo)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror("Error al guardar", str(e))
                return
            extra = f"\nRespaldo del archivo anterior: {respaldo}" if respaldo else ""
            messagebox.showinfo("Guardado", f"{len(cambios)} textos modificados.\n{ruta}{extra}")
            self._estado(f"Guardado en {ruta}")

        def _cerrar(self) -> None:
            if self.nuevos and not messagebox.askyesno("Salir", "Hay cambios sin guardar. ¿Salir de todos modos?"):
                return
            self.destroy()

    app = App()
    if ruta_inicial:
        app.after(100, lambda: app.abrir(ruta_inicial))
    app.mainloop()
    return 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Editor de textos de escenarios AoE3 DE (.age3Yscn) vía JSON")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("gui", help="abre la interfaz gráfica")
    p.add_argument("escenario", nargs="?")

    p = sub.add_parser("info", help="resumen del escenario")
    p.add_argument("escenario")
    p.add_argument("--ascii", action="store_true", help="incluir cadenas de 8 bits (experimental)")

    p = sub.add_parser("exportar", help="escenario -> JSON")
    p.add_argument("escenario")
    p.add_argument("-o", "--salida")
    p.add_argument("--todo", action="store_true", help="incluir también cadenas técnicas")
    p.add_argument("--ascii", action="store_true", help="incluir cadenas de 8 bits (experimental)")
    p.add_argument("--buscar", help="exportar solo textos que contengan esta palabra")

    p = sub.add_parser("importar", help="JSON -> escenario editado")
    p.add_argument("escenario", help="escenario original")
    p.add_argument("json")
    p.add_argument("-o", "--salida", help="archivo de salida (por defecto <nombre>_editado.age3Yscn)")
    p.add_argument("--sobrescribir", action="store_true", help="sobrescribir el original (crea .bak)")

    p = sub.add_parser("probar", help="autopruebas de ida y vuelta")
    p.add_argument("escenario")

    args = ap.parse_args(argv)
    if args.cmd is None:
        return lanzar_gui()
    if args.cmd == "gui":
        return lanzar_gui(args.escenario)
    return {"info": cmd_info, "exportar": cmd_exportar,
            "importar": cmd_importar, "probar": cmd_probar}[args.cmd](args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, zlib.error, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
