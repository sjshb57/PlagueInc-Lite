"""Parse method bodies and restore SafeDK-wrapped Android entry points."""

import re

METHOD = re.compile(
    r"^\.method [^\n]*?([^\s]+\([^\n]*)\n(.*?)^\.end method", re.MULTILINE | re.DOTALL
)
LAUNCH = re.compile(
    r"(L[^;]+;)->(startActivity(?:ForResult)?)(\(Landroid/content/Intent;I?\)V)"
)


def ops(body):
    return [
        line
        for line in map(str.strip, body.splitlines())
        if line and not line.startswith((".line ", "#"))
    ]


def body(method, lines):
    return (
        method[0].split("\n", 1)[0]
        + "\n"
        + "".join("    " + line + "\n" for line in lines)
        + ".end method"
    )


def registers(line):
    return line.split("{", 1)[1].split("}", 1)[0].split(", ")


def position(lines, token):
    found = [i for i, s in enumerate(lines) if token in s]
    if len(found) != 1:
        raise ValueError(f"Ambiguous or missing instruction: {token}")
    return found[0]


def remove_sequence(lines, *tokens):
    """Only remove adjacent instructions. A new branch, label or call stops the edit."""
    i = position(lines, tokens[0])
    if not all(
        i + j < len(lines) and token in lines[i + j] for j, token in enumerate(tokens)
    ):
        raise ValueError("Changed instruction sequence at " + tokens[0])
    del lines[i : i + len(tokens)]
    return i


def launchers(text):
    targets = {}
    for m in METHOD.finditer(text):
        sig = m[1]
        if not sig.startswith("safedk_") or "_onCreate_" in sig:
            continue
        body = ops(m[2])
        (call,) = (
            s
            for s in body
            if s.startswith("invoke-virtual ") and "->startActivity" in s
        )
        target = call.split("}, ", 1)[1]
        match = LAUNCH.fullmatch(target)
        if not match:
            raise ValueError("Unknown activity launch " + target)
        for_result = match[2] == "startActivityForResult"
        expected = ["p0", "p1", "p2"] if for_result else ["p0", "p1"]
        guard = position(body, "if-nez p1, ")
        label = body[guard].split(", ")[-1]
        if (
            registers(call) != expected
            or for_result != match[3].endswith(";I)V")
            or not sig.endswith("(" + match[1] + match[3][1:])
            or not body[guard].startswith("if-nez p1, :")
            or body[guard + 1 :] != ["return-void", label, call, "return-void"]
            or any(
                not line.startswith((".", "const-string "))
                and not (
                    line.startswith("invoke-static ") and "}, Lcom/safedk/" in line
                )
                for line in body[:guard]
            )
        ):
            raise ValueError("Unknown SafeDK wrapper " + sig)
        targets[sig] = target
    return targets


def application(text):
    inner = [
        m
        for m in METHOD.finditer(text)
        if m[1].startswith("safedk_") and "_onCreate_" in m[1]
    ]
    if not inner:
        return text
    if not any(m[1] == "onCreate()V" for m in METHOD.finditer(text)):
        raise ValueError("Missing application entry point")
    (original,) = inner
    body = original[2]
    if "Landroid/app/Application;->onCreate()V" not in body:
        raise ValueError("Missing Application.onCreate")

    def restore(m):
        if m[1] == original[1]:
            return ""
        if m[1] != "onCreate()V":
            return m[0]
        if "->" + original[1] not in m[2] or any(
            "invoke-" in s and "Lcom/safedk/" not in s and original[1] not in s
            for s in ops(m[2])
        ):
            raise ValueError("Unexpected application initialization")
        return (
            m[0].split("\n", 1)[0]
            + "\n"
            + re.sub(r"(?m)^ +\.param p0,.*\n", "", body)
            + ".end method"
        )

    return METHOD.sub(restore, text)
