"""The iPhone app as the App Store takes it: a privacy manifest in each program's bundle that names what the code uses,
one version for all of them, and an export App Review can take. Xcode itself is faked: the kit's build is a Mac's."""
import hashlib
import json
import os
import plistlib
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "package"))
import mobile  # noqa: E402

PRIVACY = "PrivacyInfo.xcprivacy"
APP, PUSH = os.path.join(mobile.IOS, "App"), os.path.join(mobile.IOS, "HubPush")
HUBKIT = os.path.join(mobile.MOBILE, "ios", "HubKit", "Sources")
# Apple's list of the APIs that need a reason (NSPrivacyAccessedAPIType), as Swift spells them
APIS = {
    "UserDefaults": r"\bUserDefaults\b|@AppStorage\b",
    "SystemBootTime": r"\bsystemUptime\b|\bmach_absolute_time\b",
    "FileTimestamp": r"\.creationDate\b|odificationDate\b|\.creationDateKey\b|\bgetattrlist|\b[fl]?stat(at)?\(",
    "DiskSpace": r"\bvolume(Available|Total)Capacity|\.system(Free)?Size\b|\bf?statv?fs\(",
    "ActiveKeyboards": r"\bactiveInputModes\b",
}
REASONS = {"UserDefaults": ["CA92.1"], "SystemBootTime": ["35F9.1"]}


def read(*path):
    with open(os.path.join(*path), encoding="utf-8") as f:
        return f.read()


def manifest(folder):
    with open(os.path.join(folder, PRIVACY), "rb") as f:
        return plistlib.load(f)


def used(*folders):
    code = "\n".join(read(d, n) for folder in folders for d, _, names in os.walk(folder) for n in names
                     if n.endswith(".swift"))
    return {api for api, pattern in APIS.items() if re.search(pattern, code)}


def section(project, isa):
    return re.search(rf"/\* Begin {isa} section \*/\n(.*?)/\* End {isa} section \*/", project, re.S).group(1)


class PrivacyManifests(unittest.TestCase):
    def reasons(self, m):
        return {t["NSPrivacyAccessedAPIType"].removeprefix("NSPrivacyAccessedAPICategory"):
                t["NSPrivacyAccessedAPITypeReasons"] for t in m["NSPrivacyAccessedAPITypes"]}

    def test_each_program_names_exactly_the_apis_its_code_uses(self):
        # HubKit is linked into both programs, so what it uses is in both
        for folder in (APP, PUSH):
            with self.subTest(folder):
                self.assertEqual(self.reasons(manifest(folder)), {a: REASONS[a] for a in used(folder, HUBKIT)})

    def test_the_settings_are_the_apps_alone(self):
        # CA92.1 is for defaults no other program reads: a suite of an app group needs 1C8F.1
        for folder in (APP, PUSH, HUBKIT):
            for d, _, names in os.walk(folder):
                for n in names:
                    if n.endswith(".swift"):
                        self.assertNotIn("suiteName", read(d, n), n)

    def test_what_is_collected_is_the_store_cards(self):
        kind = "NSPrivacyCollectedDataType"
        self.assertEqual(manifest(APP)["NSPrivacyCollectedDataTypes"], [
            {kind: kind + "OtherDiagnosticData", kind + "Linked": False, kind + "Tracking": False,
             kind + "Purposes": [kind + "PurposeAppFunctionality"]}])
        self.assertEqual(manifest(PUSH)["NSPrivacyCollectedDataTypes"], [])
        for folder in (APP, PUSH):
            self.assertIs(manifest(folder)["NSPrivacyTracking"], False)
            self.assertEqual(manifest(folder)["NSPrivacyTrackingDomains"], [])

    def test_the_project_puts_a_manifest_into_both_bundles(self):
        project = read(mobile.IOS, "App.xcodeproj", "project.pbxproj")
        targets = section(project, "PBXNativeTarget")
        phases = section(project, "PBXResourcesBuildPhase")

        def target(name):
            return re.search(rf"/\* {name} \*/ = {{\n(.*?)\n\t\t}};", targets, re.S).group(1)

        app = re.search(r"(\w+) /\* Resources \*/", target("App")).group(1)
        self.assertIn(f"/* {PRIVACY} in Resources */", re.search(rf"{app} .*?\n\t\t}};", phases, re.S).group(0))
        # the extension's folder is synchronized: Xcode takes every file of it but the ones excepted by name
        self.assertIn("/* HubPush */,", re.search(r"fileSystemSynchronizedGroups = \((.*?)\)", target("HubPush"), re.S).group(1))
        self.assertNotIn(PRIVACY, section(project, "PBXFileSystemSynchronizedBuildFileExceptionSet"))
        self.assertTrue(os.path.isfile(os.path.join(PUSH, PRIVACY)))


