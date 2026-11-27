#!/usr/bin/env python3
"""Atlas : l'Europe actuelle en 1 000 territoires de superficie voisine.

Les côtes viennent de Natural Earth. Le tracé intérieur est une maille
hexagonale égale. Le nom de chaque territoire vient d'une entité historique
Wikidata dont le siège est sur place, sinon d'une province ou d'une ville,
marquée comme telle.
"""

from __future__ import annotations

import argparse
import json
import math
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

import shapefile
from pyproj import Transformer
from shapely.geometry import Point, Polygon, box, mapping, shape
from shapely.ops import transform as shp_transform
from shapely.ops import unary_union
from shapely.prepared import prep
from shapely.strtree import STRtree
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
CACHE = ROOT / "data" / "cache"
WEB = ROOT / "web"

LAEA = "+proj=laea +lat_0=52 +lon_0=18 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
TO_M = Transformer.from_crs("EPSG:4326", LAEA, always_xy=True)
TO_LL = Transformer.from_crs(LAEA, "EPSG:4326", always_xy=True)

LIECHTENSTEIN_KM2 = 160.0
TARGET_N = 1000
UA = "MilleLiechtenstein/0.1 (personal historical atlas; local use)"

# famille, libellé, palier (1 = plus local)
TYPES = {
    "Q57318": ("cite", "ville libre d'Empire", 1),
    "Q463742": ("eveche", "principauté épiscopale", 1),
    "Q133442": ("cite", "cité-État", 1),
    "Q148837": ("cite", "polis", 1),
    "Q217177": ("cite", "taïfa", 1),
    "Q28575": ("comte", "comté", 1),
    "Q20856058": ("comte", "landgraviat", 1),
    "Q27492289": ("comte", "marquisat", 1),
    "Q208500": ("duche", "principauté", 2),
    "Q154547": ("duche", "duché", 2),
    "Q165116": ("duche", "grand-duché", 2),
    "Q1798550": ("royaume", "petit royaume", 2),
    "Q23058": ("duche", "canton", 2),
    "Q180673": ("comte", "comté", 2),
    "Q2250551": ("province", "généralité", 3),
    "Q1620908": ("province", "région historique", 3),
    "Q3024240": ("royaume", "pays historique", 3),
    "Q417175": ("royaume", "royaume", 4),
    "Q19832712": ("province", "division historique", 4),
    "Q19953632": ("province", "ancienne circonscription", 4),
}

MIN_LINKS = {
    "Q28575": 2,
    "Q1620908": 2,
    "Q3024240": 1,
    "Q417175": 2,
    "Q19832712": 5,
    "Q19953632": 8,
}

# Micro-États actuels : le siège gagne le territoire qui le contient.
MICRO = {
    "Q347": "Liechtenstein",
    "Q235": "Monaco",
    "Q228": "Andorre",
    "Q238": "Saint-Marin",
    "Q237": "Vatican",
    "Q233": "Malte",
    "Q32": "Luxembourg",
}

FAMILLE_LABEL = {
    "comte": "Comté, marche, seigneurie",
    "duche": "Duché, principauté, canton",
    "cite": "Cité, république, taïfa",
    "eveche": "Principauté épiscopale",
    "royaume": "Royaume, pays historique",
    "province": "Province ou circonscription",
    "lieu": "Ville ou province actuelle",
    "micro": "Micro-État actuel",
}

BAN_NAME = (
    "régime de vichy",
    "france de vichy",
    "royaume de france",
    "premier empire",
    "second empire",
    "troisième république",
    "première république",
    "deuxième république",
    "quatrième république",
    "cinquième république",
    "empire français",
    "république française",
    "saint-empire",
    "empire romain",
    "empire byzantin",
    "empire ottoman",
    "empire russe",
    "union soviétique",
    "allemagne nazie",
    "troisième reich",
    "union européenne",
    "yougoslav",
)

BAD_DESC = (
    "census",
    "electoral",
    "électoral",
    "fictional",
    "fictif",
    "fictive",
    "personnage",
    "roman de",
    "film",
    "album",
    "chanson",
    "video game",
    "jeu vidéo",
    "club de",
    "football",
    "station de radio",
)


def log(msg: str) -> None:
    print(msg, flush=True)


def project(geom, transformer):
    return shp_transform(transformer.transform, geom)


def clean(geom):
    if geom is None or geom.is_empty:
        return None
    geom = make_valid(geom)
    if geom.is_empty:
        return None
    return geom


def explode(geom):
    geom = clean(geom)
    if geom is None:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type == "MultiPolygon":
        return [g for g in geom.geoms if not g.is_empty]
    if geom.geom_type == "GeometryCollection":
        out = []
        for g in geom.geoms:
            out.extend(explode(g))
        return out
    return []


def europe_clip():
    """Masque de travail, pas une frontière juridique.

    Islande–Oural, Svalbard, Méditerranée européenne, Chypre.
    Hors Anatolie, Caucase du Sud, Groenland, Açores, Madère, Canaries,
    Ceuta et Melilla.
    """
    ring = [
        (-10.6, 36.05),
        (-10.6, 51.6),
        (-11.1, 55.4),
        (-14.5, 58.5),
        (-25.8, 63.2),
        (-25.8, 66.6),
        (-18.0, 71.5),
        (-5.0, 76.5),
        (8.0, 81.2),
        (25.0, 82.2),
        (48.0, 82.0),
        (60.8, 81.2),
        (60.8, 54.8),
        (59.2, 54.55),
        (55.1, 51.77),
        (51.37, 51.23),
        (51.88, 47.12),
        (49.2, 46.2),
        (47.7, 44.2),
        (47.5, 42.55),
        (44.8, 43.25),
        (42.0, 43.42),
        (40.0, 43.48),
        (39.35, 43.30),
        (36.7, 44.35),
        (32.35, 44.25),
        (32.35, 46.4),
        (29.00, 45.5),
        (29.00, 40.97),
        (29.00, 34.55),
        (10.0, 34.55),
        (-4.8, 35.98),
        (-10.6, 36.05),
    ]
    clip = Polygon(ring).union(box(32.05, 34.48, 34.92, 35.78))
    return clean(clip)


def read_shp(path: Path):
    reader = shapefile.Reader(str(path), encoding="utf-8")
    fields = [f[0] for f in reader.fields[1:]]
    for sr in reader.iterShapeRecords():
        if sr.shape.shapeType in (0, None):
            continue
        try:
            geom = shape(sr.shape.__geo_interface__)
        except Exception:
            continue
        rec = dict(zip(fields, sr.record))
        yield rec, geom


