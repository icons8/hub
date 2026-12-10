"""The phone app's Android release checks (tools/package/mobile.py check): what the app's own manifest asks for passes
them, a permission no one listed does not. The Gradle build itself runs where the Android SDK is (the app's e2e)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "package"))
import mobile  # noqa: E402

MANIFEST = os.path.join(mobile.ANDROID, "app", "src", "main", "AndroidManifest.xml")


class ReleaseCheck(unittest.TestCase):
    def setUp(self):
        fd, self.bundle = tempfile.mkstemp(suffix=".aab")
        os.write(fd, b"x")
        os.close(fd)
        self.addCleanup(os.remove, self.bundle)

    def test_every_permission_the_apps_manifest_asks_for_is_listed(self):
        # a permission added to the app (the local network of the direct way at home) without the list made every
        # release build refuse itself
        with open(MANIFEST, encoding="utf-8") as f:
            mobile.check(self.bundle, f.read())

    def test_a_permission_beyond_the_list_is_refused(self):
        manifest = ('<manifest xmlns:android="http://schemas.android.com/apk/res/android">'
                    '<uses-permission android:name="android.permission.READ_CONTACTS"/><application/></manifest>')
        with self.assertRaises(mobile.Refused) as e:
            mobile.check(self.bundle, manifest)
        self.assertIn("READ_CONTACTS", str(e.exception))


class LaunchColour(unittest.TestCase):
    """The launch screen hands over to the shell in one colour. The shell's page is the one source: its iOS background
    (:root) is iOS's asset, its Android background (:root.android, Material's white surface) is Android's resources,
    light and dark — so a palette change in one place cannot bring the flash back."""

    def read(self, *path):
        with open(os.path.join(mobile.MOBILE, *path), encoding="utf-8") as f:
            return f.read()

    def test_the_shell_android_and_ios_agree_on_the_launch_colour(self):
        import json
        import re
        css = self.read("shell", "index.html")
        light = re.search(r":root \{[^}]*?--bg: (#[0-9a-fA-F]{3,6});", css).group(1)
        dark = re.search(r"prefers-color-scheme: dark\) \{ :root \{ --bg: (#[0-9a-fA-F]{6});", css).group(1)
        android_light = re.search(r":root\.android \{[^}]*?--bg: (#[0-9a-fA-F]{3,6});", css).group(1)
        android_dark = re.search(r"prefers-color-scheme: dark\) \{ :root\.android \{[^}]*?--bg: (#[0-9a-fA-F]{6});", css).group(1)

        def full(h):
            h = h.lstrip("#")
            return ("".join(c * 2 for c in h) if len(h) == 3 else h).upper()

        res = os.path.join("android", "app", "src", "main", "res")
        a_light = re.search(r">#(?:FF)?([0-9A-Fa-f]{6})<", self.read(res, "values", "hub_colors.xml")).group(1).upper()
        a_dark = re.search(r">#(?:FF)?([0-9A-Fa-f]{6})<", self.read(res, "values-night", "hub_colors.xml")).group(1).upper()
        self.assertEqual((full(android_light), full(android_dark)), (a_light, a_dark))
        colors = json.loads(self.read("ios", "App", "App", "Assets.xcassets", "LaunchBackground.colorset", "Contents.json"))["colors"]

        def hexed(entry):
            c = entry["color"]["components"]
            return "".join(f"{round(float(c[k]) * 255):02X}" for k in ("red", "green", "blue"))

        by = {bool(e.get("appearances")): hexed(e) for e in colors}
        self.assertEqual((by[False], by[True]), (full(light), full(dark)))

    def test_the_launch_screen_names_the_asset_and_the_asset_exists(self):
        story = self.read("ios", "App", "App", "Base.lproj", "LaunchScreen.storyboard")
        self.assertIn('<color key="backgroundColor" name="LaunchBackground"/>', story)
        self.assertTrue(os.path.isfile(os.path.join(mobile.MOBILE, "ios", "App", "App", "Assets.xcassets",
                                                    "LaunchBackground.colorset", "Contents.json")))


if __name__ == "__main__":
    unittest.main()
