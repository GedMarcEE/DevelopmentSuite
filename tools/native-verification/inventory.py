#!/usr/bin/env python3
"""Inventory packaged Native Image metadata in explicit local JARs."""

import argparse
import hashlib
import json
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile


PREFIX = "META-INF/native-image/"
INITIALIZATION_OPTIONS = ("--initialize-at-build-time", "--initialize-at-run-time")


def property_lines(data):
    """Join Java properties continuation lines, preserving escaped backslashes."""
    pending = None
    for line in re.split(r"\r\n|\r|\n", data.decode("latin-1")):
        line = line.lstrip(" \t\f")
        if pending is None and (not line or line.startswith(("#", "!"))):
            continue
        pending = (pending or "") + line
        trailing = len(pending) - len(pending.rstrip("\\"))
        if trailing % 2:
            pending = pending[:-1]
            continue
        yield pending
        pending = None
    if pending is not None:
        yield pending


def unescape_property(value):
    escapes = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}

    def unescape(match):
        character = match[1]
        if character.startswith("u"):
            if not re.fullmatch(r"u[0-9a-fA-F]{4}", character):
                raise ValueError("invalid Unicode escape in Java properties")
            return chr(int(character[1:], 16))
        return escapes.get(character, character)

    return re.sub(r"\\(u.{0,4}|.)", unescape, value)


def initialization_options(data):
    args = ""
    for line in property_lines(data):
        key, value = re.fullmatch(
            r"((?:\\.|[^\\ \t\f=:])*)[ \t\f]*[=:]?[ \t\f]*(.*)", line
        ).groups()
        if unescape_property(key) == "Args":
            args = value

    args = unescape_property(args)
    return [
        argument for argument in re.split(r"\s+", args, flags=re.ASCII)
        if argument.partition("=")[0] in INITIALIZATION_OPTIONS
    ]


def inventory(path):
    digest = hashlib.sha256()
    resources = []
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        stream.seek(0)
        with ZipFile(stream) as jar:
            for entry in jar.infolist():
                if entry.is_dir() or not entry.filename.startswith(PREFIX):
                    continue
                resource = {"path": entry.filename}
                if entry.filename.rsplit("/", 1)[-1] == "native-image.properties":
                    try:
                        resource["initialization_options"] = initialization_options(jar.read(entry))
                    except (BadZipFile, RuntimeError, ValueError, NotImplementedError) as exc:
                        raise ValueError(f"{entry.filename}: {exc}") from exc
                resources.append(resource)
    resources.sort(key=lambda resource: (resource["path"], resource.get("initialization_options", [])))
    return {"filename": path.name, "sha256": digest.hexdigest(), "resources": resources}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jars", metavar="JAR", type=Path, nargs="+")
    args = parser.parse_args()
    archives = []
    for path in args.jars:
        try:
            archives.append(inventory(path))
        except (OSError, BadZipFile, ValueError) as exc:
            parser.exit(1, f"{parser.prog}: {path}: {exc}\n")
    archives.sort(key=lambda archive: (archive["filename"], archive["sha256"]))
    print(json.dumps({"archives": archives}, indent=2))


if __name__ == "__main__":
    main()