def load_land():
    clip_ll = europe_clip()
    assert clip_ll.is_valid
    parts = []
    countries = []
    log("lecture des pays…")
    for rec, geom in read_shp(RAW / "ne_10m_admin_0_countries.shp"):
        geom = clean(geom)
        if geom is None:
            continue
        if not geom.intersects(clip_ll):
            continue
        geom = clean(geom.intersection(clip_ll))
        if geom is None:
            continue
        bits = [g for g in explode(geom) if g.area > 1e-6]
        # seuil en degrés² : ~0.15 km² est inutile ici ; on garde > ~0.3 km²
        bits = [g for g in bits if g.area > 4e-5 or g.area > 0]
        # 4e-5 deg² ~ 300 km² à l'équateur, trop gros. On filtre après projection.
        if not bits:
            continue
        merged = clean(unary_union(bits))
        if merged is None:
            continue
        code = (rec.get("ADM0_A3") or "").strip()
        # Le masque rectangulaire mord sur le Maghreb et le Caucase du Sud.
        if code in {"DZA", "TUN", "MAR", "LBY", "EGY", "GEO", "ARM", "AZE", "SYR", "LBN", "ISR", "PSE"}:
            continue
        nom = (rec.get("NAME_FR") or rec.get("NAME_LONG") or rec.get("NAME") or "").strip()
        countries.append({"nom": nom, "code": code, "geom_ll": merged})

    log(f"projection de {len(countries)} pays touchant le masque…")
    land_bits = []
    countries_m = []
    for c in countries:
        gm = clean(project(c["geom_ll"], TO_M))
        if gm is None:
            continue
        kept = []
        for g in explode(gm):
            if g.area >= 0.2 * 1e6:  # 0,2 km² : Monaco, Vatican
                kept.append(g)
        if not kept:
            continue
        gm = clean(unary_union(kept).simplify(1600, preserve_topology=True))
        gm = clean(gm)
        if gm is None or gm.area < 0.2 * 1e6:
            continue
        countries_m.append({"nom": c["nom"], "code": c["code"], "geom": gm, "km2": gm.area / 1e6})
        land_bits.append(gm)

    log("union des terres…")
    land = clean(unary_union(land_bits))
    land = clean(land.buffer(0))
    return land, countries_m


def probe_points():
    return {
        "Reykjavik": (-21.94, 64.15, True),
        "Dublin": (-6.26, 53.35, True),
        "Lisbonne": (-9.14, 38.72, True),
        "Madrid": (-3.70, 40.42, True),
        "Paris": (2.35, 48.86, True),
        "Rome": (12.50, 41.90, True),
        "Athènes": (23.73, 37.98, True),
        "La Valette": (14.51, 35.90, True),
        "Nicosie": (33.36, 35.17, True),
        "Ankara": (32.85, 39.92, False),
        "Istanbul européen": (28.96, 41.03, True),
        "Istanbul asiatique": (29.08, 41.02, False),
        "Tbilissi": (44.79, 41.69, False),
        "Sotchi": (39.73, 43.60, True),
        "Moscou": (37.62, 55.75, True),
        "Iekaterinbourg": (60.60, 56.84, True),
        "Novossibirsk": (82.92, 55.03, False),
        "Longyearbyen": (15.65, 78.22, True),
        "Nuuk": (-51.72, 64.18, False),
        "Ponta Delgada": (-25.67, 37.74, False),
        "Las Palmas": (-15.42, 28.12, False),
        "Ceuta": (-5.32, 35.89, False),
        "Chisinau": (28.86, 47.01, True),
        "Kyiv": (30.52, 50.45, True),
        "Simferopol": (34.10, 44.95, True),
        "Tromsø": (18.96, 69.65, True),
        "Vaduz": (9.52, 47.14, True),
        "Monaco": (7.42, 43.73, True),
        "Gibraltar": (-5.35, 36.14, True),
        "La Canée": (24.02, 35.51, True),
        "Erevan": (44.51, 40.18, False),
    }


def hexagon(cx, cy, radius):
    pts = [
        (cx + radius * math.cos(math.radians(60 * i)), cy + radius * math.sin(math.radians(60 * i)))
        for i in range(6)
    ]
    return Polygon(pts)


def hex_area(radius):
    return 3 * math.sqrt(3) / 2 * radius * radius


def iter_hexes(bounds, radius):
    minx, miny, maxx, maxy = bounds
    x_spacing = 1.5 * radius
    y_spacing = math.sqrt(3) * radius
    x = minx - radius
    col = 0
    while x <= maxx + radius:
        y_off = 0 if col % 2 == 0 else y_spacing / 2
        y = miny - radius + y_off
        while y <= maxy + radius:
            yield x, y
            y += y_spacing
        x += x_spacing
        col += 1


class Parcel:
    def __init__(self, geom):
        self.geom = geom
        self.area = geom.area


def _neighbor(small, cells):
    sx, sy = small.geom.centroid.x, small.geom.centroid.y
    best = None
    for other in cells:
        if other is small:
            continue
        ox, oy = other.geom.centroid.x, other.geom.centroid.y
        if abs(ox - sx) > 220_000 or abs(oy - sy) > 220_000:
            continue
        if other.geom.distance(small.geom) > 1500:
            continue
        if best is None or other.area < best.area:
            best = other
    return best


def merge_until(cells, target_n, target_area):
    locked_ids = set()
    guard = 0
    while len(cells) > target_n and guard < 5000:
        guard += 1
        order = sorted(cells, key=lambda c: c.area)
        merged = False
        for small in order:
            if id(small) in locked_ids:
                continue
            # D'abord les côtes incomplètes, ensuite les plus petites s'il faut encore réduire.
            if len(cells) <= target_n + 30 and small.area >= target_area * 0.85:
                continue
            other = _neighbor(small, cells)
            if other is None:
                locked_ids.add(id(small))
                continue
            grown = other.area + small.area
            if small.area >= target_area * 0.45 and grown > target_area * 1.65 and len(cells) < target_n + 80:
                locked_ids.add(id(small))
                continue
            other.geom = clean(unary_union([other.geom, small.geom]))
            other.area = other.geom.area
            cells.remove(small)
            merged = True
            break
        if not merged:
            break
    return cells


