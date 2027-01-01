"""Build and verify the game and dependency DEX files."""

import json
import os
import re
import subprocess
import tempfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from lite import __version__
from lite.analysis.abi import incompatible
from lite.analysis.dex import Index
from lite.archives import dex_names, write_dex
from lite.game.checks import check_host
from lite.game.network import popup_listeners
from lite.game.rules import rewrite
from lite.game.targets import GAME, HELPERS, HOST, is_game, is_r, pending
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


def unused_constants(src, lib):
    # AndroidX can look up R.id fields by name.
    used = {(t, name) for t, name, _, _ in src.used_fields | lib.used_fields}
    unused = defaultdict(set)
    for t, name in src.static_ints.keys() - used:
        if t.startswith(GAME + "R$") and t != GAME + "R$id;":
            unused[t].add(name)
    return unused


def trim_constants(text, names):
    return re.sub(
        r"(?m)^\.field public static (?:final )?(\S+):I(?: = [^\n]*)?$",
        lambda m: "" if m[1] in names else m[0],
        text,
    )


def patch(folder, wanted, counts, unused):
    seen, kept = set(), set()
    for path in sorted(folder.rglob("*.smali")):
        source = path.read_text(encoding="utf8")
        t = source.splitlines()[0].split()[-1]
        if t not in wanted or t in seen:
            raise ValueError("Unexpected class " + t)
        seen.add(t)
        try:
            if t in unused:
                output = trim_constants(source, unused[t])
            else:
                output = rewrite(t, source, counts) if t.startswith(HOST) else source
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


def combine(candidate, dex, result, cp):
    paths = [dex]
    with zipfile.ZipFile(candidate) as z:
        for i, name in enumerate(dex_names(z), start=2):
            path = dex.with_name(f"classes{i}.dex")
            path.write_bytes(z.read(name))
            paths.append(path)
    cleaner = Path(__file__).with_name("StripLines.java")
    subprocess.run(["java", "-Xmx1800m", "-cp", cp, cleaner, *paths], check=True)
    with zipfile.ZipFile(result, "w") as out:
        for path in paths:
            write_dex(out, path.name, path.read_bytes())


def build(apk, candidate, out, src, lib, api):
    report, extra = assess(apk, src, lib, api, full=True)
    if incompatible(report, extra) or src.modes or lib.modes:
        raise ValueError(
            "Incompatible input. Run python -m lite verify with --extended for details"
        )
    versions = report["dependency_versions"]
    print(f"Read {len(versions['detected'])} dependency versions from APK")
    for coordinate, pair in versions["differences"].items():
        print(
            f"{coordinate}: APK {pair['apk']}, using verified version {pair['locked']}"
        )
    resources = {t for t in lib.targets | src.targets if is_r(t) and t in src.classes}
    helpers = (src.targets & HELPERS & src.classes.keys()) - lib.classes.keys()
    host_types = {t for t in src.classes if t.startswith(HOST)}
    game = {t for t in host_types if is_game(t)} - popup_listeners(src)
    wanted = game | resources | helpers
    counts = Counter()
    cp = os.pathsep.join(map(str, modules("tools.lock")))
    result = out / "lite.zip"
    report_path = out / "lite.json"
    with tempfile.TemporaryDirectory(dir=out) as d:
        tmp = Path(d)
        folder = disassemble(apk, src, wanted, tmp, cp)
        unused = unused_constants(src, lib)
        counts["unused_resource_constants"] = sum(map(len, unused.values()))
        counts["removed_classes"] = len(host_types - game)
        kept = patch(folder, wanted, counts, unused)
        dex = tmp / "classes.dex"
        run("smali", cp, "a", "-j", "1", "--api", str(MIN_API), "-o", dex, folder)
        combine(candidate, dex, result, cp)
        data = dex.read_bytes()
        host = Index()
        host.read(data, True, dex.name, all_code=True)
        counts["jni_declarations"] = check_host(src, host, lib, api, kept, unused)
        counts["pending_game_calls"] = len(host.pending_calls)
        counts["pending_game_types"] = sum(pending(t) for t in host.type_ids)
        final = Index().load(result)
        if final.classes != host.classes | lib.classes or any(
            pending(t) for t in final.type_ids
        ):
            raise ValueError("Unexpected output types")
        with zipfile.ZipFile(result) as z:
            counts.update(
                game_classes=sum(is_game(t) for t in kept),
                extra_resource_classes=sum(not is_game(t) and is_r(t) for t in kept),
                compiler_helpers=len(helpers),
                total_classes=len(final.classes),
                host_bytes=len(data),
                dex_files=len(z.infolist()),
                dex_bytes=sum(i.file_size for i in z.infolist()),
                zip_bytes=result.stat().st_size,
            )
        summary = dict(
            counts,
            lite_version=__version__,
            source_sha256=sha256(apk),
            candidate_sha256=sha256(candidate),
            output_sha256=sha256(result),
            dependency_versions=versions,
            reference_checks=extra["linked"],
            entry_points=extra["entry_points"],
            pending_manifest=report["pending_manifest"],
            absent_aar_components=report["absent_aar_components"],
            unresolved_platform=report["platform_groups"],
            unresolved_library_members=report["unresolved_members"],
        )
    report_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf8")
    print(json.dumps(counts, indent=2))
