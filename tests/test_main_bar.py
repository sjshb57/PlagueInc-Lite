import unittest
from collections import Counter

from lite.analysis.dex import Class, Index
from lite.game.checks import check_edits
from lite.game.main_bar import BAR_FLAG, EDITS, HUD, set_main_bar, update_main_bar
from lite.game.rules import rewrite
from lite.game.targets import GAME
from tests.test_strip import method


class MainBarTest(unittest.TestCase):
    def test_missing_hud_target_prevents_incomplete_build(self):
        host = Index()
        for owner, signature in EDITS:
            cls = host.classes.setdefault(GAME + owner + ";", Class(1, "", ()))
            name, descriptor = signature.split("(", 1)
            cls.methods[name, "(" + descriptor] = 1
        check_edits(host)
        del host.classes[HUD].methods["updateMainBar", "()V"]
        with self.assertRaisesRegex(ValueError, "Hud->updateMainBar"):
            check_edits(host)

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
        self.assertIn("->setOnClickListener(", output)
        self.assertIn("->setClickable(Z)V", output)
        self.assertIn("const/16 v0, 0x8", output)
        self.assertIn("->setVisibility(I)V", output)
        self.assertEqual(
            rewrite(
                owner, method("static " + signature, "return-void") + other, Counter()
            ),
            output,
        )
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

    def test_layout_and_counter_reads_leave_country_alone(self):
        read = "iget-boolean v7, v2, " + BAR_FLAG
        lines = [
            read,
            "if-ne v3, v7, :done",
            f"invoke-virtual {{v2, v3}}, {HUD}->setMainBarUI(Z)V",
            ":done",
            read,
            "if-nez v7, :country",
            f"iget-object v7, v2, {HUD}->countryText:Landroid/widget/TextView;",
        ]
        for field in ("infectedText", "deadText"):
            lines.append(read)
            if field == "deadText":
                lines.extend(["if-nez v7, :test", "if-eqz v1, :end", ":test"])
            lines.extend(
                [
                    f"if-nez v7, :{field}",
                    f"iget-object v7, v2, {HUD}->{field}:Landroid/widget/TextView;",
                    "goto :end",
                    ":" + field,
                    f"iget-object v7, v2, {HUD}->{field}Ads:Landroid/widget/TextView;",
                ]
            )
        original = lines.copy()
        update_main_bar(lines)
        self.assertEqual(lines[4], read)
        self.assertEqual(lines.count("const/16 v7, 0x0"), 3)
        again = lines.copy()
        update_main_bar(again)
        self.assertEqual(again, lines)
        original[7] = "iget-boolean v7, v2, " + HUD + "->other:Z"
        with self.assertRaisesRegex(ValueError, "showingAdsBar"):
            update_main_bar(original)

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