def split_half(geom):
    geom = clean(geom)
    if geom is None:
        return None
    if geom.geom_type == "MultiPolygon":
        parts = sorted(explode(geom), key=lambda g: g.area, reverse=True)
        if len(parts) >= 2 and 0.25 <= parts[0].area / geom.area <= 0.75:
            return clean(parts[0]), clean(unary_union(parts[1:]))
        geom = parts[0]
    rect = geom.minimum_rotated_rectangle
    coords = list(rect.exterior.coords)[:-1]
    edges = []
    for i in range(4):
        x1, y1 = coords[i]
        x2, y2 = coords[(i + 1) % 4]
        edges.append((math.hypot(x2 - x1, y2 - y1), x2 - x1, y2 - y1))
    edges.sort(reverse=True)
    length, dx, dy = edges[0]
    if length == 0:
        return None
    ux, uy = dx / length, dy / length
    pts = []
    for g in explode(geom):
        pts.extend(list(g.exterior.coords))
    c = geom.centroid
    proj = [(x - c.x) * ux + (y - c.y) * uy for x, y in pts]
    lo, hi = min(proj), max(proj)
    if hi - lo < 1000:
        return None

    def cut(t):
        qx, qy = c.x + ux * t, c.y + uy * t
        vx, vy = -uy, ux
        big = 5e6
        half = Polygon(
            [
                (qx + vx * big, qy + vy * big),
                (qx - vx * big, qy - vy * big),
                (qx - vx * big - ux * big, qy - vy * big - uy * big),
                (qx + vx * big - ux * big, qy + vy * big - uy * big),
            ]
        )
        return clean(geom.intersection(half))

    target = geom.area / 2
    for _ in range(24):
        mid = (lo + hi) / 2
        part = cut(mid)
        area = 0 if part is None else part.area
        if area < target:
            lo = mid
        else:
            hi = mid
    left = cut((lo + hi) / 2)
    if left is None:
        return None
    right = clean(geom.difference(left))
    if right is None or left.area < geom.area * 0.2 or right.area < geom.area * 0.2:
        return None
    return left, right


def split_until(cells, target_n):
    guard = 0
    while len(cells) < target_n and guard < 200:
        guard += 1
        cells.sort(key=lambda c: c.area, reverse=True)
        done = False
        for cell in cells:
            parts = split_half(cell.geom)
            if not parts:
                continue
            a, b = parts
            if a is None or b is None:
                continue
            cell.geom, cell.area = a, a.area
            cells.append(Parcel(b))
            done = True
            break
        if not done:
            break
    return cells


def tile_land(land, size=280_000):
    minx, miny, maxx, maxy = land.bounds
    tiles = []
    x = minx
    while x < maxx:
        y = miny
        while y < maxy:
            cell = box(x, y, x + size, y + size)
            if land.intersects(cell):
                geom = clean(land.intersection(cell))
                if geom is not None and geom.area > 1e6:
                    tiles.append(geom)
            y += size
        x += size
    return tiles


