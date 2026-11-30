#!/usr/bin/env python3
"""Check that the coverage ledger describes Git objects at the frozen revision."""
import argparse
import csv
import json
import subprocess
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET


def git(directory, *args, required=True):
    result = subprocess.run(
        ["git", "-C", directory, *args], text=True, capture_output=True, check=False
    )
    if result.returncode and required:
        raise ValueError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout if result.returncode == 0 else None


def gitlinks(checkout, revision, parent=""):
    directory = checkout / parent
    for entry in git(directory, "ls-tree", "-rz", revision).rstrip("\0").split("\0"):
        if not entry:
            continue
        metadata, path = entry.split("\t", 1)
        mode, kind, object_id = metadata.split()
        if mode != "160000":
            continue
        full_path = str(Path(parent) / path)
        yield full_path, object_id
        if git(checkout / full_path, "rev-parse", "--show-prefix", required=False) != "\n":
            raise ValueError(f"Initialize the pinned submodule at {full_path}")
        yield from gitlinks(checkout, object_id, full_path)


def profiles(pom):
    root = ET.fromstring(pom)
    result = defaultdict(set)
    for profile in root.findall("{*}profiles/{*}profile"):
        name = profile.findtext("{*}id")
        for node in profile.findall("{*}subprojects/{*}subproject"):
            result[node.text].add(name)
    return result


def coordinates(pom):
    root = ET.fromstring(pom)
    group = root.findtext("{*}groupId") or root.findtext("{*}parent/{*}groupId")
    version = root.findtext("{*}version") or root.findtext("{*}parent/{*}version")
    artifact = root.findtext("{*}artifactId")
    return f"{group}:{artifact}:{version}", root.findtext("{*}packaging", default="jar")


def source_for(path, pins, candidate):
    for directory in (Path(path), *Path(path).parents):
        if str(directory) in pins:
            return str(directory), pins[str(directory)]
    return ".", candidate


def read_rows(directory, filename):
    with (directory / filename).open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def verify(directory, checkout):
    candidate = json.loads((directory / "candidate.json").read_text(encoding="utf-8"))
    revision = candidate["development_suite"]
    pins = dict(gitlinks(checkout, revision))
    pin_rows = read_rows(directory, "gitlinks.tsv")
    checked_pins = {row["path"]: row["revision"] for row in pin_rows}
    if pins != checked_pins or len(checked_pins) != len(pin_rows):
        raise ValueError("gitlinks.tsv differs from the recursive candidate git tree")

    wrapper = git(checkout, "show", f"{revision}:.mvn/wrapper/maven-wrapper.properties")
    if f"apache-maven-{candidate['maven_wrapper_version']}-bin.zip" not in wrapper:
        raise ValueError("candidate.json differs from the pinned Maven wrapper")
    for path, catalog in candidate["external_catalogs"].items():
        if git(checkout / path, "rev-parse", "--show-prefix", required=False) != "\n":
            raise ValueError(f"Clone the separate catalog at {path}")
        git(checkout / path, "cat-file", "-e", f"{catalog['revision']}^{{commit}}")
        if path in pins:
            raise ValueError(f"Separate catalog {path} is already a candidate gitlink")
        pins[path] = catalog["revision"]

    reactor = profiles(git(checkout, "show", f"{revision}:pom.xml"))
    rows = read_rows(directory, "coverage.tsv")
    paths = {row["path"] for row in rows}
    if len(paths) != len(rows):
        raise ValueError("coverage.tsv contains duplicate paths")
    missing = (set(reactor) | set(pins)) - paths
    if missing:
        raise ValueError(f"Missing coverage rows: {', '.join(sorted(missing))}")

    for row in rows:
        path = row["path"]
        source, expected_revision = source_for(path, pins, revision)
        if row["revision"] != expected_revision:
            raise ValueError(f"{path}: incorrect source revision")
        if row["root_profile"] != ",".join(sorted(reactor.get(path, ()))):
            raise ValueError(f"{path}: incorrect root reactor profile")
        if row["descriptor"] == "pom.xml":
            pom_path = Path(path).relative_to(source) / "pom.xml"
            pom = git(checkout / source, "show", f"{expected_revision}:{pom_path}")
            gav, packaging = coordinates(pom)
            if (row["coordinate"], row["packaging"]) != (gav, packaging):
                raise ValueError(f"{path}: POM coordinate or packaging differs from the candidate")
            if path in reactor:
                model = ET.fromstring(pom)
                for tag in ("{*}modules/{*}module", "{*}subprojects/{*}subproject"):
                    for child in model.findall(tag):
                        nested_path = str(Path(path) / child.text)
                        if nested_path not in paths:
                            raise ValueError(f"Missing child Maven project: {nested_path}")
        for mode in ("jvm", "native", "jlink"):
            if row[mode] not in {"direct", "consumer", "build", "pending", "unsupported", "n/a"}:
                raise ValueError(f"{path}: invalid applicability for {mode}")
        for field in ("owned_feature", "fixture", "expected_artifact", "owner", "platform"):
            if not row[field]:
                raise ValueError(f"{path}: missing {field}")

    print(f"candidate={revision}")
    print(f"profile_projects={len(reactor)} gitlinks={len(checked_pins)} external_catalogs={len(candidate['external_catalogs'])}")
    print(f"coverage_rows={len(rows)} maven_descriptors={sum(row['descriptor'] == 'pom.xml' for row in rows)}")
    print("PASS: candidate gitlinks, root profiles, Maven coordinates and coverage rows agree")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        verify(Path(__file__).resolve().parent, args.checkout.resolve())
    except (OSError, ValueError, ET.ParseError) as error:
        parser.exit(1, f"{error}\n")
