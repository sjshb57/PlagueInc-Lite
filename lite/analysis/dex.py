"""Read DEX 035 and 037-040 in APK/zip. Collect cross-module ABI, without modifying input."""

import re
import struct
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from lite.archives import dex_names
from lite.game.targets import MAIN, is_game, is_r, pending

from .instructions import instructions, styleable_arrays


def obj(t):
    t = t.lstrip("[")
    return t if t.startswith("L") else ""


def types(sig):
    return re.findall(r"L[^;]+;", sig)


@dataclass
class Class:
    flags: int
    parent: str
    interfaces: tuple
    methods: dict = field(default_factory=dict)
    fields: dict = field(default_factory=dict)


class Index:
    def __init__(self):
        self.classes = {}
        self.locations = {}
        self.targets = set()
        self.calls = set()
        self.pending_calls = set()
        self.host_calls = Counter()
        self.used_fields = set()
        self.type_ids = set()
        self.static_ints = {}
        self.arrays = {}
        self.modes = set()

    def load(self, path, source=False):
        with zipfile.ZipFile(path) as z:
            names = dex_names(z)
            try:
                for name in names:
                    self.read(z.read(name), source, name)
            except (ValueError, IndexError, struct.error) as exc:
                raise ValueError(f"{path} ({name}): {exc}") from exc
        return self

    @classmethod
    def game(cls, apk):
        index = cls().load(apk, source=True)
        if MAIN not in index.classes:
            raise ValueError("Expected Plague Inc. game classes")
        return index

    def read(self, b, source, filename, *, all_code=False):
        if b[:4] != b"dex\n" or b[4:7] not in (b"035", b"037", b"038", b"039", b"040"):
            raise ValueError(f"Unsupported DEX version in {filename}")
        if (
            len(b) < 112
            or b[7] != 0
            or struct.unpack_from("<III", b, 32) != (len(b), 112, 0x12345678)
        ):
            raise ValueError(f"Invalid DEX header in {filename}")

        def u(p):
            return struct.unpack_from("<I", b, p)[0]

        def h(p):
            return struct.unpack_from("<H", b, p)[0]

        def leb(p, signed=False):
            value = 0
            for shift in range(0, 35, 7):
                byte = b[p]
                p += 1
                value |= (byte & 127) << shift
                if byte < 128:
                    if signed and byte & 64:
                        value -= 1 << (shift + 7)
                    return value, p
            raise ValueError("Invalid LEB128")

        def string(p):
            _, p = leb(p)
            return b[p : b.index(0, p)].decode("utf8", "replace")

        strings = [string(u(p)) for p in range(u(60), u(60) + 4 * u(56), 4)]
        ts = [strings[u(p)] for p in range(u(68), u(68) + 4 * u(64), 4)]
        self.type_ids.update(t for t in map(obj, ts) if t)

        def typelist(p):
            return tuple(ts[h(p + 4 + i * 2)] for i in range(u(p))) if p else ()

        protos = [
            "(" + "".join(typelist(u(p + 8))) + ")" + ts[u(p + 4)]
            for p in range(u(76), u(76) + 12 * u(72), 12)
        ]
        fields = [
            (ts[h(p)], strings[u(p + 4)], ts[h(p + 2)])
            for p in range(u(84), u(84) + u(80) * 8, 8)
        ]
        methods = [
            (ts[h(p)], strings[u(p + 4)], protos[h(p + 2)])
            for p in range(u(92), u(92) + u(88) * 8, 8)
        ]
        targets = self.targets
        for p in range(u(100), u(100) + u(96) * 32, 32):
            ix, flags, pi, it, _, _, data, values = struct.unpack_from("<8I", b, p)
            name = ts[ix]
            if name in self.classes:
                raise ValueError("Duplicate class " + name)
            item = Class(flags, ts[pi] if pi != 0xFFFFFFFF else "", typelist(it))
            self.classes[name] = item
            self.locations[name] = filename
            scan = all_code or not source or is_game(name)
            if scan:
                targets.add(item.parent)
                targets.update(item.interfaces)
            if not data:
                continue
            counts = []
            for _ in range(4):
                count, data = leb(data)
                counts.append(count)
            # R classes in this sample use static integer constants and int[] initializers.
            static = []
            if source and is_r(name) and values:
                n, pos = leb(values)
                for _ in range(n):
                    tag = b[pos]
                    pos += 1
                    kind = tag & 31
                    size = (tag >> 5) + 1
                    if kind in (28, 29):
                        raise ValueError("Composite R constant not supported")
                    if kind in (30, 31):
                        size = 0
                    static.append(
                        int.from_bytes(b[pos : pos + size], "little", signed=True)
                        if kind == 4
                        else None
                    )
                    pos += size
            for group, count in enumerate(counts):
                idx = 0
                for ordinal in range(count):
                    step, data = leb(data)
                    idx += step
                    access, data = leb(data)
                    if group < 2:
                        _, member, sig = fields[idx]
                        item.fields[member, sig] = access
                        if source and is_r(name) and group == 0 and sig == "I":
                            self.static_ints[name, member] = (
                                static[ordinal] if ordinal < len(static) else 0
                            )
                        if scan:
                            targets.add(obj(sig))
                        continue
                    _, member, sig = methods[idx]
                    item.methods[member, sig] = access
                    code, data = leb(data)
                    if (
                        source
                        and name.endswith("/R$styleable;")
                        and member == "<clinit>"
                        and code
                    ):
                        words = struct.unpack_from(f"<{u(code + 12)}H", b, code + 16)
                        self.arrays.update(styleable_arrays(words, fields, name))
                    if not scan:
                        continue
                    targets.update(types(sig))
                    if not code:
                        continue
                    size = u(code + 12)
                    start = code + 16
                    if h(code + 6):
                        off = start + 2 * (size + size % 2) + h(code + 6) * 8
                        amount, off = leb(off)
                        for _ in range(amount):
                            n, off = leb(off, True)
                            for _ in range(abs(n)):
                                k, off = leb(off)
                                _, off = leb(off)
                                targets.add(ts[k])
                            if n <= 0:
                                _, off = leb(off)
                    insns = struct.unpack_from(f"<{size}H", b, start)
                    for k, op in instructions(insns):
                        if 0x6E <= op <= 0x72 or 0x74 <= op <= 0x78:
                            target, fn, desc = methods[insns[k + 1]]
                            targets.add(obj(target))
                            targets.update(types(desc))
                            mode = op - 0x6E if op < 0x74 else op - 0x74
                            key = (target, fn, desc, mode)
                            self.calls.add(key)
                            if source:
                                self.host_calls[(name, member, sig, *key)] += 1
                            if source and pending(target):
                                self.pending_calls.add((name, member, sig, *key))
                        elif 0x52 <= op <= 0x6D:
                            target, fn, desc = fields[insns[k + 1]]
                            targets.add(target)
                            targets.add(obj(desc))
                            self.used_fields.add((target, fn, desc, op >= 0x60))
                        elif op in {0x1C, 0x1F, 0x20, 0x22, 0x23, 0x24, 0x25}:
                            targets.add(obj(ts[insns[k + 1]]))
                        elif op in (0xFA, 0xFB, 0xFC, 0xFD, 0xFE, 0xFF):
                            self.modes.add(op)
        targets.discard("")