def agglomerate(atoms, target_n, touch_m=4_000):
    """Regroupe les atomes voisins en territoires de superficie proche.

    Le contact va jusqu'à 4 km : Messine, le Bosphore, les îlots collés.
    Pas la Manche, pas une chaîne d'îles égéennes jusqu'à Athènes.
    """

    class Region:
        __slots__ = ("ids", "area", "nbrs", "alive", "cx", "cy")

        def __init__(self, i, area, cx, cy):
            self.ids = [i]
            self.area = area
            self.nbrs = set()
            self.alive = True
            self.cx = cx
            self.cy = cy

    for atom in atoms:
        c = atom.geom.centroid
        atom.cx = c.x
        atom.cy = c.y
    regions = [Region(i, a.area, a.cx, a.cy) for i, a in enumerate(atoms)]
    cell = 30_000
    buckets = defaultdict(list)
    for i, atom in enumerate(atoms):
        buckets[(int(atom.cx // cell), int(atom.cy // cell))].append(i)
    log(f"voisinage de {len(atoms)} atomes…")
    t0 = time.time()
    links = 0
    span = int(touch_m / cell) + 3
    for i, atom in enumerate(atoms):
        ix, iy = int(atom.cx // cell), int(atom.cy // cell)
        for dx in range(-span, span + 1):
            for dy in range(-span, span + 1):
                for j in buckets.get((ix + dx, iy + dy), ()):
                    if j <= i:
                        continue
                    other = atoms[j]
                    if abs(atom.cx - other.cx) > 70_000 or abs(atom.cy - other.cy) > 70_000:
                        continue
                    if atom.geom.distance(other.geom) <= touch_m:
                        regions[i].nbrs.add(regions[j])
                        regions[j].nbrs.add(regions[i])
                        links += 1
    log(f"  {links} contacts en {time.time()-t0:.0f}s")

    alive_n = len(regions)
    target = sum(a.area for a in atoms) / target_n

    def gap_between(small, other, limit_m):
        best = limit_m + 1
        for i in small.ids:
            a = atoms[i]
            for j in other.ids:
                b = atoms[j]
                if abs(a.cx - b.cx) > limit_m + 50_000 or abs(a.cy - b.cy) > limit_m + 50_000:
                    continue
                d = a.geom.distance(b.geom)
                if d < best:
                    best = d
                    if best <= limit_m:
                        return best
        return best

    def nearest_small(limit_m, max_area):
        """Plus petite région isolée rattachable à moins de limit_m."""
        isolated = [
            r for r in regions
            if r.alive and r.area < max_area and not any(n.alive for n in r.nbrs)
        ]
        isolated.sort(key=lambda r: r.area)
        for small in isolated:
            best, best_d = None, limit_m
            for other in regions:
                if not other.alive or other is small:
                    continue
                if math.hypot(other.cx - small.cx, other.cy - small.cy) > limit_m + 80_000:
                    continue
                d = gap_between(small, other, best_d)
                if d <= best_d:
                    best, best_d = other, d
            if best is not None:
                return small, best
        return None, None

    def merge(small, other):
        nonlocal alive_n
        new_area = other.area + small.area
        other.cx = (other.cx * other.area + small.cx * small.area) / new_area
        other.cy = (other.cy * other.area + small.cy * small.area) / new_area
        other.ids.extend(small.ids)
        other.area = new_area
        small.alive = False
        other.nbrs.discard(small)
        for n in small.nbrs:
            n.nbrs.discard(small)
            if n is not other and n.alive:
                n.nbrs.add(other)
                other.nbrs.add(n)
        small.nbrs.clear()
        alive_n -= 1

    def absorb(max_area, limit_m, label):
        guard = 0
        done = 0
        while guard < 600:
            guard += 1
            small, other = nearest_small(limit_m, max_area)
            if small is None or other is None:
                break
            small.nbrs.add(other)
            other.nbrs.add(small)
            merge(small, other)
            done += 1
        log(f"  {label} : {done} rattachements, {alive_n} régions")

    # Rochers collés au rivage. Une île à 100 km reste une île.
    absorb(80 * 1e6, 25_000, "rochers < 80 km²")
    absorb(800 * 1e6, 8_000, "îles < 800 km² à 8 km")

    t0 = time.time()
    steps = 0
    while alive_n > target_n:
        small = None
        for r in regions:
            if not r.alive:
                continue
            if any(not n.alive for n in r.nbrs):
                r.nbrs = {n for n in r.nbrs if n.alive}
            if not r.nbrs:
                continue
            if small is None or r.area < small.area:
                small = r
        if small is None:
            break
        below = [n for n in small.nbrs if n.area < target * 1.15]
        pool = below or list(small.nbrs)
        other = min(pool, key=lambda n: math.hypot(n.cx - small.cx, n.cy - small.cy))
        merge(small, other)
        steps += 1
        if steps % 2000 == 0:
            log(f"  {alive_n} régions…")
    log(f"agrégation : {alive_n} régions en {time.time()-t0:.0f}s")

    cells = []
    log("assemblage des polygones…")
    t0 = time.time()
    for r in regions:
        if not r.alive:
            continue
        if len(r.ids) == 1:
            geom = atoms[r.ids[0]].geom
        else:
            geom = clean(unary_union([atoms[i].geom for i in r.ids]))
        if geom is None or geom.area < 0.5e6:
            continue
        cells.append(Parcel(geom))
    log(f"  {len(cells)} polygones en {time.time()-t0:.0f}s")
    return cells


def build_cells(land):
    total = land.area
    log("découpe du masque en tuiles…")
    t0 = time.time()
    tiles = tile_land(land)
    tree = STRtree(tiles)
    log(f"  {len(tiles)} tuiles en {time.time()-t0:.0f}s")
    bounds = land.bounds

    def generate(radius):
        raw = []
        for x, y in iter_hexes(bounds, radius):
            poly = hexagon(x, y, radius)
            idxs = tree.query(poly)
            if len(idxs) == 0:
                continue
            parts = []
            for k in idxs:
                piece = tiles[int(k)]
                if not poly.intersects(piece):
                    continue
                part = clean(poly.intersection(piece))
                if part is not None and part.area > 0:
                    parts.append(part)
            if not parts:
                continue
            geom = parts[0] if len(parts) == 1 else clean(unary_union(parts))
            if geom is None or geom.area < 1e6:
                continue
            raw.append(Parcel(geom))
        return raw

    # Atomes petits, puis agrégation jusqu'à la même superficie.
    # Un atome trop gros ne pourrait plus être rééquilibré.
    atom_area = (total / TARGET_N) / 7
    radius = math.sqrt(atom_area * 2 / (3 * math.sqrt(3)))
    log(f"atomes R={radius/1000:.1f} km, aire {hex_area(radius)/1e6:.0f} km²")
    t0 = time.time()
    atoms = generate(radius)
    log(f"  {len(atoms)} atomes en {time.time()-t0:.0f}s")
    cells = agglomerate(atoms, TARGET_N)
    if len(cells) < TARGET_N:
        log("découpe des plus grands…")
        cells = split_until(cells, TARGET_N)
    log(f"territoires : {len(cells)}")
    return cells, radius


def dump_geom(cells, countries):
    tree = STRtree([c["geom"] for c in countries])
    features = []
    # Nord-ouest d'abord, identifiants stables.
    ranked = sorted(cells, key=lambda c: (-c.geom.centroid.y, c.geom.centroid.x))
    for i, cell in enumerate(ranked, start=1):
        geom = clean(cell.geom.simplify(900, preserve_topology=True))
        if geom is None:
            geom = cell.geom
        idxs = tree.query(geom)
        shares = []
        for idx in idxs:
            country = countries[int(idx)]
            if not geom.intersects(country["geom"]):
                continue
            part = clean(geom.intersection(country["geom"]))
            if part is None:
                continue
            shares.append((part.area, country["nom"], country["code"]))
        shares.sort(reverse=True)
        total = sum(a for a, _, _ in shares) or 1
        pays = []
        for area, nom, code in shares:
            part = area / total
            if part < 0.08 and len(pays) >= 1:
                continue
            pays.append({"nom": nom, "code": code, "part": round(part, 3)})
            if len(pays) == 4:
                break
        ll = project(geom, TO_LL)
        centre = project(Point(cell.geom.representative_point()), TO_LL)
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "id": i,
                    "km2": round(cell.area / 1e6, 1),
                    "pays": pays,
                    "lat": round(centre.y, 4),
                    "lon": round(centre.x, 4),
                },
                "geometry": mapping(ll),
            }
        )
    out = {"type": "FeatureCollection", "features": features}
    path = CACHE / "cells.geojson"
    path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    areas = sorted(f["properties"]["km2"] for f in features)
    log(
        f"{len(features)} territoires, "
        f"min {areas[0]:.0f}, médiane {areas[len(areas)//2]:.0f}, "
        f"max {areas[-1]:.0f} km²"
    )
    return path


def sparql(query):
    url = "https://query.wikidata.org/sparql"
    data = urllib.parse.urlencode({"query": query}).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={"User-Agent": UA, "Accept": "application/sparql-results+json"},
    )
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                return json.load(resp)
        except Exception as exc:
            wait = 8 * (attempt + 1)
            log(f"  SPARQL échec ({exc}), nouvel essai dans {wait}s")
            time.sleep(wait)
    raise RuntimeError("Wikidata ne répond pas")


def _year(value):
    if not value:
        return None
    text = str(value)
    try:
        if text.startswith("-"):
            return -int(text[1:5])
        return int(text.lstrip("+")[:4])
    except ValueError:
        return None


