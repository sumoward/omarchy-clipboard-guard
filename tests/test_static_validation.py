#!/usr/bin/env python3
"""Static validation for Omarchy 4.5 / 4.6+ Quattro Marketplace & Qt 6.12 standards."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class StaticValidationTests(unittest.TestCase):
    def test_manifest_schema(self) -> None:
        manifest_path = ROOT / "manifest.json"
        self.assertTrue(manifest_path.is_file(), "manifest.json must exist at repo root")
        data = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(data.get("schemaVersion"), 1)
        self.assertEqual(data.get("id"), "sumoward.clipboard-guard")
        self.assertEqual(data.get("author"), "sumoward")
        self.assertEqual(data.get("version"), "1.0.0")
        self.assertTrue(data.get("name"))
        self.assertTrue(data.get("description"))
        self.assertIn("bar-widget", data.get("kinds", []))

        entry_points = data.get("entryPoints", {})
        bar_widget_file = entry_points.get("barWidget")
        self.assertTrue(bar_widget_file)
        self.assertTrue((ROOT / bar_widget_file).is_file(), f"{bar_widget_file} must exist")

        bar_meta = data.get("barWidget", {})
        self.assertTrue(bar_meta.get("displayName"))
        self.assertTrue(bar_meta.get("category"))

    def test_qt612_qualified_commons_and_no_unqualified_color(self) -> None:
        qml_files = list(ROOT.glob("*.qml"))
        self.assertGreater(len(qml_files), 0, "Expected at least one QML file")

        unqualified_color_re = re.compile(r"(?<![A-Za-z0-9_.])Color\.")
        shell_exec_re = re.compile(r"\bsh\s+-c\b|\bbash\s+-c\b")

        for qml in qml_files:
            text = qml.read_text(encoding="utf-8")
            self.assertIn(
                "import qs.Commons as Commons",
                text,
                f"{qml.name} must use qualified 'import qs.Commons as Commons'",
            )
            self.assertIsNone(
                unqualified_color_re.search(text),
                f"{qml.name} contains unqualified 'Color.' which collides with Qt 6.12 Color singleton",
            )
            self.assertIsNone(
                shell_exec_re.search(text),
                f"{qml.name} must not invoke 'sh -c' / 'bash -c'; pass argv arrays to Process",
            )

    def test_qml_surfaces_partial_wipes(self) -> None:
        qml = (ROOT / "ClipboardGuard.qml").read_text(encoding="utf-8")
        cli = (ROOT / "omarchy-clipboard-guard").read_text(encoding="utf-8")
        cli_code = re.search(r"^EXIT_PARTIAL = (\d+)$", cli, re.MULTILINE)
        qml_code = re.search(r"readonly property int exitPartial: (\d+)", qml)
        self.assertIsNotNone(cli_code)
        self.assertIsNotNone(qml_code)
        self.assertEqual(cli_code.group(1), qml_code.group(1), "QML and CLI partial-wipe exit codes differ")

        # Both wipe processes read the CLI's JSON errors on a partial exit.
        for process_id, collector_id in (("scrubProcess", "scrubOutput"), ("actionProcess", "actionOutput")):
            block = qml.split(f"id: {process_id}", 1)[1].split("Process {", 1)[0]
            self.assertIn(f"StdioCollector {{ id: {collector_id} }}", block)
            self.assertIn(f"{collector_id}.text", block)
        self.assertIn("exitCode === root.exitPartial", qml)
        self.assertIn("last_partial_wipe", qml)
        self.assertNotIn("if (exitCode === 0) root.refresh()", qml)

        # The bar icon, tooltip and popup banner all show the warning.
        self.assertIn('if (root.partialWipe) return icon + " !"', qml)
        self.assertIn('"Partial wipe: " + root.partialWipeDetail', qml)
        banner = qml.split("id: partialWipeBanner", 1)[1].split("Rectangle {", 1)[0]
        self.assertIn("visible: root.partialWipe", banner)

    def test_python_cli_no_shell_true(self) -> None:
        cli_text = (ROOT / "omarchy-clipboard-guard").read_text(encoding="utf-8")
        self.assertNotIn("shell=True", cli_text)
        self.assertNotIn("os.system(", cli_text)

    def test_required_root_files_and_preview_size(self) -> None:
        self.assertTrue((ROOT / "LICENSE").is_file())
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", license_text)
        self.assertIn("2026 Brian Ward", license_text)

        readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("![Preview](preview.png)", readme_text)
        self.assertIn("omarchy plugin add https://github.com/sumoward/omarchy-clipboard-guard", readme_text)
        self.assertIn("omarchy plugin remove sumoward.clipboard-guard", readme_text)

        preview = ROOT / "preview.png"
        self.assertTrue(preview.is_file(), "preview.png must exist at repo root")
        size = preview.stat().st_size
        self.assertGreater(size, 1024)
        self.assertLess(size, 2 * 1024 * 1024, "preview.png must be under 2 MB")
        # PNG magic bytes check
        self.assertEqual(preview.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")


if __name__ == "__main__":
    unittest.main()
