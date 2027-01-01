"""Small smali fixtures shared by the game rule tests."""

from collections import Counter

from lite.game.rules import rewrite


def method(sig, *lines):
    return "\n".join(
        [f".method public {sig}", "    .locals 1", *lines, ".end method", ""]
    )


def edit(owner, text):
    return rewrite(owner, text, Counter())
