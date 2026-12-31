"""Build and check a local DEX-only preview. Never modify or publish the input APK."""

import argparse
import json
import os
import re
import subprocess
import tempfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from crosscheck import extended
from dexscan import GAME, SEPARATE, Index, is_game, is_r, pending
from game_rules import MAIN, TELEMETRY, rewrite
from inputs import CACHE, ROOT, modules, sha256
from platform_api import platform
from verify import collect, incompatible, resolve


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


def native_methods(index):
    return {
        (t, m, s, f)
        for t, c in index.classes.items()
        if t.startswith(GAME)
        for (m, s), f in c.methods.items()
        if f & 0x100
    }


def verify_calls(before, after):
    protected = tuple(
        GAME + t
        for t in ("jni/", "AgeGate", "PurchaseManager", "Snapshots", "SocialService")
    )
    # These queries only decide which ad action or label is displayed.
    ad_ui = {
        ("setHudVisibility", "World", "isCureModeActive"),
        ("showRewardAd", "Genes", "getGeneState"),
    }
    redirects = Counter()
    for site, count in (before - after).items():
        owner, method, _, t, m, sig, _ = site
        if m.startswith("safedk_") and "_startActivity" in m:
            (target,) = (
                s[3:]
                for s in before
                if s[:3] == (t, m, sig) and s[4].startswith("startActivity")
            )
            redirects[site[:3] + target] += count
            continue
        if not t.startswith(protected) or (t + "->" + m + sig).startswith(TELEMETRY):
            continue
        if (method, t.split("/")[-1][:-1], m) in ad_ui:
            continue
        if (
            owner == GAME + "menu/LoadoutMenu$ThreeButton;"
            and t == GAME + "jni/GameSetup;"
            and m == "getOutbreakAdPopupButton1"
        ):
            continue
        raise ValueError(f"Lost game call: {site}")
    if redirects - (after - before):
        raise ValueError("An activity launch was not restored at its original caller")


def check_host(src, host, lib, api, kept):
    if kept != host.classes.keys() or not host.classes.keys().isdisjoint(lib.classes):
        raise ValueError("Missing or duplicate classes after assembly")
    native = native_methods(src)
    if not native or native != native_methods(host):
        raise ValueError("JNI declarations changed")
    for t in kept:
        if is_r(t) and src.classes[t] != host.classes[t]:
            raise ValueError("Resource declaration changed: " + t)
    for before, after in [
        (src.static_ints, host.static_ints),
        (src.arrays, host.arrays),
    ]:
        if {k: v for k, v in before.items() if k[0] in kept} != after:
            raise ValueError("Linked resource values changed")
    residue = sorted(t for t in host.type_ids if pending(t))
    if residue or host.modes:
        raise ValueError(
            f"Remaining SDK types or unsupported opcodes: {residue} {host.modes}"
        )
    for t, m, s, _ in host.calls:
        if (t + "->" + m + s).startswith(TELEMETRY) or m.startswith("safedk_"):
            raise ValueError("Remaining reporting or SafeDK call: " + m)
    combined = api | lib.classes | host.classes
    unknown = host.targets - combined.keys()
    if unknown:
        raise ValueError("Unresolved host types: " + str(sorted(unknown)[:5]))
    for field, refs in [(False, host.calls), (True, host.used_fields)]:
        for t, m, s, mode in refs:
            if t not in host.classes and t != "Landroid/util/Log;":
                continue
            owner, flags = resolve(combined, t, m, s, field)
            if not owner or bool(flags & 8) != (mode if field else mode == 3):
                raise ValueError(f"Unresolved host member: {t}->{m}{s}")
    callback = ("sendAnalytics", "(Ljava/lang/String;Ljava/lang/String;I)V")
    if callback not in host.classes[MAIN].methods or host.classes[MAIN].methods[
        callback
    ] != src.classes[MAIN].methods.get(callback):
        raise ValueError("Missing native callback sendAnalytics")
    verify_calls(src.host_calls, host.host_calls)
    return len(native)


def combine(candidate, dex, result):
    with zipfile.ZipFile(candidate) as z, zipfile.ZipFile(result, "w") as out:
        out.writestr(
            zipfile.ZipInfo("classes.dex"), dex, compress_type=zipfile.ZIP_DEFLATED
        )
        inputs = {n for n in z.namelist() if re.fullmatch(r"classes[0-9]*\.dex", n)}
        for i in range(1, len(inputs) + 1):
            name = "classes.dex" if i == 1 else f"classes{i}.dex"
            out.writestr(
                zipfile.ZipInfo(f"classes{i + 1}.dex"),
                z.read(name),
                compress_type=zipfile.ZIP_DEFLATED,
            )


def build(apk, candidate):
    src = Index().load(apk, True)
    lib = Index().load(candidate)
    if (
        MAIN not in src.classes
        or not lib.classes
        or any(t.startswith(SEPARATE) for t in lib.type_ids)
    ):
        raise ValueError("Wrong game or unsuitable candidate")
    api = platform()
    report = collect(src, lib, api)
    extra = extended(apk, src, lib, report)
    if incompatible(report, extra) or src.modes or lib.modes:
        raise ValueError(
            "Incompatible input. Run verify.py with --extended for details"
        )
    resources = {t for t in lib.targets | src.targets if is_r(t) and t in src.classes}
    wanted = {t for t in src.classes if t.startswith(GAME)} | resources
    counts = Counter()
    cp = os.pathsep.join(map(str, modules(ROOT / "tools.lock")))
    output = CACHE / "lite.zip"
    report_path = CACHE / "lite.json"
    if {output.resolve(), report_path.resolve()} & {apk.resolve(), candidate.resolve()}:
        raise ValueError("Output must differ from inputs")
    with tempfile.TemporaryDirectory(dir=CACHE) as d:
        tmp = Path(d)
        folder = disassemble(apk, src, wanted, tmp, cp)
        kept = patch(folder, wanted, counts)
        dex = tmp / "classes.dex"
        run("smali", cp, "a", "-j", "1", "--api", "32", "-o", dex, folder)
        data = dex.read_bytes()
        host = Index()
        host.read(data, True, dex.name, all_code=True)
        counts["jni_declarations"] = check_host(src, host, lib, api, kept)
        counts["pending_game_calls"] = len(host.pending_calls)
        counts["pending_game_types"] = sum(pending(t) for t in host.type_ids)
        result = tmp / "lite.zip"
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
        result.replace(output)
    report_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf8")
    print(json.dumps(counts, indent=2))
    print(
        "Local DEX preview only. Manifest, native Sentry dependency and platform checks are still pending."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--candidate", type=Path, default=CACHE / "shrunk.zip")
    args = parser.parse_args()
    build(args.apk, args.candidate)