def fetch_type(qid):
    cache = CACHE / f"wd_{qid}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    min_links = MIN_LINKS.get(qid, 0)
    link_clause = ""
    if min_links:
        link_clause = f"?item wikibase:sitelinks ?links . FILTER(?links >= {min_links})"
    else:
        link_clause = "OPTIONAL { ?item wikibase:sitelinks ?links }"
    query = f"""
SELECT ?item ?itemLabel ?descFr ?descEn ?coord ?start ?end ?area ?links ?frwiki WHERE {{
  ?item wdt:P31 wd:{qid} .
  ?item wdt:P625 ?coord .
  FILTER(geof:longitude(?coord) > -26 && geof:longitude(?coord) < 62
      && geof:latitude(?coord) > 34 && geof:latitude(?coord) < 83)
  {link_clause}
  FILTER NOT EXISTS {{ ?item wdt:P31 wd:Q1145276 }}
  OPTIONAL {{ ?item wdt:P571 ?start }}
  OPTIONAL {{ ?item wdt:P576 ?end }}
  OPTIONAL {{ ?item wdt:P2046 ?area }}
  OPTIONAL {{ ?item schema:description ?descFr . FILTER(LANG(?descFr) = "fr") }}
  OPTIONAL {{ ?item schema:description ?descEn . FILTER(LANG(?descEn) = "en") }}
  OPTIONAL {{
    ?art schema:about ?item ;
         schema:isPartOf <https://fr.wikipedia.org/> ;
         schema:name ?frwiki .
  }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "fr,en". }}
}}
"""
    log(f"Wikidata {qid} ({TYPES[qid][1]})…")
    data = sparql(query)
    rows = []
    for b in data["results"]["bindings"]:
        def val(key):
            return b[key]["value"] if key in b else None

        coord = val("coord") or ""
        # Point(lon lat)
        inside = coord.replace("Point(", "").replace(")", "")
        try:
            lon_s, lat_s = inside.split()
            lon, lat = float(lon_s), float(lat_s)
        except ValueError:
            continue
        area = val("area")
        try:
            area_f = float(area) if area else None
        except ValueError:
            area_f = None
        # Certaines aires sont en m².
        if area_f and area_f > 2_000_000:
            area_f = area_f / 1e6
        links = val("links")
        rows.append(
            {
                "qid": val("item").rsplit("/", 1)[-1],
                "nom": val("itemLabel"),
                "desc": val("descFr") or val("descEn") or "",
                "lon": lon,
                "lat": lat,
                "debut": _year(val("start")),
                "fin": _year(val("end")),
                "km2": area_f,
                "liens": int(float(links)) if links else 0,
                "wiki": val("frwiki"),
            }
        )
    cache.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    log(f"  {len(rows)} lignes")
    time.sleep(2)
    return rows


def load_entities():
    by_qid = {}
    for qid, (famille, type_fr, tier) in TYPES.items():
        for row in fetch_type(qid):
            row = dict(row)
            row["famille"] = famille
            row["type"] = type_fr
            row["tier"] = tier
            prev = by_qid.get(row["qid"])
            if prev is None or tier < prev["tier"] or (tier == prev["tier"] and row["liens"] > prev["liens"]):
                # garder les dates et l'aire déjà vues si la nouvelle ligne est vide
                if prev:
                    for key in ("desc", "debut", "fin", "km2", "wiki", "liens"):
                        if not row.get(key) and prev.get(key):
                            row[key] = prev[key]
                    row["liens"] = max(row.get("liens") or 0, prev.get("liens") or 0)
                by_qid[row["qid"]] = row
    entities = []
    for ent in by_qid.values():
        if ent["qid"] in MICRO:
            ent["tier"] = 0
            ent["famille"] = "micro"
            ent["type"] = "micro-État"
        desc = (ent.get("desc") or "").lower()
        if any(bad in desc for bad in BAD_DESC):
            continue
        nom = (ent.get("nom") or "").strip()
        if not nom or nom.startswith("Q") and nom[1:].isdigit():
            continue
        folded = nom.casefold()
        if any(bad in folded for bad in BAN_NAME):
            continue
        debut, fin = ent.get("debut"), ent.get("fin")
        # Régions créées au XXe siècle, empires, et régimes trop brefs.
        if ent["tier"] >= 3 and ent["qid"] not in MICRO:
            if "empire" in folded or "reich" in folded:
                continue
            if debut and debut >= 1830:
                continue
            if debut and fin and debut >= 1789 and (fin - debut) <= 30:
                continue
        ent["nom"] = nom
        entities.append(ent)
    have = {e["qid"] for e in entities}
    for row in fetch_micros():
        if row["qid"] in have:
            for ent in entities:
                if ent["qid"] == row["qid"]:
                    ent["tier"] = 0
                    ent["famille"] = "micro"
                    ent["type"] = "micro-État"
            continue
        row["famille"] = "micro"
        row["type"] = "micro-État"
        row["tier"] = 0
        entities.append(row)
    log(f"{len(entities)} entités historiques retenues")
    return entities


def fetch_micros():
    cache = CACHE / "wd_micros.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    qids = " ".join(f"wd:{qid}" for qid in MICRO)
    query = f"""
SELECT ?item ?itemLabel ?descFr ?descEn ?coord ?start ?end ?area ?links ?frwiki WHERE {{
  VALUES ?item {{ {qids} }}
  ?item wdt:P625 ?coord .
  OPTIONAL {{ ?item wdt:P571 ?start }}
  OPTIONAL {{ ?item wdt:P576 ?end }}
  OPTIONAL {{ ?item wdt:P2046 ?area }}
  OPTIONAL {{ ?item wikibase:sitelinks ?links }}
  OPTIONAL {{ ?item schema:description ?descFr . FILTER(LANG(?descFr) = "fr") }}
  OPTIONAL {{ ?item schema:description ?descEn . FILTER(LANG(?descEn) = "en") }}
  OPTIONAL {{
    ?art schema:about ?item ;
         schema:isPartOf <https://fr.wikipedia.org/> ;
         schema:name ?frwiki .
  }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "fr,en". }}
}}
"""
    log("Wikidata micro-États…")
    data = sparql(query)
    rows = []
    seen = set()
    for b in data["results"]["bindings"]:
        def val(key):
            return b[key]["value"] if key in b else None
        qid = val("item").rsplit("/", 1)[-1]
        if qid in seen:
            continue
        seen.add(qid)
        inside = (val("coord") or "").replace("Point(", "").replace(")", "")
        lon_s, lat_s = inside.split()
        area = val("area")
        try:
            area_f = float(area) if area else None
        except ValueError:
            area_f = None
        if area_f and area_f > 2_000_000:
            area_f = area_f / 1e6
        rows.append(
            {
                "qid": qid,
                "nom": val("itemLabel"),
                "desc": val("descFr") or val("descEn") or "",
                "lon": float(lon_s),
                "lat": float(lat_s),
                "debut": _year(val("start")),
                "fin": _year(val("end")),
                "km2": area_f,
                "liens": int(float(val("links") or 0)),
                "wiki": val("frwiki"),
            }
        )
    cache.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    log(f"  {len(rows)} micro-États")
    return rows


def load_admin1():
    out = []
    for rec, geom in read_shp(RAW / "ne_10m_admin_1_states_provinces.shp"):
        nom = (rec.get("name_fr") or rec.get("name") or "").strip()
        if not nom or nom.upper() == "N/A":
            continue
        try:
            lat = float(rec.get("latitude"))
            lon = float(rec.get("longitude"))
        except (TypeError, ValueError):
            continue
        if not (-26 <= lon <= 62 and 34 <= lat <= 83):
            continue
        try:
            area = float(rec.get("area_sqkm") or 0)
        except (TypeError, ValueError):
            area = 0
        out.append({"nom": nom, "lat": lat, "lon": lon, "km2": area})
    return out


