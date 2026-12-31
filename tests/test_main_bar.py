import unittest
from collections import Counter

from lite.game.main_bar import BAR_FLAG, HUD, set_main_bar, update_main_bar
from lite.game.rules import rewrite
from lite.game.targets import GAME
from tests.test_strip import method


class MainBarTest(unittest.TestCase):
    def test_banner_only_changes_target_method(self):
        signature = "setPremiumUpgradeBanner(Landroid/content/Context;Landroid/widget/ImageView;)V"
        banner = method(
            "static " + signature,
            'const-string v0, "premium_ad_bg_"',
            "invoke-virtual {p1, v0}, Landroid/widget/ImageView;->setImageResource(I)V",
            "return-void",
        )
        other = method("other()V", "return-void")
        owner = GAME + "Localization;"
        output = rewrite(owner, banner + other, Counter())
        self.assertIn(signature, output)
        self.assertNotIn("setImageResource", output)
        self.assertTrue(output.endswith(other))
        self.assertEqual(rewrite(owner, output, Counter()), output)

    def test_getter_edit_does_not_touch_writes(self):
        owner = GAME + "PurchaseManager;"
        signature = "isPremium()Z"
        field = owner + "->isPremium:Z"
        setter = method(
            "DebugPremium(Z)V", "iput-boolean p1, p0, " + field, "return-void"
        )
        getter = method(signature, "iget-boolean v0, p0, " + field, "return v0")
        output = rewrite(owner, getter + setter, Counter())
        self.assertIn("const/4 v0, 0x1", output)
        self.assertTrue(output.endswith(setter))
        self.assertEqual(rewrite(owner, output, Counter()), output)
        with self.assertRaisesRegex(ValueError, "getter"):
            rewrite(
                owner,
                getter.replace("return v0", "not-int v0, v0\nreturn v0"),
                Counter(),
            )

    def test_only_layout_comparison_changes(self):
        read = "iget-boolean v7, v2, " + BAR_FLAG
        lines = [
            "const/4 v7, 0x0",
            "if-ne v5, v7, :other",
            ":other",
            read,
            "if-ne v3, v7, :done",
            f"invoke-virtual {{v2, v3}}, {HUD}->setMainBarUI(Z)V",
            ":done",
            read,
            "if-nez v7, :next",
        ]
        update_main_bar(lines)
        self.assertEqual(lines[3], "const/16 v7, 0x0")
        self.assertEqual(lines[7], read)
        again = lines.copy()
        update_main_bar(again)
        self.assertEqual(again, lines)

    def test_cure_mode_result_survives_original_and_edited_inputs(self):
        call = f"invoke-static {{}}, {GAME}jni/World;->isCureModeActive()Z"
        result, forced = "move-result v3", "const/4 p1, 0x1"
        tail = [
            "xor-int/lit8 v2, p1, 0x1",
            "iput-boolean v2, p0, " + BAR_FLAG,
            "if-eqz p1, :hide",
            "if-nez v3, :hide",
        ]
        for prefix in ([result], [result, forced], [forced]):
            with self.subTest(prefix=prefix):
                lines = [call, *prefix, *tail]
                set_main_bar(lines)
                self.assertEqual(lines, [call, result, forced, *tail])
        with self.assertRaisesRegex(ValueError, "branch"):
            set_main_bar([call, forced, *tail[:-1], "if-nez v3, :different"])
