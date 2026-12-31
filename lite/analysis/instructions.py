"""DEX instruction widths, variable-size payloads and R array initializers."""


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


def instructions(words):
    """Yield (offset, opcode), skipping packed/sparse switch and array payloads."""
    k = 0
    end = len(words)
    while k < end:
        word = words[k]
        op = word & 255
        width = WIDTHS[op]
        if word in (0x100, 0x200, 0x300):
            if k + (4 if word == 0x300 else 2) > end:
                raise ValueError(f"Truncated payload at {k}")
            count = words[k + 1]
            if word == 0x100:
                width = 4 + count * 2
            elif word == 0x200:
                width = 2 + count * 4
            else:
                size = words[k + 2] | words[k + 3] << 16
                width = 4 + (count * size + 1) // 2
        elif not width or (not op and word):
            raise ValueError(f"Unknown opcode {word:x} at {k}")
        if k + width > end:
            raise ValueError(f"Truncated instruction at {k}")
        if op:
            yield k, op
        k += width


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