def load_places():
    out = []
    for rec, _geom in read_shp(RAW / "ne_10m_populated_places.shp"):
        nom = (rec.get("NAME_FR") or rec.get("NAME") or "").strip()
        if not nom:
            continue
        try:
            lat = float(rec.get("LATITUDE"))
            lon = float(rec.get("LONGITUDE"))
            pop = int(float(rec.get("POP_MAX") or 0))
        except (TypeError, ValueError):
            continue
        if not (-26 <= lon <= 62 and 34 <= lat <= 83):
            continue
        out.append({"nom": nom, "lat": lat, "lon": lon, "pop": pop})
    return out


def entity_score(ent, anchor_m):
    """Plus bas, mieux. Près de la ville principale, un palier local
    plutôt qu'un grand royaume, et un siège antérieur à 1800
    plutôt qu'un régime du XIXe siècle au même endroit."""
    fame = math.log((ent.get("liens") or 0) + 1)
    # Un grand État du XIXe siècle cède la place à un siège plus ancien.
    # Un duché ou un canton de la même époque garde son palier.
    late = 10 if ent["tier"] >= 3 and ent.get("debut") and ent["debut"] >= 1800 else 0
    return anchor_m / 1000 * 1.1 + ent["tier"] * 12 + late - fame * 5


def assign_names(geo, entities, admin1, places):
    parcels = []
    geoms_m = []
    for feat in geo["features"]:
        ll = shape(feat["geometry"])
        gm = clean(project(ll, TO_M))
        parcels.append(feat)
        geoms_m.append(gm)
    points_m = []
    for ent in entities:
        pt = project(Point(ent["lon"], ent["lat"]), TO_M)
        ent["x"] = pt.x
        ent["y"] = pt.y
        points_m.append(pt)
    tree = STRtree(points_m)

    place_pts = []
    for row in places:
        pt = project(Point(row["lon"], row["lat"]), TO_M)
        row["x"], row["y"] = pt.x, pt.y
        place_pts.append(pt)
    place_tree = STRtree(place_pts) if place_pts else None

    anchors = []
    inside_idx = defaultdict(list)
    # Une entité dont le point est dans une maille ne peut pas être prise
    # par la voisine. À 8 km (côte, détroit), la maille la plus proche gagne.
    options = defaultdict(list)
    for i, geom in enumerate(geoms_m):
        if geom is None:
            anchors.append(None)
            continue
        centre = geom.representative_point()
        anchor = centre
        if place_tree is not None:
            best_pop = -1
            # La ville doit être dans la maille. À 8 km, une métropole
            # voisine volait l'ancre (Florence pour la maille de Venise).
            for k in place_tree.query(geom.buffer(1_000)):
                k = int(k)
                d = geom.distance(place_pts[k])
                if d > 1_000:
                    continue
                if places[k]["pop"] > best_pop:
                    best_pop = places[k]["pop"]
                    anchor = place_pts[k]
        anchors.append(anchor)
        for j in tree.query(geom.buffer(8_000)):
            j = int(j)
            pt = points_m[j]
            dist = geom.distance(pt)
            if dist > 8_000:
                continue
            if dist == 0:
                inside_idx[i].append(j)
            options[j].append((dist, pt.distance(anchor), i))

    owner = {}
    owner_dist = {}
    for j, opts in options.items():
        inside = [o for o in opts if o[0] == 0]
        if inside:
            dist, da, i = min(inside, key=lambda o: (o[1], o[0]))
            # Siège juste de l'autre côté de la limite, collé à la ville.
            # Pas pour un micro-État : il reste dans la maille qui le contient.
            if entities[j]["tier"] > 0:
                near = [
                    o for o in opts
                    if 0 < o[0] <= 8_000 and o[1] <= 25_000 and o[1] + 15_000 < da
                ]
                if near:
                    dist, da, i = min(near, key=lambda o: (o[1], o[0]))
        else:
            dist, da, i = min(opts, key=lambda o: (o[1], o[0]))
        owner[j] = i
        owner_dist[j] = dist

    buckets = defaultdict(list)
    for j, i in owner.items():
        anchor = anchors[i]
        if anchor is None:
            continue
        da = points_m[j].distance(anchor)
        # Le micro-État nomme la maille qui contient son siège, même large.
        if entities[j]["tier"] > 0 and da > 75_000:
            continue
        buckets[i].append(j)

    taken_cell = {}
    for i, js in buckets.items():
        pool = js
        if any(entities[j]["tier"] <= 3 for j in js):
            pool = [j for j in js if entities[j]["tier"] <= 3]
        anchor = anchors[i]

        micros = [j for j in js if entities[j]["tier"] == 0]
        if micros:
            j = min(micros, key=lambda j: points_m[j].distance(anchor))
        else:
            def key(j, anchor=anchor):
                return entity_score(entities[j], points_m[j].distance(anchor))

            j = min(pool, key=key)
        taken_cell[i] = (j, owner_dist[j])

    for row in admin1:
        pt = project(Point(row["lon"], row["lat"]), TO_M)
        row["x"], row["y"] = pt.x, pt.y

    used_names = set()

    def unique(nom):
        base = nom.strip()
        if base.casefold() not in used_names:
            used_names.add(base.casefold())
            return base
        n = 2
        while f"{base} · {n}".casefold() in used_names:
            n += 1
        final = f"{base} · {n}"
        used_names.add(final.casefold())
        return final

    for i, feat in enumerate(parcels):
        props = feat["properties"]
        geom = geoms_m[i]
        winner = taken_cell.get(i, (None,))[0]
        aussi = []
        for j in inside_idx.get(i, []):
            if j == winner:
                continue
            aussi.append(entities[j])
        aussi.sort(key=lambda e: (-(e.get("liens") or 0), e["tier"]))
        aussi = aussi[:6]

        if i in taken_cell:
            j, dist = taken_cell[i]
            ent = entities[j]
            inside = dist == 0
            props.update(
                {
                    "nom": unique(ent["nom"]),
                    "famille": ent["famille"],
                    "type": ent["type"],
                    "debut": ent.get("debut"),
                    "fin": ent.get("fin"),
                    "qid": ent["qid"],
                    "description": (ent.get("desc") or "")[:280],
                    "wiki": (
                        "https://fr.wikipedia.org/wiki/" + urllib.parse.quote(ent["wiki"].replace(" ", "_"))
                        if ent.get("wiki")
                        else f"https://www.wikidata.org/wiki/{ent['qid']}"
                    ),
                    "source": "siege" if inside else "proche",
                    "distance_km": 0 if inside else round(dist / 1000),
                }
            )
        else:
            props.update(_fallback(geom, admin1, places, unique, anchors[i]))
        props["aussi"] = [
            {
                "nom": a["nom"],
                "type": a["type"],
                "debut": a.get("debut"),
                "fin": a.get("fin"),
                "qid": a["qid"],
            }
            for a in aussi
        ]
        props["densite"] = len(inside_idx.get(i, []))
        props["fois"] = round(props["km2"] / LIECHTENSTEIN_KM2, 1)
    return parcels


