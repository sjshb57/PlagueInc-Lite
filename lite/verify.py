"""Run the same dependency checks used by the builder, with optional diagnostics."""

import json
import zipfile
from collections import Counter

from lite.analysis.abi import ABI_KEYS, collect, incompatible
from lite.analysis.crosscheck import extended
from lite.analysis.dex import Index
from lite.analysis.platform import platform
from lite.analysis.versions import dependency_versions
from lite.archives import dex_names
from lite.game.targets import is_game
from lite.inputs import CONFIG, sha256


def assess(apk, src, lib, api, *, full):
    report = collect(src, lib, api)
    report["dependency_versions"] = dependency_versions(apk)
    extra = extended(apk, src, lib, report) if full else None
    return report, extra


def verify(apk, candidate, out, *, full, strict):
    src = Index.game(apk)
    lib = Index().load(candidate)
    report, extra = assess(apk, src, lib, platform(), full=full)
    summary = {}
    for key in ABI_KEYS:
        summary[key] = dict(Counter(i[0] for i in report[key]))
    for k in [
        "remaining_sdk_edges",
        "pending_calls",
        "unexpected_game_refs",
        "unresolved_candidate_types",
        "sdk_residue",
        "unexpected_definitions",
        "unresolved_members",
    ]:
        summary[k] = len(report[k])
    with zipfile.ZipFile(candidate) as z:
        dex_bytes = sum(z.getinfo(name).file_size for name in dex_names(z))
    summary.update(
        version_differences=report["dependency_versions"]["differences"],
        game_classes=sum(is_game(x) for x in src.classes),
        candidate_classes=len(lib.classes),
        source_classes=len(src.classes),
        source_extended_opcodes=sorted(src.modes),
        candidate_extended_opcodes=sorted(lib.modes),
        resource_owners=len({v[1] for v in report["resource_fields"]}),
        candidate_uncompressed_dex_bytes=dex_bytes,
    )
    for key, path in [
        ("source", apk),
        ("candidate", candidate),
        ("lock", CONFIG / "modules.lock"),
        ("classpath", CONFIG / "classpath.lock"),
    ]:
        summary[key + "_sha256"] = sha256(path)
    if full:
        summary["extended"] = extra
    for k, data in [("summary", summary), ("details", report)]:
        (out / (k + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    print(json.dumps(summary, indent=2))
    if incompatible(report, extra):
        return 1
    if strict and (
        report["unresolved_candidate_types"]
        or report["unresolved_members"]
        or src.modes
        or lib.modes
        or report["remaining_sdk_edges"]
        or report.get("pending_manifest")
        or report.get("absent_aar_components")
    ):
        return 2
    return 0
