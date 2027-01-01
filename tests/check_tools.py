"""Compile the APK tools and exercise their rules without a game APK."""

import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from lite.inputs import modules
from lite.preview import compile_tools
from lite.strip import combine, run


def check_lines(tmp):
    cp = os.pathsep.join(map(str, modules("tools.lock")))

    def compile_dex(name):
        source = tmp / f"{name}.smali"
        source.write_text(
            f".class public L{name};\n.super Ljava/lang/Object;\n"
            ".method public static run()V\n    .locals 0\n    .line 17\n"
            "    return-void\n.end method\n"
        )
        result = tmp / "classes.dex"
        run("smali", cp, "a", "-o", result, source)
        return result

    with zipfile.ZipFile(tmp / "dep.zip", "w") as z:
        z.write(compile_dex("Second"), "classes2.dex")
        z.write(compile_dex("First"), "classes.dex")
        z.writestr("assets/ignore.dex", b"ignored")
    combine(tmp / "dep.zip", compile_dex("Game"), tmp / "lite.zip", cp)
    with zipfile.ZipFile(tmp / "lite.zip") as z:
        if z.namelist() != ["classes.dex", "classes2.dex", "classes3.dex"]:
            raise ValueError("Unexpected DEX archive entries")
        for name, cls in zip(z.namelist(), ("Game", "First", "Second"), strict=True):
            path = tmp / name
            path.write_bytes(z.read(name))
            folder = tmp / path.stem
            run("baksmali", cp, "d", "-o", folder, path)
            text = (folder / f"{cls}.smali").read_text()
            if ".line " in text or "return-void" not in text:
                raise ValueError("Unexpected debug line or missing method in " + name)
    print("Game and dependency line cleanup passed")


def main():
    with tempfile.TemporaryDirectory() as folder:
        check_lines(Path(folder))
        test = Path(__file__).with_name("RulesTest.kt")
        cp = compile_tools(Path(folder), test)
        subprocess.run(["java", "-cp", cp, "RulesTestKt"], check=True)


if __name__ == "__main__":
    main()