def _fallback(geom, admin1, places, unique, anchor=None):
    if geom is None:
        return {
            "nom": unique("Territoire sans nom"),
            "famille": "lieu",
            "type": "lieu",
            "debut": None,
            "fin": None,
            "qid": None,
            "description": "",
            "wiki": None,
            "source": "ville",
            "distance_km": None,
        }
    c = anchor if anchor is not None else geom.representative_point()
    best_admin = None
    best_d = 1e18
    for row in admin1:
        if row.get("km2") and row["km2"] > 250_000:
            continue
        d = math.hypot(row["x"] - c.x, row["y"] - c.y)
        if d < best_d:
            best_d = d
            best_admin = row
    # La province actuelle seulement si son point de label est vraiment dans le territoire
    # ou à moins de 70 km, et qu'elle n'est pas immense.
    if best_admin and (geom.contains(Point(best_admin["x"], best_admin["y"])) or best_d < 70_000):
        return {
            "nom": unique(best_admin["nom"]),
            "famille": "lieu",
            "type": "province actuelle",
            "debut": None,
            "fin": None,
            "qid": None,
            "description": "Nom de la province actuelle, faute d'entité historique assez proche.",
            "wiki": None,
            "source": "province",
            "distance_km": round(best_d / 1000),
        }
    best_place = None
    best_key = None
    for row in places:
        pt = Point(row["x"], row["y"])
        inside = geom.distance(pt) <= 8_000
        d = 0 if inside else geom.distance(pt)
        if not inside and d > 180_000:
            continue
        # La plus peuplée dedans, sinon la plus proche.
        key = (0 if inside else 1, -row["pop"] if inside else d)
        if best_key is None or key < best_key:
            best_key = key
            best_place = row
    if best_place:
        return {
            "nom": unique(best_place["nom"]),
            "famille": "lieu",
            "type": "ville principale",
            "debut": None,
            "fin": None,
            "qid": None,
            "description": "Nom de la ville principale, faute d'entité historique assez proche.",
            "wiki": None,
            "source": "ville",
            "distance_km": 0 if best_key[0] == 0 else round(geom.distance(Point(best_place["x"], best_place["y"])) / 1000),
        }
    return {
        "nom": unique("Terre sans siège connu"),
        "famille": "lieu",
        "type": "lieu",
        "debut": None,
        "fin": None,
        "qid": None,
        "description": "Aucune entité historique ni ville notable assez proche.",
        "wiki": None,
        "source": "ville",
        "distance_km": None,
    }


def teintes(features):
    geoms = []
    for feat in features:
        geoms.append(clean(project(shape(feat["geometry"]), TO_M)))
    tree = STRtree([g.buffer(400) if g is not None else Point(0, 0) for g in geoms])
    adj = [[] for _ in features]
    for i, geom in enumerate(geoms):
        if geom is None:
            continue
        for j in tree.query(geom.buffer(400)):
            j = int(j)
            if j <= i or geoms[j] is None:
                continue
            if geom.distance(geoms[j]) < 2000:
                adj[i].append(j)
                adj[j].append(i)
    for i, feat in enumerate(features):
        used = {features[j]["properties"].get("teinte") for j in adj[i] if "teinte" in features[j]["properties"]}
        same = {
            features[j]["properties"].get("teinte")
            for j in adj[i]
            if features[j]["properties"].get("famille") == feat["properties"].get("famille")
            and "teinte" in features[j]["properties"]
        }
        for t in (0, 1, 2):
            if t not in same:
                feat["properties"]["teinte"] = t
                break
        else:
            feat["properties"]["teinte"] = 0
        feat["properties"].pop("teinte_tmp", None)
        _ = used


