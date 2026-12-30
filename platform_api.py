"""Index Android SDK class declarations. No loading or execution of app bytecode."""

import struct
import zipfile
from io import BytesIO

from dexscan import Class
from inputs import sdk


def platform():
    with zipfile.ZipFile(sdk()) as z:
        jar = BytesIO(z.read("android-12/android.jar"))
    with zipfile.ZipFile(jar) as z:
        return dict(parse(z.read(p)) for p in z.namelist() if p.endswith(".class"))


def parse(b):
    def h(p):
        return struct.unpack_from(">H", b, p)[0]

    def u(p):
        return struct.unpack_from(">I", b, p)[0]

    cp = [None] * h(8)
    i = 1
    p = 10
    while i < len(cp):
        tag = b[p]
        p += 1
        if tag == 1:
            size = h(p)
            p += 2
            cp[i] = b[p : p + size].decode("utf8", "replace")
            p += size
        elif tag in (7, 8, 16, 19, 20):
            cp[i] = h(p)
            p += 2
        elif tag in (3, 4, 9, 10, 11, 12, 17, 18):
            p += 4
        elif tag in (5, 6):
            p += 8
            i += 1
        elif tag == 15:
            p += 3
        else:
            raise ValueError("Bad class file constant type " + str(tag))
        i += 1

    def name(idx):
        return "L" + cp[cp[idx]] + ";" if idx else ""

    key = name(h(p + 2))
    c = Class(
        h(p), name(h(p + 4)), tuple(name(h(p + 8 + 2 * i)) for i in range(h(p + 6)))
    )
    p += 8 + 2 * len(c.interfaces)
    for target in (c.fields, c.methods):
        n = h(p)
        p += 2
        for _ in range(n):
            target[cp[h(p + 2)], cp[h(p + 4)]] = h(p)
            attr = h(p + 6)
            p += 8
            for __ in range(attr):
                p += 6 + u(p + 2)
    return key, c
