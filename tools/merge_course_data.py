#!/usr/bin/env python3
"""Slår ihop banfilerna från alla regioner till en färdig mapp.

Varje region byggs för sig. En region som inte byggdes den här gången (vald bort eller
misslyckad) behåller sina banor från förra bygget, så att inget land försvinner ur appen.

Användning:
  merge_course_data.py --new new --old old --regions tools/regions.txt --out data

  new/<region>/courses/*.json + manifest.jsonl   det som byggdes nu
  old/                                          grenen course-data (kan saknas)

Data © OpenStreetMap contributors, tillgänglig under Open Database License (ODbL).
"""

import argparse
import glob
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_course_data import build_tiles  # noqa: E402
from join_split_courses import join  # noqa: E402


def read_manifest(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_manifest(path, entries):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def entries_from_tiles(old):
    """Alla banor i förra bygget, för den första körningen då det inte finns listor per region."""
    entries = {}
    for path in sorted(glob.glob(os.path.join(old, "tiles", "*.json"))):
        for entry in read_json(path, {}).get("courses", []):
            entries[entry["id"]] = entry
    return list(entries.values())


def merge(new, old, names, out):
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(os.path.join(out, "courses"))
    old_regions = set(read_json(os.path.join(old, "meta.json"), {}).get("regions", []))

    taken, all_entries, included, manifests = set(), [], [], {}

    def add(entries, source):
        """Kopierar banorna. Samma bana i två regioner (vid en gräns) tas bara en gång."""
        for entry in entries:
            if entry["id"] in taken:
                continue
            path = os.path.join(source, "courses", f"{entry['id']}.json")
            if not os.path.exists(path):
                continue
            taken.add(entry["id"])
            shutil.copyfile(path, os.path.join(out, "courses", f"{entry['id']}.json"))
            all_entries.append(entry)

    missing = []
    for name in names:
        entries = read_manifest(os.path.join(new, name, "manifest.jsonl"))
        if entries:
            add(entries, os.path.join(new, name))
            manifests[name] = entries
            included.append(name)
            print(f"{name}: {len(entries)} courses, new", flush=True)
        else:
            missing.append(name)

    use_tiles = False
    for name in missing:
        entries = read_manifest(os.path.join(old, "manifests", f"{name}.jsonl"))
        if entries:
            add(entries, old)
            manifests[name] = entries
            included.append(name)
            print(f"{name}: {len(entries)} courses, kept from last build", flush=True)
        elif name in old_regions:
            use_tiles = True
            included.append(name)
            print(f"{name}: kept from last build", flush=True)
        else:
            print(f"::warning::No course data for {name} yet", flush=True)
    if use_tiles:
        add(entries_from_tiles(old), old)

    if not all_entries:
        sys.exit("No courses at all – nothing is published")
    # Skydd: ett bygge som tappat många banor ska inte ersätta det förra.
    before = read_json(os.path.join(old, "meta.json"), {}).get("courses", 0)
    if len(all_entries) < before * 0.9:
        sys.exit(f"Only {len(all_entries)} courses, was {before} – nothing is published")

    # Banor som är ritade i två delar blir hela. Listorna per region skrivs efteråt, så att de stämmer.
    removed = join(out, all_entries)
    print(f"{len(removed)} split courses joined", flush=True)
    current = {entry["id"]: entry for entry in all_entries if entry["id"] not in removed}
    all_entries = list(current.values())
    for name, entries in manifests.items():
        write_manifest(os.path.join(out, "manifests", f"{name}.jsonl"),
                       [current[e["id"]] for e in entries if e["id"] in current])

    manifest = os.path.join(out, "all.jsonl")
    write_manifest(manifest, all_entries)
    build_tiles(out, manifest, ", ".join(n for n in names if n in included))
    os.remove(manifest)


def region_names(path):
    with open(path, encoding="utf-8") as f:
        return [line.split()[0] for line in f if line.strip() and not line.startswith("#")]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--new", required=True)
    parser.add_argument("--old", required=True)
    parser.add_argument("--regions", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    merge(args.new, args.old, region_names(args.regions), args.out)