def write_atlas(features, meta):
    # Alléger la géométrie déjà simplifiée : 4 décimales.
    for feat in features:
        _round_coords(feat["geometry"])
        props = feat["properties"]
        props["famille_label"] = FAMILLE_LABEL.get(props.get("famille"), props.get("famille"))
    areas = sorted(f["properties"]["km2"] for f in features)
    sources = defaultdict(int)
    for f in features:
        sources[f["properties"].get("source")] += 1
    atlas = {
        "titre": "L'Europe des mille Liechtenstein",
        "genere": "2026-11-27",
        "compte": len(features),
        "liechtenstein_km2": LIECHTENSTEIN_KM2,
        "mediane_km2": areas[len(areas) // 2],
        "min_km2": areas[0],
        "max_km2": areas[-1],
        "p10_km2": areas[len(areas) // 10],
        "p90_km2": areas[min(len(areas) - 1, len(areas) * 9 // 10)],
        "total_km2": round(sum(areas)),
        "sources": dict(sources),
        "meta": meta,
        "geojson": {"type": "FeatureCollection", "features": features},
    }
    text = "window.ATLAS = " + json.dumps(atlas, ensure_ascii=False, separators=(",", ":")) + ";\n"
    path = WEB / "entites.js"
    path.write_text(text, encoding="utf-8")
    log(f"écrit {path} ({path.stat().st_size/1e6:.1f} Mo)")
    log(f"sources {dict(sources)}")
    return atlas


def _round_coords(geom):
    gtype = geom["type"]
    if gtype == "Polygon":
        geom["coordinates"] = [[_r(p) for p in ring] for ring in geom["coordinates"]]
    elif gtype == "MultiPolygon":
        geom["coordinates"] = [[[_r(p) for p in ring] for ring in poly] for poly in geom["coordinates"]]


def _r(p):
    return [round(p[0], 4), round(p[1], 4)]


def step_land():
    land, countries = load_land()
    km2 = land.area / 1e6
    log(f"superficie des terres retenues : {km2:,.0f} km²".replace(",", " "))
    clip_ll = europe_clip()
    log("contrôle du masque :")
    for nom, (lon, lat, expected) in probe_points().items():
        got = clip_ll.contains(Point(lon, lat))
        if got != expected:
            log(f"  ÉCART {nom}: attendu {'dedans' if expected else 'dehors'}, obtenu {'dedans' if got else 'dehors'}")
    log("contrôle des terres (tolérance 3 km) :")
    prepared = prep(land)
    for nom, (lon, lat, expected) in probe_points().items():
        if not expected:
            continue
        pt = project(Point(lon, lat), TO_M)
        if not prepared.intersects(pt.buffer(3000)):
            log(f"  HORS TERRE {nom}")
    countries.sort(key=lambda c: -c["km2"])
    log("plus grandes parts :")
    for c in countries[:15]:
        log(f"  {c['km2']:.0f} km²  {c['nom']}")
    CACHE.mkdir(parents=True, exist_ok=True)
    # Cache binaire via wkt est lourd ; on refait le land dans geom si besoin.
    # On garde les pays projetés en geojson simplifié pour l'étape geom.
    payload = {
        "countries": [
            {"nom": c["nom"], "code": c["code"], "geometry": mapping(project(c["geom"], TO_LL))}
            for c in countries
        ]
    }
    (CACHE / "pays.geojson").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    land_ll = project(land, TO_LL)
    (CACHE / "terre.geojson").write_text(json.dumps(mapping(land_ll)), encoding="utf-8")
    return land, countries


def step_geom():
    if not (CACHE / "terre.geojson").exists():
        land, countries = step_land()
    else:
        log("rechargement des terres…")
        land = clean(project(shape(json.loads((CACHE / "terre.geojson").read_text(encoding="utf-8"))), TO_M))
        raw = json.loads((CACHE / "pays.geojson").read_text(encoding="utf-8"))
        countries = []
        for c in raw["countries"]:
            gm = clean(project(shape(c["geometry"]), TO_M))
            if gm is None:
                continue
            countries.append({"nom": c["nom"], "code": c["code"], "geom": gm, "km2": gm.area / 1e6})
    # Contrôle du pavage.
    radius = 50_000
    h1 = hexagon(0, 0, radius)
    h2 = hexagon(1.5 * radius, math.sqrt(3) / 2 * radius, radius)
    overlap = h1.intersection(h2).area / h1.area
    log(f"recouvrement de deux hexagones voisins : {overlap:.4f} (proche de 0)")
    cells, radius = build_cells(land)
    dump_geom(cells, countries)
    return radius


def step_name():
    geo = json.loads((CACHE / "cells.geojson").read_text(encoding="utf-8"))
    entities = load_entities()
    for ent in entities:
        pass
    admin1 = load_admin1()
    places = load_places()
    log("attribution des noms…")
    features = assign_names(geo, entities, admin1, places)
    log("teintes…")
    teintes(features)
    meta = {
        "borne": "Islande à l'Oural, Svalbard aux détroits turcs, Chypre incluse. Anatolie, Caucase du Sud, Groenland, Açores, Madère, Canaries, Ceuta et Melilla exclus.",
        "maille": "Hexagones d'aire égale, coupés par la côte. Les îles lointaines trop petites restent entières.",
    }
    atlas = write_atlas(features, meta)
    _report(atlas)
    return atlas


CHECKS = [
    ("Paris", 2.35, 48.86, ("Paris", "Hurepoix", "Parisis", "Lutèce")),
    ("Vaduz", 9.52, 47.14, ("Liechtenstein", "Vaduz")),
    ("Rome", 12.50, 41.90, ("Vatican", "Rome", "Roma", "pontif")),
    ("Athènes", 23.73, 37.98, ("Athènes", "Athens", "Attique")),
    ("Madrid", -3.70, 40.42, ("Madrid", "Castille", "Tolède")),
    ("Prague", 14.42, 50.08, ("Prague", "Bohême", "Bohem")),
    ("Cracovie", 19.94, 50.06, ("Cracovie", "Pologne", "Petite-Pologne")),
    ("Dublin", -6.26, 53.35, ("Dublin", "Leinster", "Irlande")),
    ("Stockholm", 18.07, 59.33, ("Stockholm", "Uppsala", "Uppland", "Suède")),
    ("Lisbonne", -9.14, 38.72, ("Lisbonne", "Portugal", "Estrémadure")),
    ("Kyiv", 30.52, 50.45, ("Kiev", "Kyiv", "Rus")),
    ("Moscou", 37.62, 55.75, ("Moscou", "Moscow", "Moscovie")),
    ("Édimbourg", -3.19, 55.95, ("Édimbourg", "Écosse", "Scotland")),
    ("Bruxelles", 4.35, 50.85, ("Bruxelles", "Brabant")),
    ("Vienne", 16.37, 48.21, ("Vienne", "Autriche", "Ostmark")),
    ("La Valette", 14.51, 35.90, ("Malte", "Valette")),
    ("Andorre", 1.52, 42.51, ("Andorre",)),
    ("Monaco", 7.42, 43.73, ("Monaco",)),
    ("Luxembourg", 6.13, 49.61, ("Luxembourg",)),
    ("Saint-Marin", 12.45, 43.93, ("Marin",)),
    ("Londres", -0.12, 51.51, ("Londres", "London", "Middlesex")),
    ("Berlin", 13.40, 52.52, ("Berlin", "Brandebourg")),
    ("Berne", 7.45, 46.95, ("Berne", "Bern")),
    ("Nantes", -1.55, 47.22, ("Nantes", "Bretagne", "Retz")),
    ("Strasbourg", 7.75, 48.57, ("Strasbourg",)),
    ("Milan", 9.19, 45.46, ("Milan",)),
    ("Belgrade", 20.46, 44.79, ("Serbie", "Belgrade")),
    ("Francfort", 8.68, 50.11, ("Francfort", "Frankfurt")),
    ("Venise", 12.32, 45.44, ("Venise", "Vénétie", "Padoue", "Bologne", "Vérone", "Ferrare")),
]


def _report(atlas):
    feats = atlas["geojson"]["features"]
    log("--- contrôle de sièges ---")
    for nom, lon, lat, words in CHECKS:
        pt = project(Point(lon, lat), TO_M)
        best = None
        best_d = 1e18
        for feat in feats:
            gm = project(shape(feat["geometry"]), TO_M)
            d = gm.distance(pt)
            if d < best_d:
                best_d = d
                best = feat
        label = best["properties"]["nom"]
        hit = any(w.casefold() in label.casefold() for w in words)
        log(f"  {'ok' if hit else '??'} {nom} → {label} ({best['properties']['source']}, {best_d/1000:.0f} km)")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("step", nargs="?", default="all", choices=("land", "geom", "fetch", "name", "all"))
    args = parser.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    WEB.mkdir(parents=True, exist_ok=True)
    if args.step in ("land", "all"):
        step_land()
    if args.step in ("geom", "all"):
        step_geom()
    if args.step in ("fetch", "name", "all"):
        if args.step == "fetch":
            load_entities()
            return
        step_name()


if __name__ == "__main__":
    main()
