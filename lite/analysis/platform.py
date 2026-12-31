"""Index Android SDK class declarations. No loading or execution of app bytecode."""

import struct
import zipfile
from dataclasses import replace
from functools import cache
from io import BytesIO

from lite.analysis.dex import Class
from lite.game.targets import HELP_DESK
from lite.inputs import COMPILE_API, MIN_API, sdk_file


def platform():
    with zipfile.ZipFile(BytesIO(sdk_file(MIN_API))) as z:
        return dict(parse(z.read(p)) for p in z.namelist() if p.endswith(".class"))


@cache
def back_api():
    with zipfile.ZipFile(BytesIO(sdk_file(COMPILE_API))) as z:
        paths = (
            "android/app/Activity",
            "android/window/OnBackInvokedCallback",
            "android/window/OnBackInvokedDispatcher",
        )
        return dict(parse(z.read(path + ".class")) for path in paths)


def host_platform(src, api):
    # HelpDeskActivity registers the back callback only on API 33 and up.
    if HELP_DESK not in src.classes:
        return api
    newer = back_api()
    activity = "Landroid/app/Activity;"
    key = ("getOnBackInvokedDispatcher", "()Landroid/window/OnBackInvokedDispatcher;")
    methods = api[activity].methods | {key: newer[activity].methods[key]}
    return api | newer | {activity: replace(api[activity], methods=methods)}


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
