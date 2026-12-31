"""Read DEX 035..040 in APK/zip. Collect cross-module ABI, without modifying input."""

import re
import struct
import zipfile
from collections import Counter
from dataclasses import dataclass, field

GAME = "Lcom/miniclip/plagueinc/"
REMOVED = {
    "AdController",
    "VideoAdController",
    "CmpController",
    "Analytics",
    "CrashReporting",
}
SEPARATE = (
    "Lcom/applovin/",
    "Lcom/safedk/",
    "Lio/sentry/",
    "Lcom/google/android/ump/",
    "Lcom/bytedance/",
    "Lcom/bykv/",
    "Lcom/pgl/",
    "Lcom/apm/insight/",
    "Lcom/digitalturbine/",
    "Lcom/google/android/gms/internal/ads/",
    "Lcom/google/android/gms/internal/consent_sdk/",
    "Lcom/google/android/gms/ads_identifier/",
    "Lcom/google/android/gms/measurement/",
    "Lcom/google/android/gms/internal/measurement/",
    "Lcom/mbridge/",
    "Lcom/inmobi/",
    "Lcom/unity3d/",
    "Lcom/chartboost/",
    "Lcom/fyber/",
    "Lcom/vungle/",
    "Lcom/facebook/ads/",
    "Lcom/google/android/gms/ads/",
    "Lcom/iab/omid/",
    "Lcom/tiktok/",
    "Lcom/google/firebase/analytics/",
    "Lcom/google/firebase/crashlytics/",
)


def is_game(t):
    return (
        t.startswith(GAME) and t[len(GAME) :].split("$")[0].rstrip(";") not in REMOVED
    )


def pending(t):
    return t.startswith(SEPARATE) or (t.startswith(GAME) and not is_game(t))


def is_r(t):
    return "/R$" in t or t.endswith("/R;")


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
            files = [n for n in z.namelist() if re.fullmatch(r"classes[0-9]*\.dex", n)]
            if not files:
                raise ValueError("No DEX files")
            for n in files:
                self.read(z.read(n), source, n)
        return self

    def read(self, b, source, filename, *, all_code=False):
        if b[:4] != b"dex\n" or b[4:7] not in (b"035", b"037", b"038", b"039", b"040"):
            raise ValueError("Unsupported DEX version")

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
        self.type_ids.update(obj(t) for t in ts if obj(t))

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
        E = self.targets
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
                E.add(item.parent)
                E.update(item.interfaces)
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
                            E.add(obj(sig))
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
                    E.update(types(sig))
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
                                E.add(ts[k])
                            if n <= 0:
                                _, off = leb(off)
                    insns = struct.unpack_from(f"<{size}H", b, start)
                    k = 0
                    while k < size:
                        word = insns[k]
                        op = word & 255
                        width = WIDTHS[op]
                        if word == 0x100:
                            width = 4 + insns[k + 1] * 2
                        elif word == 0x200:
                            width = 2 + insns[k + 1] * 4
                        elif word == 0x300:
                            width = (
                                4
                                + (
                                    insns[k + 1] * (insns[k + 2] + (insns[k + 3] << 16))
                                    + 1
                                )
                                // 2
                            )
                        elif 0x6E <= op <= 0x72 or 0x74 <= op <= 0x78:
                            target, fn, desc = methods[insns[k + 1]]
                            E.add(obj(target))
                            E.update(types(desc))
                            mode = op - 0x6E if op < 0x74 else op - 0x74
                            key = (target, fn, desc, mode)
                            self.calls.add(key)
                            if source:
                                self.host_calls[name, member, sig, *key] += 1
                            if source and pending(target):
                                self.pending_calls.add((name, member, sig, *key))
                        elif 0x52 <= op <= 0x6D:
                            target, fn, desc = fields[insns[k + 1]]
                            E.add(target)
                            E.add(obj(desc))
                            self.used_fields.add((target, fn, desc, op >= 0x60))
                        elif op in {0x1C, 0x1F, 0x20, 0x22, 0x23, 0x24, 0x25}:
                            E.add(obj(ts[insns[k + 1]]))
                        elif op in (0xFA, 0xFB, 0xFC, 0xFD, 0xFE, 0xFF):
                            self.modes.add(op)
                        if not width:
                            raise ValueError(f"Unknown opcode {op:x} in {filename}")
                        k += width
                    if k != size:
                        raise ValueError("Instruction length mismatch in " + name)
        E.discard("")


def width(op):
    if (
        op in (0, 1, 4, 7, 0x1D, 0x1E, 0x21, 0x27, 0x28)
        or 0x0A <= op <= 0x12
        or 0x7B <= op <= 0x8F
        or 0xB0 <= op <= 0xCF
    ):
        return 1
    if (
        op
        in (
            2,
            5,
            8,
            0x13,
            0x15,
            0x16,
            0x19,
            0x1A,
            0x1C,
            0x1F,
            0x20,
            0x22,
            0x23,
            0x29,
            0xFE,
            0xFF,
        )
        or 0x2D <= op <= 0x3D
        or 0x44 <= op <= 0x6D
        or 0x90 <= op <= 0xAF
        or 0xD0 <= op <= 0xE2
    ):
        return 2
    if (
        op
        in (3, 6, 9, 0x14, 0x17, 0x1B, 0x24, 0x25, 0x26, 0x2A, 0x2B, 0x2C, 0xFC, 0xFD)
        or 0x6E <= op <= 0x72
        or 0x74 <= op <= 0x78
    ):
        return 3
    if op == 0x18:
        return 5
    if op in (0xFA, 0xFB):
        return 4
    return 0


WIDTHS = tuple(map(width, range(256)))


def styleable_arrays(words, fields, owner):
    """Read straight-line R$styleable initializers. Leave unsupported forms unresolved."""
    registers = {}
    pending = None
    result = {}
    k = 0

    def u32(p):
        return words[p] | words[p + 1] << 16

    while k < len(words):
        op, reg = words[k] & 255, words[k] >> 8
        a, b = reg & 15, reg >> 4
        if op == 0x0E:
            return result
        if op == 0x12:
            registers[a] = b if b < 8 else b - 16
        elif op == 0x13:
            val = words[k + 1]
            registers[reg] = val if val < 0x8000 else val - 0x10000
        elif op == 0x14:
            registers[reg] = u32(k + 1)
        elif op == 0x15:
            registers[reg] = words[k + 1] << 16
        elif op == 0x23:
            registers[a] = () if registers.get(b) == 0 else None
        elif op == 0x24:
            packed = words[k + 2] | a << 16
            pending = tuple(registers.get((packed >> (4 * i)) & 15) for i in range(b))
        elif op == 0x0C:
            registers[reg] = pending
            pending = None
        elif op == 0x26:
            p = k + u32(k + 1)
            if words[p : p + 2] != (0x300, 4):
                return {}
            size = u32(p + 2)
            if p + 4 + size * 2 > len(words):
                raise ValueError("Truncated styleable array")
            registers[reg] = tuple(u32(p + 4 + i * 2) for i in range(size))
        elif op == 0x69:
            target, name, sig = fields[words[k + 1]]
            values = registers.get(reg)
            if (
                target == owner
                and sig == "[I"
                and isinstance(values, tuple)
                and all(isinstance(i, int) for i in values)
            ):
                result[owner, name] = values
        else:
            return {}
        k += WIDTHS[op]
    return {}
