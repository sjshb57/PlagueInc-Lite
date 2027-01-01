"""Remove automatic server comms while keeping the scenario transport."""

from .smali import position, registers, remove_sequence
from .targets import COMMS, GAME, ICONS, MAIN, PICASSO, TRANSFORM

CALLBACK = GAME + "NdemicComms$OnDataAvailable;"
RESPONSE = ("onResponse", "(Lcom/android/volley/VolleyError;Lorg/json/JSONObject;)V")
POST = ("SendPostRequest", "(Ljava/lang/String;Ljava/lang/String;)V")
SCENARIO = GAME + "ScenarioUtils;"
ICON_SIGNATURE = "(Ljava/lang/String;Landroid/widget/ImageView;)V"
LOAD_ICON = "loadIcon" + ICON_SIGNATURE
ICON_METHODS = {
    "clear": "(Landroid/widget/ImageView;)V",
    "loadUrl": ICON_SIGNATURE,
    "loadFile": ICON_SIGNATURE,
}


def popup_listeners(src):
    return {
        target
        for owner, name, sig, target, call, _, _ in src.host_calls
        if owner == MAIN
        and (name, sig) == RESPONSE
        and call == "<init>"
        and target.startswith(MAIN[:-1] + "$$ExternalSyntheticLambda")
    }


def remove_comms(lines):
    i = position(lines, COMMS + "->addCallback(")
    comms, callback = registers(lines[i])
    listener = lines[i - 2].split(", ")[-1] if i >= 5 else ""
    if not listener.startswith(MAIN[:-1] + "$$ExternalSyntheticLambda"):
        raise ValueError("Unknown server callback")
    remove_sequence(
        lines,
        f"new-instance {comms}, {COMMS}",
        COMMS + "-><init>(Landroid/content/Context;Ljava/lang/String;)V",
        MAIN + "->comms:" + COMMS,
        f"new-instance {callback}, {listener}",
        listener + "-><init>(" + MAIN + ")V",
        COMMS + "->addCallback(" + CALLBACK + ")V",
    )


def icon_operation(op):
    if op.startswith("move-result-object "):
        return True
    if op.startswith("new-instance "):
        return op.partition(", ")[2] in (TRANSFORM, "Ljava/io/File;")
    return op.startswith("invoke-") and op.partition("}, ")[2].startswith(
        (
            PICASSO + "Picasso;->get(",
            PICASSO + "Picasso;->load(",
            PICASSO + "RequestCreator;->transform(",
            PICASSO + "RequestCreator;->into(",
            TRANSFORM + "-><init>(",
            "Ljava/io/File;-><init>(",
        )
    )


def load_icon(lines):
    # Keep the game's path lookup, visibility and built-in ImageCache branch.
    lookup = position(lines, "jni/Scenarios;->getIcon(")
    if lines[lookup + 1] != "move-result-object p0":
        raise ValueError("Unexpected scenario icon path register")
    lines.insert(
        lookup + 2, f"invoke-static {{p1}}, {ICONS}->clear{ICON_METHODS['clear']}"
    )
    for kind, loader in (
        ("Ljava/lang/String;", "loadUrl"),
        ("Ljava/io/File;", "loadFile"),
    ):
        i = position(lines, "Picasso;->load(" + kind + ")")
        start = next(j for j in range(i, -1, -1) if "Picasso;->get()" in lines[j])
        end = next(
            j for j in range(i, len(lines)) if "RequestCreator;->into(" in lines[j]
        )
        source = (
            i if loader == "loadUrl" else position(lines, "Ljava/io/File;-><init>(")
        )
        if (
            not start < source <= i
            or registers(lines[source])[-1] != "p0"
            or registers(lines[end])[-1] != "p1"
            or not all(map(icon_operation, lines[start : end + 1]))
        ):
            raise ValueError("Unexpected scenario icon binding")
        lines[start : end + 1] = [
            f"invoke-static {{p0, p1}}, {ICONS}->{loader}{ICON_METHODS[loader]}"
        ]
