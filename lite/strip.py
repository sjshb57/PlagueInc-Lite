"""Build and check a local DEX-only preview. Never modify or publish the input APK."""

import json
import os
import subprocess
import tempfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from lite.analysis.abi import incompatible
from lite.analysis.dex import Index
from lite.archives import dex_names, write_dex
from lite.game.checks import check_host
from lite.game.rules import rewrite
from lite.game.targets import GAME, is_game, is_r, pending
from lite.inputs import MIN_API, modules, sha256
from lite.verify import assess


def run(tool, cp, *args):
    subprocess.run(
        [
            "java",
            "-Xmx1800m",
            "-Dfile.encoding=UTF-8",
            "-cp",
            cp,
            f"com.android.tools.smali.{tool}.Main",
            *args,
        ],
        check=True,
    )


def disassemble(apk, src, wanted, tmp, cp):
    groups = defaultdict(list)
    for t in sorted(wanted):
        groups[src.locations[t]].append(t)
    folder = tmp / "source"
    with zipfile.ZipFile(apk) as z:
        for name, types in sorted(groups.items()):
            dex = tmp / name
            dex.write_bytes(z.read(name))
            run(
                "baksmali",
                cp,
                "d",
                "-l",
                "--classes",
                ",".join(types),
                "-o",
                folder,
                dex,
            )
            dex.unlink()
    return folder


def patch(folder, wanted, counts):
    seen, kept = set(), set()
    for path in sorted(folder.rglob("*.smali")):
        source = path.read_text(encoding="utf8")
        t = source.splitlines()[0].split()[-1]
        if t not in wanted or t in seen:
            raise ValueError("Unexpected class " + t)
        seen.add(t)
        try:
            output = rewrite(t, source, counts) if t.startswith(GAME) else source
        except (IndexError, ValueError, KeyError, StopIteration) as e:
            raise ValueError(f"Cannot safely adapt {t}: {e}") from e
        if output is None:
            path.unlink()
            counts["removed_classes"] += 1
            continue
        if output != source:
            path.write_text(output, encoding="utf8")
            counts["changed_classes"] += 1
        kept.add(t)
    if wanted != seen:
        raise ValueError(f"Disassembly incomplete: {sorted(wanted - seen)[:3]}")
    return kept


def combine(candidate, dex, result):
    with zipfile.ZipFile(candidate) as z, zipfile.ZipFile(result, "w") as out:
        write_dex(out, "classes.dex", dex)
        for i, name in enumerate(dex_names(z), start=2):
            write_dex(out, f"classes{i}.dex", z.read(name))


def build(apk, candidate, out, src, lib, api):
    report, extra = assess(apk, src, lib, api, full=True)
    if incompatible(report, extra) or src.modes or lib.modes:
        raise ValueError(
            "Incompatible input. Run python -m lite verify with --extended for details"
        )
    resources = {t for t in lib.targets | src.targets if is_r(t) and t in src.classes}
    wanted = {t for t in src.classes if t.startswith(GAME)} | resources
    counts = Counter()
    cp = os.pathsep.join(map(str, modules("tools.lock")))
    result = out / "lite.zip"
    report_path = out / "lite.json"
    with tempfile.TemporaryDirectory(dir=out) as d:
        tmp = Path(d)
        folder = disassemble(apk, src, wanted, tmp, cp)
        kept = patch(folder, wanted, counts)
        dex = tmp / "classes.dex"
        run("smali", cp, "a", "-j", "1", "--api", str(MIN_API), "-o", dex, folder)
        data = dex.read_bytes()
        host = Index()
        host.read(data, True, dex.name, all_code=True)
        counts["jni_declarations"] = check_host(src, host, lib, api, kept)
        counts["pending_game_calls"] = len(host.pending_calls)
        counts["pending_game_types"] = sum(pending(t) for t in host.type_ids)
        combine(candidate, data, result)
        final = Index().load(result)
        if final.classes.keys() != kept | lib.classes.keys() or any(
            pending(t) for t in final.type_ids
        ):
            raise ValueError("Unexpected output types")
        with zipfile.ZipFile(result) as z:
            counts.update(
                game_classes=sum(is_game(t) for t in kept),
                extra_resource_classes=sum(not is_game(t) for t in kept),
                total_classes=len(final.classes),
                host_bytes=len(data),
                dex_files=len(z.infolist()),
                dex_bytes=sum(i.file_size for i in z.infolist()),
                zip_bytes=result.stat().st_size,
            )
        summary = dict(
            counts,
            source_sha256=sha256(apk),
            candidate_sha256=sha256(candidate),
            output_sha256=sha256(result),
            reference_checks=extra["linked"],
            entry_points=extra["entry_points"],
            pending_manifest=report["pending_manifest"],
            absent_aar_components=report["absent_aar_components"],
            unresolved_platform=report["platform_groups"],
            unresolved_library_members=report["unresolved_members"],
        )
    report_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf8")
    print(json.dumps(counts, indent=2))