class Version(unittest.TestCase):
    def test_one_file_sets_it_for_every_target(self):
        project = read(mobile.IOS, "App.xcodeproj", "project.pbxproj")
        self.assertNotIn("MARKETING_VERSION", project)
        ref = re.search(r"(\w+) /\* Version\.xcconfig \*/ = {isa = PBXFileReference", project).group(1)
        configs = re.search(r'Build configuration list for PBXProject "App" \*/ = {.*?buildConfigurations = \((.*?)\)',
                            project, re.S).group(1)
        ids = re.findall(r"(\w+) /\* \w+ \*/", configs)
        self.assertEqual(len(ids), 2)
        for i in ids:
            self.assertRegex(project, rf"{i} /\* \w+ \*/ = {{\n\t*isa = XCBuildConfiguration;\n"
                                      rf"\t*baseConfigurationReference = {ref} ")
        for folder in (APP, PUSH):
            with open(os.path.join(folder, "Info.plist"), "rb") as f:
                self.assertEqual(plistlib.load(f)["CFBundleShortVersionString"], "$(MARKETING_VERSION)")
        self.assertRegex(mobile.ios_version(), r"^\d+\.\d+")

    def test_a_file_with_no_version_or_two_is_refused(self):
        for text in ("", "MARKETING_VERSION = one\n", "MARKETING_VERSION = 1.0\nMARKETING_VERSION = 1.1\n"):
            with self.subTest(text), tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "Version.xcconfig"), "w", encoding="utf-8") as f:
                    f.write(text)
                with mock.patch.object(mobile, "IOS", d), self.assertRaises(mobile.Refused):
                    mobile.ios_version()


class Kit(unittest.TestCase):
    """mobile.py ios-kit, Xcode faked by a build that makes the bundles it is told to."""

    def kit(self, version=None, without=None, other=None, counted=None):
        work = self.enterContext(tempfile.TemporaryDirectory())
        version = version or mobile.ios_version()

        def run(cmd, cwd, env, quiet=False):
            self.ran.append(cmd)
            if cmd[0] == "xcodebuild":
                config = cmd[cmd.index("-configuration") + 1]
                app = os.path.join(cmd[cmd.index("-derivedDataPath") + 1], "Build", "Products", f"{config}-iphoneos", "App.app")
                for name, b in mobile.IOS_BUNDLES.items():
                    root = os.path.join(app, b["path"])
                    os.makedirs(root, exist_ok=True)
                    with open(os.path.join(root, "Info.plist"), "wb") as f:
                        plistlib.dump({"CFBundleIdentifier": b["id"], "HubKeychainGroup": mobile.IOS_GROUP,
                                       "CFBundleShortVersionString": version}, f)
                    with open(os.path.join(root, "Program"), "wb") as f:
                        f.write(b"\xcf\xfa\xed\xfe" + bytes(28) + (b"__llvm_prf_cnts\0" if name == counted else b""))
                    if name != without:
                        with open(os.path.join(root, PRIVACY), "wb") as f:
                            plistlib.dump({} if name == other else manifest({"app": APP, "push": PUSH}[name]), f)
            elif cmd[0] == "ditto":
                with open(cmd[-1], "wb") as f:
                    f.write(b"zip")
            return ""

        out, self.ran = os.path.join(work, "kit"), []
        fakes = {"run": run, "tools_env": lambda: {}, "clean_tree": lambda: True, "version_code": lambda: 7,
                 "out": lambda *a, **k: "0" * 40}
        with mock.patch.multiple(mobile, **fakes):
            code = mobile.main(["ios-kit", "--store", "--link-hosts", "hub.example.test", "--out", out])
        return code, out

    def test_a_store_kit_carries_both_manifests_and_the_one_version(self):
        code, out = self.kit()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(read(out, "kit.json"))["version"], mobile.ios_version())
        files = json.loads(read(out + ".receipt.json"))["files"]
        self.assertLessEqual({PRIVACY, os.path.join("PlugIns", "HubPush.appex", PRIVACY)}, set(files))

    def test_a_bundle_without_its_manifest_or_with_another_is_refused(self):
        for how in ({"without": "app"}, {"without": "push"}, {"other": "push"}):
            with self.subTest(how):
                code, out = self.kit(**how)
                self.assertEqual((code, os.path.exists(out)), (1, False))

    def test_a_build_of_another_version_is_refused(self):
        self.assertEqual(self.kit(version="0.0.9")[0], 1)

    def test_no_program_is_built_with_coverage_counters(self):
        """Xcode puts them into every build of a scheme with tests, Release too, and the App Store refuses the app."""
        self.assertEqual(self.kit()[0], 0)
        self.assertIn("ENABLE_CODE_COVERAGE=NO", next(c for c in self.ran if c[0] == "xcodebuild"))
        for name in ("app", "push"):
            with self.subTest(name):
                code, out = self.kit(counted=name)
                self.assertEqual((code, os.path.exists(out)), (1, False))


class InternalOnly(unittest.TestCase):
    def test_a_debug_kit_is_not_for_review(self):
        kit = os.path.join(self.enterContext(tempfile.TemporaryDirectory()), "kit")
        os.makedirs(kit)
        raw = json.dumps({"store": False}).encode()
        with open(os.path.join(kit, "kit.json"), "wb") as f:
            f.write(raw)
        with open(kit + ".receipt.json", "w", encoding="utf-8") as f:
            json.dump({"kit_json": hashlib.sha256(raw).hexdigest()}, f)
        with self.assertRaises(mobile.Refused) as e:
            mobile.ios_finish(kit, review=True)
        self.assertIn("--review", str(e.exception))

    def test_a_build_for_review_keeps_the_internal_testing_flag_to_be_refused_by(self):
        info, store = {"a": 1, "TFInternalTestingOnly": True}, {"store": True}
        self.assertEqual(mobile.without_store_flag(info, store, review=False), {"a": 1})
        self.assertEqual(mobile.without_store_flag(info, store, review=True), info)
        self.assertEqual(mobile.without_store_flag(info, {}, review=False), info)   # a debug build has no such flag


if __name__ == "__main__":
    unittest.main()
