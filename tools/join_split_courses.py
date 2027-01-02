#!/usr/bin/env python3
"""Lagar banor som är ritade i två delar i OpenStreetMap.

Ligger några hål på andra sidan en väg ritas de ibland som en egen liten bana, ofta utan
namn. Royal Melbourne West fick då 14 hål, och hål 13–16 hamnade på en "bana" för sig.

En del slås ihop med grannen bara när allt detta stämmer:
  - delen är inte en hel bana själv, och högst lika stor som grannen
  - de ligger högst 400 m från varandra
  - namnen säger inte emot varandra
  - hålen blir tillsammans precis 1–9, 1–18, 1–27 eller 1–36, utan luckor eller dubbletter
    (räknat per bana, när hålen är märkta med course=)
  - det finns bara en granne som passar

Data © OpenStreetMap contributors, tillgänglig under Open Database License (ODbL).
"""

import json
import math
import os
import re

from shapely import affinity
from shapely.geometry import Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

from build_course_data import latlon, rings

MAX_GAP = 400          # meter
DEGREE = 111_200       # meter per breddgrad
COMMON_WORDS = {"golf", "golfclub", "golfklubb", "golfklub", "golfbane", "golfbana", "golfplatz", "club",
                "klubb", "course", "courses", "country", "links", "resort", "park", "public", "municipal",
                "the", "and", "of", "de", "del", "la", "el", "le", "real", "royal", "new", "old", "at", "gc", "cc"}


def words(name):
    return {w for w in re.findall(r"\w+", (name or "").lower()) if len(w) > 1} - COMMON_WORDS


def names_agree(part, whole):
    a, b = part["name"], whole["name"]
    if not a or not b or a == b:
        return True
    # Två nior med olika namn (Blackbird och Red Feather) är olika banor.
    return len(part["holes"]) < 9 and bool(words(a) & words(b))


def refs_by_course(course):
    result = {}
    for hole in course["holes"]:
        result.setdefault(hole.get("course"), []).append(hole["ref"])
    return result


def is_full(refs):
    return len(refs) in (9, 18, 27, 36) and sorted(refs) == list(range(1, len(refs) + 1))


def shape_of(course):
    """Banans yta (x = longitud, y = latitud)."""
    return unary_union([Polygon([(x, y) for y, x in r]).buffer(0) for r in course["outline"] if len(r) >= 4])


def completes(part, whole):
    """Blir varje bana som delen innehåller hål till hel tillsammans med grannen?"""
    theirs = refs_by_course(whole)
    return all(is_full(theirs.get(name, []) + refs) for name, refs in refs_by_course(part).items())


def merged(whole, part):
    shape = unary_union([shape_of(whole), shape_of(part)])
    west, south, east, north = shape.bounds
    center = shape.representative_point()
    water = list(whole["water"])
    water += [w for w in part["water"] if w not in water]
    return {**whole,
            "name": whole["name"] or part["name"],
            "center": latlon(center.x, center.y),
            "bbox": [round(v, 6) for v in (south, west, north, east)],
            "outline": rings(shape),
            "holes": sorted(whole["holes"] + part["holes"], key=lambda h: h["ref"]),
            "greens": whole["greens"] + part["greens"],
            "bunkers": whole["bunkers"] + part["bunkers"],
            "fairways": (whole.get("fairways") or []) + (part.get("fairways") or []),
            "water": water}


def join(out, entries):
    """Ändrar banfilerna i `out` och raderna i `entries`. Returnerar id för delarna som försvann."""
    folder = os.path.join(out, "courses")

    def read(cid):
        with open(os.path.join(folder, f"{cid}.json"), encoding="utf-8") as f:
            return json.load(f)

    # Bara det som behövs för att hitta paren hålls i minnet.
    courses = []
    for entry in entries:
        data = read(entry["id"])
        shape = shape_of(data)
        if not shape.is_empty:
            courses.append({"entry": entry, "shape": shape, "name": data["name"],
                            "holes": [{"ref": h["ref"], "course": h.get("course")} for h in data["holes"]]})
    tree = STRtree([c["shape"] for c in courses])

    pairs = []
    for i, part in enumerate(courses):
        if any(is_full(refs) for refs in refs_by_course(part).values()):
            continue
        squeeze = math.cos(math.radians(part["entry"]["center"][0]))
        reach = MAX_GAP / DEGREE / max(squeeze, 0.2)
        fits = []
        for j in tree.query(part["shape"].buffer(reach)):
            whole = courses[int(j)]
            if int(j) == i or (len(whole["holes"]), whole["entry"]["id"]) <= (len(part["holes"]), part["entry"]["id"]):
                continue
            if not names_agree(part, whole) or not completes(part, whole):
                continue
            flat = [affinity.scale(s, xfact=squeeze, origin=(0, 0)) for s in (part["shape"], whole["shape"])]
            if flat[0].distance(flat[1]) * DEGREE <= MAX_GAP:
                fits.append(int(j))
        if len(fits) == 1:
            pairs.append((i, fits[0]))

    # En bana kan bara lagas en gång per bygge, och en del som ska bort får inte ta emot något.
    removed, used = set(), set()
    for i, j in pairs:
        if i in used or j in used:
            continue
        used |= {i, j}
        part, whole = courses[i]["entry"], courses[j]["entry"]
        data = merged(read(whole["id"]), read(part["id"]))
        with open(os.path.join(folder, f"{whole['id']}.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
        os.remove(os.path.join(folder, f"{part['id']}.json"))
        whole.update(name=data["name"], center=data["center"], bbox=data["bbox"], holes=len(data["holes"]))
        removed.add(part["id"])
        print(f"  joined {part['id']} ({len(courses[i]['holes'])} holes) into {data['name'] or whole['id']}", flush=True)
    return removed
