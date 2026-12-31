"""Compile the integrated entry point and exercise its rules without a game APK."""

import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from lite.inputs import modules
from lite.morphe import LITE, compile_tools
from lite.strip import combine, run


def check_lines(tmp):
    cp = os.pathsep.join(map(str, modules("tools.lock")))
    source = tmp / "Example.smali"
    source.write_text(
        ".class public LExample;\n.super Ljava/lang/Object;\n"
        ".method public static run()V\n    .locals 0\n    .line 17\n"
        "    return-void\n.end method\n"
    )
    dex = tmp / "classes.dex"
    run("smali", cp, "a", "-o", dex, source)
    with zipfile.ZipFile(tmp / "dep.zip", "w") as z:
        z.write(dex, "classes.dex")
    combine(tmp / "dep.zip", dex, tmp / "lite.zip", cp)
    with zipfile.ZipFile(tmp / "lite.zip") as z:
        for name in ("classes.dex", "classes2.dex"):
            path = tmp / name
            path.write_bytes(z.read(name))
            folder = tmp / path.stem
            run("baksmali", cp, "d", "-o", folder, path)
            text = (folder / "Example.smali").read_text()
            if ".line " in text or "return-void" not in text:
                raise ValueError("Unexpected debug line or missing method in " + name)
    print("Game and dependency line cleanup passed")


def main():
    with tempfile.TemporaryDirectory() as folder:
        check_lines(Path(folder))
        test = Path(__file__).with_name("RulesTest.kt")
        compiled, jars = compile_tools(Path(folder), LITE, extra=[test])
        cp = os.pathsep.join(map(str, [compiled, *jars]))
        subprocess.run(["java", "-cp", cp, "RulesTestKt"], check=True)


if __name__ == "__main__":
    main()
