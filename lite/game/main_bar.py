"""Edit the upgrade banner and HUD without changing the cure mode result."""

import re

from .smali import position
from .targets import GAME

HUD = GAME + "widget/Hud;"
BAR_FLAG = HUD + "->showingAdsBar:Z"


def hide_banner(lines):
    hidden = [
        ".locals 1",
        "if-eqz p1, :done",
        "const/4 v0, 0x0",
        "invoke-virtual {p1, v0}, Landroid/view/View;->setOnClickListener(Landroid/view/View$OnClickListener;)V",
        "invoke-virtual {p1, v0}, Landroid/view/View;->setClickable(Z)V",
        "const/16 v0, 0x8",
        "invoke-virtual {p1, v0}, Landroid/view/View;->setVisibility(I)V",
        ":done",
        "return-void",
    ]
    if lines != hidden and lines[1:] != ["return-void"]:
        position(lines, '"premium_ad_bg_"')
        position(lines, "Landroid/widget/ImageView;->setImageResource(I)V")
    lines[:] = hidden


def premium_getter(lines):
    reg = lines[-1].removeprefix("return ")
    load = f"iget-boolean {reg}, p0, {GAME}PurchaseManager;->isPremium:Z"
    enabled = f"const/4 {reg}, 0x1"
    if not re.fullmatch(r"[vp]\d+", reg) or lines[1:-1] not in ([load], [enabled]):
        raise ValueError("Unexpected isPremium getter")
    lines[1] = enabled


def set_main_bar(lines):
    i = position(lines, GAME + "jni/World;->isCureModeActive()Z") + 1
    forced = "const/4 p1, 0x1"
    if lines[i] == forced:
        guard = next(
            j for j, line in enumerate(lines) if line.startswith("if-eqz p1, ")
        )
        mode = re.fullmatch(r"if-nez (v\d+), (:\S+)", lines[guard + 1])
        if not mode or not lines[guard].endswith(", " + mode[2]):
            raise ValueError("Unknown cure mode branch")
        lines.insert(i, "move-result " + mode[1])
    if not lines[i].startswith("move-result "):
        raise ValueError("Missing cure mode result")
    i += 1
    if lines[i] != forced:
        lines.insert(i, forced)
    xor = re.fullmatch(r"xor-int/lit8 (v\d+), p1, 0x1", lines[i + 1])
    if not xor or lines[i + 2] != f"iput-boolean {xor[1]}, p0, {BAR_FLAG}":
        raise ValueError("Unexpected main bar flag assignment")


EDITS = {
    (
        "Localization",
        "setPremiumUpgradeBanner(Landroid/content/Context;Landroid/widget/ImageView;)V",
    ): hide_banner,
    ("PurchaseManager", "isPremium()Z"): premium_getter,
    ("widget/Hud", "setMainBarUI(Z)V"): set_main_bar,
}
