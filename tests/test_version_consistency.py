"""Build metadata must derive from the shared desktop version module."""
from __future__ import annotations

import struct
import unittest
from pathlib import Path

from core.version import VERSION_CODE, __version__

ROOT = Path(__file__).resolve().parents[1]


class VersionConsistencyTests(unittest.TestCase):
    def test_desktop_and_pyproject_use_the_shared_version(self):
        self.assertEqual(__version__, "2.7.6")
        self.assertEqual(VERSION_CODE, 20706)
        self.assertIn("from core.version import __version__ as APP_VERSION", (ROOT / "main.py").read_text(encoding="utf-8"))
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = { attr = "core.version.__version__" }', project)

    def test_brain_vision_memory_and_mobile_packages_export_shared_version(self):
        for relative in (
            "agent/__init__.py",
            "vision/__init__.py",
            "memory/__init__.py",
            "core/mobile/__init__.py",
        ):
            source = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("from core.version import __version__", source, relative)
            self.assertIn('"__version__"', source, relative)

        for relative, user_agent in (
            ("api_keys.py", "SonuAI/{APP_VERSION}"),
            ("projects.py", "SonuAI-Studio/{APP_VERSION}"),
            ("core/studio/asset_bridge.py", "SonuAI-Studio/{APP_VERSION}"),
            ("core/mobile/cloud_tunnel.py", "SonuAI/{APP_VERSION}"),
            ("core/mobile/rendezvous.py", "SonuAI-HybridEdge/{APP_VERSION}"),
        ):
            source = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("from core.version import __version__ as APP_VERSION", source, relative)
            self.assertIn(user_agent, source, relative)

    def test_android_gradle_derives_name_and_code_from_shared_version(self):
        gradle = (ROOT / "mobile_app" / "build.gradle").read_text(encoding="utf-8")
        self.assertIn("../core/version.py", gradle)
        self.assertIn("versionCode appVersionCode", gradle)
        self.assertIn("versionName appVersion", gradle)
        self.assertRegex(gradle, r"SONUAI_VERSION_CODE.*appVersionCode")

    def test_mobile_protocol_and_user_agents_use_the_shared_version(self):
        for relative, expected in (
            ("core/mobile/mobile_bridge.py", '"version": APP_VERSION'),
            ("core/mobile/cloud_tunnel.py", 'SonuAI-EdgeProbe/{APP_VERSION}'),
            ("core/mobile/adb_controller.py", 'SonuAI/{APP_VERSION}'),
            ("core/mobile/rendezvous.py", 'SonuAI-HybridEdge/{APP_VERSION}'),
            ("mobile_app/src/ai/sonu/companion/HybridEdgeCrypto.java", 'BuildConfig.SONUAI_VERSION'),
            ("mobile_app/src/ai/sonu/companion/SonuBridgeService.java", 'BuildConfig.SONUAI_VERSION_CODE'),
        ):
            self.assertIn(expected, (ROOT / relative).read_text(encoding="utf-8"), relative)

    def test_nsis_uses_generated_version_and_brands_setup_and_uninstaller(self):
        nsis = (ROOT / "sonu_installer.nsi").read_text(encoding="utf-8")
        generator = (ROOT / "scripts" / "write_nsis_version.py").read_text(encoding="utf-8")
        build = (ROOT / "build_installer.cmd").read_text(encoding="utf-8")
        self.assertIn('!include "MUI2.nsh"', nsis)
        self.assertIn('!include "version.nsh"', nsis)
        self.assertIn(r'!define MUI_ICON "assets\sonuai.ico"', nsis)
        self.assertIn(r'!define MUI_UNICON "assets\sonuai.ico"', nsis)
        self.assertIn(r'!define MUI_WELCOMEFINISHPAGE_BITMAP "assets\sonuai-welcome-sidebar.bmp"', nsis)
        self.assertIn(r'!define MUI_HEADERIMAGE_BITMAP "assets\sonuai-installer-header.bmp"', nsis)
        self.assertIn('!define APP_PUBLISHER "Titon Bala"', nsis)
        self.assertIn('!define APP_URL "https://freelancertiton.me/"', nsis)
        self.assertIn('Function .onGUIEnd', nsis)
        self.assertIn('ExecShell "open" "${APP_URL}"', nsis)
        self.assertIn(r'ExecShell "open" "$INSTDIR\${APP_EXE}"', nsis)
        self.assertIn('MUI_FINISHPAGE_TEXT', nsis)
        self.assertFalse((ROOT / "assets" / "banner.png").exists())
        self.assertFalse((ROOT / "assets" / "installer-header.bmp").exists())
        self.assertIn(r'WriteUninstaller "$INSTDIR\Uninstall.exe"', nsis)
        self.assertIn(r'"DisplayIcon" "$INSTDIR\Uninstall.exe"', nsis)
        self.assertIn(r'CreateShortCut "$SMPROGRAMS\Sonu AI\Uninstall Sonu AI.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\Uninstall.exe" 0', nsis)
        header = (ROOT / "assets" / "sonuai-installer-header.bmp").read_bytes()
        sidebar = (ROOT / "assets" / "sonuai-welcome-sidebar.bmp").read_bytes()
        for bitmap, dimensions in ((header, (150, 57)), (sidebar, (164, 314))):
            self.assertTrue(bitmap.startswith(b"BM"))
            self.assertEqual(struct.unpack_from("<ii", bitmap, 18), dimensions)
            self.assertEqual(struct.unpack_from("<H", bitmap, 28)[0], 24)
        self.assertGreater(len(sidebar), 100_000)
        self.assertIn("Titon Bala", nsis)
        self.assertIn("PC + Android", (ROOT / "sonu_installer.nsi").read_text(encoding="utf-8"))
        icon = (ROOT / "assets" / "sonuai.ico").read_bytes()
        self.assertEqual(icon[:4], bytes((0, 0, 1, 0)))
        self.assertIn("core/version.py", generator)
        self.assertIn("makensis", build)
        self.assertIn("write_nsis_version.py", build)
        workflow = (ROOT / ".github" / "workflows" / "windows-installer.yml").read_text(encoding="utf-8")
        self.assertIn("windows-latest", workflow)
        self.assertIn("Smoke-test install and uninstaller", workflow)
        self.assertIn("upload-artifact@v4", workflow)
        self.assertIn("build_installer.cmd", (ROOT / "BUILD.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
