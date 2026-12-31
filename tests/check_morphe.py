"""Compile the integrated entry point and exercise its rules without a game APK."""

import os
import subprocess
import tempfile
from pathlib import Path

from lite.morphe import LITE, compile_tools


def main():
    with tempfile.TemporaryDirectory() as folder:
        test = Path(__file__).with_name("RulesTest.kt")
        compiled, jars = compile_tools(Path(folder), LITE, extra=[test])
        cp = os.pathsep.join(map(str, [compiled, *jars]))
        subprocess.run(["java", "-cp", cp, "RulesTestKt"], check=True)


if __name__ == "__main__":
    main()
