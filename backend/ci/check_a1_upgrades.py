"""Compare A1 pip reports using the declarations appended by this change."""

import json
import re
import sys
from pathlib import Path

from pip._vendor.packaging.version import Version


PACKAGE_NAME = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9._-]*[a-zA-Z0-9])?")
INDEXES = ("cpu", "pypi")


def canonical_name(name):
    if not PACKAGE_NAME.fullmatch(name):
        raise ValueError(f"invalid package name {name!r}")
    return re.sub(r"[-_.]+", "-", name).lower()


def read_declarations(path):
    entries = []
    seen = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            parts = line.split()
            if len(parts) != 3:
                raise ValueError("expected package, exact old version, exact new version")
            package, old, new = parts
            package = canonical_name(package)
            if Version(old) == Version(new):
                raise ValueError("old and new versions must differ")
            entry = (package, old, new)
            if entry in seen:
                raise ValueError(f"duplicate declaration for {package} {old} -> {new}")
        except ValueError as error:
            raise ValueError(f"{path}:{number}: {error}") from error
        seen.add(entry)
        entries.append(entry)
    return entries


def new_declarations(base_path, head_path):
    historical = read_declarations(base_path)
    current = read_declarations(head_path)
    if current[:len(historical)] != historical:
        raise ValueError("historical declarations must stay in order and cannot be changed or removed")
    upgrades = {}
    for package, old, new in current[len(historical):]:
        if package in upgrades:
            raise ValueError(f"duplicate new declaration for {package}")
        upgrades[package] = (old, new)
    return upgrades


def read_report(path):
    packages = {}
    for item in json.loads(path.read_text(encoding="utf-8"))["install"]:
        metadata = item["metadata"]
        package = canonical_name(metadata["name"])
        if package in packages:
            raise ValueError(f"{path}: duplicate resolved package {package}")
        packages[package] = metadata["version"]
    return packages


def compare_reports(root, base, base_declarations, head_declarations):
    result = {"base": base}
    errors = []
    try:
        upgrades = new_declarations(base_declarations, head_declarations)
    except ValueError as error:
        errors.append(str(error))
        upgrades = {}

    used = set()
    for index in INDEXES:
        before = read_report(root / f"base-{index}.json")
        after = read_report(root / f"head-{index}.json")
        only_base = sorted(f"{name}=={version}" for name, version in before.items()
                           if after.get(name) != version)
        only_head = sorted(f"{name}=={version}" for name, version in after.items()
                           if before.get(name) != version)
        result[index] = {
            "base_count": len(before), "head_count": len(after),
            "identical": before == after, "only_base": only_base, "only_head": only_head,
        }
        for package in sorted(before.keys() | after.keys()):
            old, new = before.get(package), after.get(package)
            if old == new:
                continue
            if old is None:
                errors.append(f"{index}: added package {package}=={new}")
            elif new is None:
                errors.append(f"{index}: removed package {package}=={old}")
            elif upgrades.get(package) == (old, new):
                used.add(package)
            else:
                errors.append(f"{index}: no exact declaration for {package} {old} -> {new}")

    for package in sorted(upgrades.keys() - used):
        old, new = upgrades[package]
        errors.append(f"unused declaration for {package} {old} -> {new}")
    result["identical"] = all(result[index]["identical"] for index in INDEXES)
    result["accepted"] = not errors
    result["errors"] = errors
    return result


def main():
    root, base, base_declarations, head_declarations = sys.argv[1:]
    root = Path(root)
    result = compare_reports(root, base, Path(base_declarations), Path(head_declarations))
    output = json.dumps(result, indent=2)
    print(output)
    (root / "a1.json").write_text(output, encoding="utf-8")
    return 0 if result["accepted"] else 1


if __name__ == "__main__":
    sys.exit(main())
