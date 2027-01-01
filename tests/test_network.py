import unittest
from collections import Counter

from lite.analysis.abi import collect, incompatible
from lite.analysis.dex import Class, Index
from lite.game.checks import verify_calls
from lite.game.network import (
    CALLBACK,
    ICON_METHODS,
    LOAD_ICON,
    POST,
    RESPONSE,
    SCENARIO,
    popup_listeners,
)
from lite.game.targets import GAME, ICONS, MAIN, pending
from tests.smali import edit, method


class NetworkTest(unittest.TestCase):
    def test_automatic_requests_removed_without_touching_manual_post(self):
        upload = "invoke-virtual {v0}, Ljava/net/URL;->openConnection()Ljava/net/URLConnection;"
        text = (
            ".implements "
            + CALLBACK
            + "\n"
            + method("".join(POST), upload, "return-void")
            + method("".join(RESPONSE), "return-void")
            + method(
                "httpPost(JLjava/lang/String;[B)V",
                "invoke-virtual {p0}, LHttpManager;->post()V",
                "return-void",
            )
        )
        out = edit(MAIN, text)
        self.assertIn("".join(POST), out)
        self.assertNotIn("openConnection", out)
        self.assertNotIn("onResponse(", out)
        self.assertNotIn(CALLBACK, out)
        self.assertIn("LHttpManager;->post()", out)
        self.assertTrue(pending(GAME + "NdemicComms$1;"))

    def test_popup_cleanup_scoped_to_server_response(self):
        src = Index()
        popup = MAIN[:-1] + "$$ExternalSyntheticLambda55;"
        other = MAIN[:-1] + "$$ExternalSyntheticLambda56;"
        src.host_calls[(MAIN, *RESPONSE, popup, "<init>", "()V", 2)] = 1
        src.host_calls[MAIN, "onCreate", "()V", other, "<init>", "()V", 2] = 1
        self.assertEqual(popup_listeners(src), {popup})
        call = (GAME + "jni/Main;", "onServerCommsReceived", "(Ljava/lang/String;)V", 3)
        verify_calls(Counter([(MAIN, *RESPONSE, *call)]), Counter())
        with self.assertRaisesRegex(ValueError, "Lost game call"):
            verify_calls(Counter([(MAIN, "other", "()V", *call)]), Counter())

    def test_icon_helper_is_required_before_rewriting(self):
        src, lib = Index(), Index()
        src.classes[SCENARIO] = Class(1, "", ())
        src.classes["LApi;"] = lib.classes["LApi;"] = Class(
            1, "", (), {("run", "()V"): 1}
        )
        src.targets.add("LApi;")
        src.calls.add(("LApi;", "run", "()V", 0))
        self.assertTrue(incompatible(collect(src, lib, {})))
        helper = Class(1, "", (), dict.fromkeys(ICON_METHODS.items(), 9))
        lib.classes[ICONS] = helper
        self.assertFalse(incompatible(collect(src, lib, {})))
        for key in ICON_METHODS.items():
            with self.subTest(method=key):
                del helper.methods[key]
                self.assertTrue(incompatible(collect(src, lib, {})))
                helper.methods[key] = 1
                self.assertTrue(incompatible(collect(src, lib, {})))
                helper.methods[key] = 9

    def test_icon_paths_and_unexpected_side_effects(self):
        picasso = "Lcom/squareup/picasso/Picasso;"
        request = "Lcom/squareup/picasso/RequestCreator;"
        start = f"invoke-static {{}}, {picasso}->get(){picasso}"
        end = f"invoke-virtual {{v0, p1}}, {request}->into(Landroid/widget/ImageView;)V"
        code = method(
            "static " + LOAD_ICON,
            f"invoke-static {{p0}}, {GAME}jni/Scenarios;->getIcon(Ljava/lang/String;)Ljava/lang/String;",
            "move-result-object p0",
            start,
            f"invoke-virtual {{v0, p0}}, {picasso}->load(Ljava/lang/String;){request}",
            end,
            f"invoke-virtual {{v0, p0}}, {GAME}ImageCache;->getImage(Ljava/lang/String;)Landroid/graphics/Bitmap;",
            start,
            "new-instance v1, Ljava/io/File;",
            "invoke-direct {v1, p0}, Ljava/io/File;-><init>(Ljava/lang/String;)V",
            f"invoke-virtual {{v0, v1}}, {picasso}->load(Ljava/io/File;){request}",
            end,
            "return-void",
        )
        out = edit(SCENARIO, code)
        self.assertNotIn("picasso", out)
        self.assertLess(out.index("->clear("), out.index("->loadUrl("))
        self.assertLess(out.index("ImageCache;"), out.index("->loadFile("))
        for extra in (
            ":branch",
            "invoke-static {}, LOther;->sideEffect()V",
            "invoke-static {v1}, LOther;->save(Ljava/io/File;)V",
            "invoke-virtual {v1}, Ljava/io/File;->delete()Z",
        ):
            with (
                self.subTest(extra=extra),
                self.assertRaisesRegex(ValueError, "binding"),
            ):
                edit(SCENARIO, code.replace(end, extra + "\n" + end))
