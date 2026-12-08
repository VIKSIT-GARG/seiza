"""Unit tests for core pure-Python helpers in seiza."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_ROOT = REPO_ROOT / "local/lib"
if str(LIB_ROOT) not in sys.path:
    sys.path.insert(0, str(LIB_ROOT))

from seiza import indexers, productivity, receipts, telemetry  # noqa: E402


def _load_theme_sync():
    script = REPO_ROOT / "local/bin/theme-sync"
    loader = importlib.machinery.SourceFileLoader("theme_sync_mod", str(script))
    spec = importlib.util.spec_from_loader("theme_sync_mod", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestIndexers(unittest.TestCase):
    def test_eval_math_expressions(self) -> None:
        self.assertEqual(indexers.eval_math("165*2560"), "422400")
        self.assertEqual(indexers.eval_math("=2^10"), "1024")
        self.assertEqual(indexers.eval_math("=sqrt(81)+1"), "10")
        self.assertIsNone(indexers.eval_math("alacritty"))
        self.assertIsNone(indexers.eval_math("__import__('os')"))

    def test_parse_niri_windows(self) -> None:
        raw = json.dumps(
            [
                {
                    "id": 42,
                    "title": "nvim main.py",
                    "app_id": "Alacritty",
                    "workspace_id": 2,
                    "is_focused": True,
                },
                {"id": None, "title": "ignored"},
            ]
        )
        rows = indexers.parse_niri_windows(raw)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "Window")
        self.assertEqual(rows[0]["focus_window_id"], "42")
        self.assertIn("workspace 2", rows[0]["subtitle"])
        self.assertIn("focused", rows[0]["subtitle"])
        self.assertEqual(indexers.parse_niri_windows("not-json"), [])


class TestProductivity(unittest.TestCase):
    def test_sensitive_detection_and_masking(self) -> None:
        sample_openai = "sk-" + ("a1B2c3D4" * 3)
        sample_gh = "ghp_" + ("x9Y8z7W6" * 3)
        self.assertIn("OpenAI / API Token", productivity.detect_sensitive(sample_openai))
        self.assertIn("GitHub Token", productivity.detect_sensitive(sample_gh))
        self.assertEqual(productivity.detect_sensitive("hello world"), [])

        masked = productivity.mask_preview(sample_openai)
        self.assertIn("[sensitive masked]", masked)
        self.assertNotIn(sample_openai, masked)

    def test_parse_keybinds(self) -> None:
        sample_kdl = """
binds {
    // ─── Applications & Noctalia Shell ───
    Mod+Space hotkey-overlay-title="seiza. Universal Command Centre" { spawn "seiza" "palette"; }
    Mod+Q { close-window; }
}
"""
        with tempfile.TemporaryDirectory() as td:
            kdl = Path(td) / "keybinds.kdl"
            kdl.write_text(sample_kdl)
            orig = productivity.KEYBINDS_FILE
            try:
                productivity.KEYBINDS_FILE = kdl
                parsed = productivity.parse_keybinds()
            finally:
                productivity.KEYBINDS_FILE = orig

        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["chord"], "Super+Space")
        self.assertEqual(parsed[0]["section"], "Applications & Noctalia Shell")
        self.assertEqual(parsed[0]["description"], "seiza. Universal Command Centre")
        self.assertEqual(parsed[1]["description"], "close window")


class TestTelemetryAndReceipts(unittest.TestCase):
    def test_estimate_model_vram(self) -> None:
        fit = telemetry.estimate_model_vram(7.0, quant_label="q4_k_m / awq / gptq-4bit", ctx_len=8192)
        self.assertGreater(fit["weights_gib"], 3.5)
        self.assertGreater(fit["kv_cache_gib"], 0.5)
        self.assertEqual(fit["status"], "ok")

        too_big = telemetry.estimate_model_vram(32.0, quant_label="bf16 / fp16", ctx_len=8192)
        self.assertEqual(too_big["status"], "err")

    def test_parse_pacman_transactions(self) -> None:
        sample_log = "\n".join(
            [
                "[2026-12-01T10:00:00+0530] [PACMAN] Running 'pacman -Syu'",
                "[2026-12-01T10:00:01+0530] [ALPM-SCRIPTLET] ==> root: 101",
                "[2026-12-01T10:00:02+0530] [ALPM] transaction started",
                "[2026-12-01T10:00:05+0530] [ALPM] upgraded linux-cachyos (6.12.1-1 -> 6.12.2-1)",
                "[2026-12-01T10:00:06+0530] [ALPM] installed tesseract (5.5.0-1)",
                "[2026-12-01T10:00:08+0530] [ALPM] transaction completed",
                "[2026-12-01T10:00:09+0530] [ALPM-SCRIPTLET] ==> root: 102",
            ]
        )
        with tempfile.TemporaryDirectory() as td:
            logp = Path(td) / "pacman.log"
            logp.write_text(sample_log)
            orig = receipts.PACMAN_LOG
            try:
                receipts.PACMAN_LOG = logp
                txs = receipts.parse_pacman_transactions()
            finally:
                receipts.PACMAN_LOG = orig

        self.assertEqual(len(txs), 1)
        self.assertEqual(txs[0]["upgraded"], [{"pkg": "linux-cachyos", "ver": "6.12.1-1 -> 6.12.2-1"}])
        self.assertEqual(txs[0]["installed"], [{"pkg": "tesseract", "ver": "5.5.0-1"}])
        self.assertEqual(txs[0]["snapshots"]["pre"], "101")

    def test_parse_flatpak_updates_output(self) -> None:
        out = (
            "dev.zed.Zed\tZed\tv1.9.0\tstable\n"
            "org.freedesktop.Platform.Compat.i386\ti386\t\t25.08\n"
        )
        parsed = receipts.parse_flatpak_updates_output(out)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0], {"id": "dev.zed.Zed", "name": "Zed", "version": "v1.9.0", "branch": "stable"})
        self.assertEqual(parsed[1]["version"], "")


class TestThemeSyncSidra(unittest.TestCase):
    def test_sidra_custom_theme_schema(self) -> None:
        ts = _load_theme_sync()
        theme = ts.build_sidra_theme(ts.CELESTIA_PALETTE)
        dark = theme["dark"]
        required = {
            "base",
            "mantle",
            "crust",
            "surface0",
            "surface1",
            "surface2",
            "overlay",
            "text",
            "subtext1",
            "subtext0",
            "accent",
            "accentHover",
        }
        self.assertEqual(set(dark.keys()), required)
        for val in dark.values():
            self.assertRegex(val, r"^#[0-9a-fA-F]{6}$")


if __name__ == "__main__":
    unittest.main()
