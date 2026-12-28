"""Build a CycloneDX component inventory from pip-audit evidence."""

import argparse
import json
from pathlib import Path

from cyclonedx.model.bom import Bom
from cyclonedx.model.component import Component
from cyclonedx.output.json import JsonV1Dot6
from packageurl import PackageURL


def build_sbom(report):
    dependencies = report.get("dependencies")

    if not isinstance(dependencies, list) or not dependencies:
        raise ValueError("Missing dependency inventory")

    bom = Bom()
    seen = set()

    for item in dependencies:
        name = item.get("name")
        version = item.get("version")

        if item.get("skip_reason") or not name or not version:
            raise ValueError("Incomplete dependency evidence")

        purl = PackageURL(
            type="pypi",
            name=name,
            version=version,
        )
        identity = purl.to_string()

        if identity in seen:
            raise ValueError("Duplicate dependency identity")

        seen.add(identity)
        bom.components.add(
            Component(
                name=name,
                version=version,
                purl=purl,
                bom_ref=identity,
            )
        )

    return JsonV1Dot6(bom).output_as_string()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    report = json.loads(args.audit.read_text(encoding="utf-8"))
    result = build_sbom(report)
    args.output.write_text(result, encoding="utf-8")

    print("PASS: CycloneDX component inventory generated")


if __name__ == "__main__":
    main()
