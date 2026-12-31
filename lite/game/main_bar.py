"""Apply the supplied upgrade banner and HUD edits to original or edited methods."""

import re

from .smali import position
from .targets import GAME

HUD = GAME + "widget/Hud;"
BAR_FLAG = HUD + "->showingAdsBar:Z"


def hide_banner(lines):
    if lines[1:] == ["return-void"]:
        return
    position(lines, '"premium_ad_bg_"')
    position(lines, "Landroid/widget/ImageView;->setImageResource(I)V")
    lines[:] = [".locals 0", "return-void"]


def premium_getter(lines):
    # Only the simple local getter in the supplied comparison is supported.
    reg = lines[-1].removeprefix("return ")
    load = f"iget-boolean {reg}, p0, {GAME}PurchaseManager;->isPremium:Z"
    enabled = f"const/4 {reg}, 0x1"
    if not re.fullmatch(r"[vp]\d+", reg) or lines[1:-1] not in ([load], [enabled]):
        raise ValueError("Unexpected isPremium getter")
    lines[1] = enabled


def update_main_bar(lines):
    # Other reads select the text widgets and must still follow the actual state.
    end = position(lines, HUD + "->setMainBarUI(Z)V")
    skip = lines[end + 1]
    for i in range(1, end):
        if not lines[i].startswith("if-ne ") or not lines[i].endswith(", " + skip):
            continue
        reg = lines[i].split(", ")[1]
        source = lines[i - 1]
        if source.startswith(f"iget-boolean {reg}, ") and source.endswith(BAR_FLAG):
            lines[i - 1] = f"const/16 {reg}, 0x0"
            return
        if source in (f"const/16 {reg}, 0x0", f"const/4 {reg}, 0x0"):
            return
    raise ValueError("Missing main bar layout comparison")


def set_main_bar(lines):
    i = position(lines, GAME + "jni/World;->isCureModeActive()Z") + 1
    forced = "const/4 p1, 0x1"
    # An earlier edit overwrote move-result even though the mode is still read.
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
    ("widget/Hud", "updateMainBar()V"): update_main_bar,
    ("widget/Hud", "setMainBarUI(Z)V"): set_main_bar,
}
