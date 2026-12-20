import contextlib
import io
import json
import sys
from unittest import mock

from helpers import IsolatedEnvironmentTestCase

WARNING = ("Aviso: {tool}: {name} cambió fuera de sync-agents y dejó de actualizarse. "
           "Decide el usuario: para regenerarlo, borrarlo y ejecutar sync-agents --apply; "
           "un cambio propio se conserva pasándolo antes a CLAUDE.md.")
CASES = [("Codex", "AGENTS.md", "codex_dir"), ("Antigravity", "GEMINI.md", "gemini_dir")]


class TestStalledRulesWarning(IsolatedEnvironmentTestCase):
    def setUp(self):
        super().setUp()
        (self.claude_dir / "settings.json").write_text('{"enabledPlugins": {}}')
        (self.claude_personal_dir / "settings.json").write_text("{}")
        (self.claude_dir / "plugins").mkdir()
        (self.claude_dir / "plugins/installed_plugins.json").write_text('{"plugins": {}}')
        config = self.gemini_dir / "config"
        config.mkdir()
        (config / "skills.json").write_text('{"entries": []}')
        (config / "mcp_config.json").write_text('{"mcpServers": {}}')
        (self.claude_dir / "RTK.md").write_text("# RTK\nBe concise.\n")
        self.create_fake_bin("codex", f'#!{sys.executable}\nprint(\'{{"installed": []}}\')\n')
        self.paths = self.get_paths()

    def stage(self, tool):
        from antigravity_sync import sync_antigravity
        from codex_sync import sync_codex
        return {"Codex": sync_codex, "Antigravity": sync_antigravity}[tool]

    def test_managed_file_edited_outside_warns_and_is_preserved(self):
        from state import StateManager
        for tool, name, folder in CASES:
            with self.subTest(tool=tool):
                target = getattr(self, folder) / name
                target.unlink(missing_ok=True)
                state = StateManager(self.paths)
                self.assertTrue(self.stage(tool)(self.paths, state).success)
                custom = target.read_text() + "Local addition.\n"
                target.write_text(custom)
                result = self.stage(tool)(self.paths, StateManager(self.paths))
                self.assertTrue(result.success, result.errors)
                self.assertEqual(target.read_text(), custom)
                self.assertIn(f"{tool}: {name} propio preservado; no coincide con una versión administrada.",
                              result.operations)
                self.assertEqual(result.warnings, [WARNING.format(tool=tool, name=name)])

    def test_own_file_without_a_hash_does_not_warn(self):
        from state import StateManager
        for tool, name, folder in CASES:
            with self.subTest(tool=tool):
                (getattr(self, folder) / name).write_text("# RTK\nBe concise.\n\nMine.\n")
                result = self.stage(tool)(self.paths, StateManager(self.paths))
                self.assertEqual(result.warnings, [])

    def edit_gemini_after_apply(self):
        from runner import run_sync
        code, _ = run_sync(self.paths, mode="apply")
        self.assertEqual(code, 0)
        target = self.gemini_dir / "GEMINI.md"
        target.write_text(target.read_text() + "Local addition.\n")
        return target

    def state_warnings(self):
        return json.loads((self.state_dir / "state.json").read_text())["warnings"]

    def test_apply_saves_the_warning_and_check_returns_it(self):
        from runner import run_sync
        self.edit_gemini_after_apply()
        code, lines = run_sync(self.paths, mode="apply")
        expected = WARNING.format(tool="Antigravity", name="GEMINI.md")
        self.assertEqual((code, lines[-1]), (0, expected))
        self.assertEqual(self.state_warnings(), [expected])
        code, lines = run_sync(self.paths, mode="check")
        self.assertEqual((code, lines), (0, [expected]))

    def test_warning_is_cleared_once_the_file_is_managed_again(self):
        from runner import run_sync
        self.edit_gemini_after_apply().unlink()
        code, lines = run_sync(self.paths, mode="apply")
        self.assertEqual(code, 0)
        self.assertEqual(self.state_warnings(), [])
        self.assertEqual(run_sync(self.paths, mode="check"), (0, []))

    def test_dry_run_reports_the_warning_without_writing_state(self):
        from runner import run_sync
        self.edit_gemini_after_apply()
        before = (self.state_dir / "state.json").read_text()
        code, lines = run_sync(self.paths, mode="dry_run")
        self.assertEqual((code, lines[-1]), (0, WARNING.format(tool="Antigravity", name="GEMINI.md")))
        self.assertEqual((self.state_dir / "state.json").read_text(), before)

    def test_check_entrypoint_prints_the_warning_to_stdout(self):
        import main
        from runner import run_sync
        self.edit_gemini_after_apply()
        run_sync(self.paths, mode="apply")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["sync-agents"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(main.main(), 0)
        self.assertEqual(out.getvalue().strip(), WARNING.format(tool="Antigravity", name="GEMINI.md"))
        self.assertEqual(err.getvalue(), "")

    def test_external_edit_makes_check_launch_an_apply(self):
        from runner import run_sync
        self.edit_gemini_after_apply()
        with mock.patch("runner.subprocess.Popen") as spawn:
            run_sync(self.paths, mode="check")
        spawn.assert_called_once()

    def test_check_right_after_apply_launches_nothing(self):
        from runner import run_sync
        run_sync(self.paths, mode="apply")
        with mock.patch("runner.subprocess.Popen") as spawn:
            run_sync(self.paths, mode="check")
        spawn.assert_not_called()

    def test_malformed_saved_warnings_are_ignored_by_check(self):
        import main
        from runner import run_sync
        run_sync(self.paths, mode="apply")
        state_file = self.state_dir / "state.json"
        for bad in (None, [1], "old"):
            with self.subTest(bad=bad):
                state = json.loads(state_file.read_text())
                state["warnings"] = bad
                state_file.write_text(json.dumps(state))
                out = io.StringIO()
                with mock.patch.object(sys, "argv", ["sync-agents"]), contextlib.redirect_stdout(out):
                    self.assertEqual(main.main(), 0)
                self.assertEqual(out.getvalue(), "")
