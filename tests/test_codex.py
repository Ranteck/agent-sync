"""
Unit tests for OpenAI Codex (~/.codex) synchronization.
"""

import json
import unittest
from pathlib import Path
from helpers import IsolatedEnvironmentTestCase


class TestCodexSync(IsolatedEnvironmentTestCase):

    def test_existing_custom_rules_survive_without_a_managed_baseline(self):
        from codex_sync import sync_codex
        from state import StateManager
        target = self.codex_dir / "AGENTS.md"
        target.write_text("Custom Codex instructions\n")
        (self.claude_dir / "RTK.md").write_text("Shared RTK instructions\n")
        result = sync_codex(self.get_paths(), StateManager(self.get_paths()))
        self.assertTrue(result.success, result.errors)
        self.assertEqual(target.read_text(), "Custom Codex instructions\n")

    def test_missing_rule_sources_do_not_empty_existing_instructions(self):
        from codex_sync import sync_codex
        from state import StateManager
        target = self.codex_dir / "AGENTS.md"
        target.write_text("Keep these instructions\n")
        result = sync_codex(self.get_paths(), StateManager(self.get_paths()))
        self.assertTrue(result.success, result.errors)
        self.assertEqual(target.read_text(), "Keep these instructions\n")

    def test_rtk_only_rules_update_when_source_ends_in_a_marked_block(self):
        from codex_sync import sync_codex
        from state import StateManager

        paths = self.get_paths()
        state = StateManager(paths)
        source = self.claude_dir / "RTK.md"
        target = self.codex_dir / "AGENTS.md"
        original = "# RTK\nBe concise.\n\n<!-- RTK_START -->\nUse RTK.\n<!-- RTK_END -->\n"
        source.write_text(original)
        first = sync_codex(paths, state)
        self.assertTrue(first.success, first.errors)
        self.assertEqual(target.read_text(), original)

        updated = original.replace("Be concise.", "Updated instructions.")
        source.write_text(updated)
        result = sync_codex(paths, state)
        self.assertTrue(result.success, result.errors)
        self.assertEqual(target.read_text(), updated, result.operations)
        self.assertIn("Codex: reglas compartidas actualizadas.", result.operations)
        self.assertFalse(any("propio preservado" in op for op in result.operations))

    def test_codex_agents_md_composition(self):
        """
        Verify AGENTS.md composition from RTK, House Rules, AI-Native SDLC, and CLAUDE.md.
        """
        from codex_sync import sync_codex
        from state import StateManager

        paths = self.get_paths()
        state = StateManager(paths)

        # Setup source rule files
        (paths.claude_dir / "RTK.md").write_text("# RTK Guidelines\nBe concise.")

        hr_dir = paths.projects_dir / "house-rules"
        hr_dir.mkdir(parents=True)
        (hr_dir / "HOUSE-RULES.md").write_text("# House Rules\nFollow project conventions.")

        sdlc_dir = paths.projects_dir / "ai-native-sdlc"
        sdlc_dir.mkdir(parents=True)
        (sdlc_dir / "AI-NATIVE-SDLC.md").write_text("# AI Native SDLC\nIntent -> Spec -> Plan.")

        (paths.claude_dir / "CLAUDE.md").write_text("@mention-ignored\n# Workflow Rules\nAlways verify.")

        result = sync_codex(paths, state, dry_run=False)
        self.assertTrue(result.success)

        agents_md = paths.codex_dir / "AGENTS.md"
        self.assertTrue(agents_md.is_file())
        content = agents_md.read_text(encoding="utf-8")

        self.assertIn("# RTK Guidelines", content)
        self.assertIn("<!-- house-rules:start -->", content)
        self.assertIn("# House Rules", content)
        self.assertIn("<!-- ai-native-sdlc:start -->", content)
        self.assertIn("# AI Native SDLC", content)
        self.assertIn("<!-- claude-guidelines:start -->", content)
        self.assertIn("# Workflow Rules", content)
        self.assertNotIn("@mention-ignored", content)

    def _agents_md(self):
        from codex_sync import sync_codex
        from state import StateManager
        result = sync_codex(self.get_paths(), StateManager(self.get_paths()))
        self.assertTrue(result.success, result.errors)
        return (self.codex_dir / "AGENTS.md").read_text()

    def test_import_is_expanded_in_place_one_level(self):
        (self.claude_dir / "memorias.md").write_text("MEM-BODY\n@nested.md\n")
        (self.claude_dir / "nested.md").write_text("NESTED-BODY\n")
        (self.claude_dir / "CLAUDE.md").write_text("TOP\n@~/.claude/memorias.md\nBOTTOM\n")
        content = self._agents_md()
        self.assertLess(content.index("TOP"), content.index("MEM-BODY"))
        self.assertLess(content.index("MEM-BODY"), content.index("BOTTOM"))
        self.assertNotIn("@~/.claude/memorias.md", content)
        self.assertNotIn("@nested.md", content)
        self.assertNotIn("NESTED-BODY", content)

    def test_imports_of_already_included_rules_are_not_duplicated(self):
        (self.claude_dir / "RTK.md").write_text("RTK-BODY\n")
        (self.claude_dir / "HOUSE-RULES.md").write_text("HR-BODY\n")
        (self.claude_dir / "CLAUDE.md").write_text("@RTK.md\n@~/.claude/HOUSE-RULES.md\nRULES\n")
        content = self._agents_md()
        self.assertEqual(content.count("RTK-BODY"), 1)
        self.assertEqual(content.count("HR-BODY"), 1)
        self.assertIn("RULES", content)

    def test_relative_import_resolves_from_claude_md_folder(self):
        (self.claude_dir / "notes").mkdir()
        (self.claude_dir / "notes" / "extra.md").write_text("EXTRA-BODY\n")
        (self.claude_dir / "CLAUDE.md").write_text("RULES\n@notes/extra.md\n")
        self.assertIn("EXTRA-BODY", self._agents_md())

    def test_empty_import_directives_are_still_removed(self):
        (self.claude_dir / "CLAUDE.md").write_text("TOP\n@\n@  \nBOTTOM\n")
        self.assertNotIn("@", self._agents_md())

    def test_unreadable_claude_md_still_schedules_apply(self):
        from unittest.mock import patch
        from runner import run_sync
        from state import StateManager
        source = self.claude_dir / "CLAUDE.md"
        source.write_text("Rules\n")
        StateManager(self.get_paths()).save_success()
        original_read = type(source).read_text

        def read_text(path, *args, **kwargs):
            if path == source:
                raise PermissionError("fixture")
            return original_read(path, *args, **kwargs)

        with patch.object(type(source), "read_text", read_text), patch("runner.subprocess.Popen") as launch:
            code, _ = run_sync(self.get_paths(), mode="check")
        self.assertEqual(code, 0)
        launch.assert_called_once()

    def test_non_utf8_claude_md_does_not_crash_check_hook(self):
        from unittest.mock import patch
        from runner import run_sync
        from state import StateManager
        source = self.claude_dir / "CLAUDE.md"
        source.write_text("RULES\n")
        StateManager(self.get_paths()).save_success()
        source.write_bytes(b"\xff\xfe\x00")
        with patch("runner.subprocess.Popen") as launch:
            code, _ = run_sync(self.get_paths(), mode="check")
        self.assertEqual(code, 0)
        launch.assert_called_once()

    def test_change_in_imported_file_changes_fingerprint(self):
        from state import StateManager
        imported = self.claude_dir / "memorias.md"
        imported.write_text("v1\n")
        (self.claude_dir / "CLAUDE.md").write_text("@~/.claude/memorias.md\n")
        state = StateManager(self.get_paths())
        before = state.compute_fingerprint()
        imported.write_text("version 2\n")
        self.assertNotEqual(before, state.compute_fingerprint())

    def test_codex_skills_and_preservation_of_local_adaptations(self):
        """
        Verify Claude skills are linked to ~/.codex/skills/ and local adaptations in Codex
        are preserved intact.
        """
        from codex_sync import sync_codex
        from state import StateManager

        paths = self.get_paths()
        state = StateManager(paths)

        # Claude skill
        c_skill = paths.claude_dir / "skills" / "claude-tool"
        c_skill.mkdir(parents=True)
        (c_skill / "SKILL.md").write_text("# Claude Tool")

        # Local adaptation in codex
        codex_skills = paths.codex_dir / "skills"
        codex_skills.mkdir(parents=True)
        local_adaptation = codex_skills / "codex-local-skill"
        local_adaptation.mkdir(parents=True)
        (local_adaptation / "SKILL.md").write_text("# Codex Adaptation")

        result = sync_codex(paths, state, dry_run=False)
        self.assertTrue(result.success)

        # Synced skill linked
        self.assertTrue((codex_skills / "claude-tool").is_symlink())
        # Local adaptation intact
        self.assertTrue(local_adaptation.is_dir())
        self.assertFalse(local_adaptation.is_symlink())
        self.assertIn("# Codex Adaptation", (local_adaptation / "SKILL.md").read_text())

    def test_codex_hooks_preserves_existing_and_adds_session_start(self):
        """
        Verify existing hooks in hooks.json are preserved and SessionStart hook for sync-agents
        is registered.
        """
        from codex_sync import sync_codex
        from state import StateManager

        paths = self.get_paths()
        state = StateManager(paths)

        existing_hooks = {
            "hooks": {
                "PreToolCall": [
                    {"hooks": [{"type": "command", "command": "echo pre-tool"}]}
                ],
                "SessionStart": [
                    {"hooks": [{"type": "command", "command": "echo starting"}]}
                ]
            }
        }
        with open(paths.codex_dir / "hooks.json", "w", encoding="utf-8") as f:
            json.dump(existing_hooks, f)

        result = sync_codex(paths, state, dry_run=False)
        self.assertTrue(result.success)

        with open(paths.codex_dir / "hooks.json", "r", encoding="utf-8") as f:
            updated = json.load(f)

        # PreToolCall preserved
        self.assertEqual(len(updated["hooks"]["PreToolCall"]), 1)
        # SessionStart has original and added sync hook
        session_start = updated["hooks"]["SessionStart"]
        self.assertTrue(any(
            any("sync-agents" in h.get("command", "") for h in g.get("hooks", []))
            for g in session_start
        ))


if __name__ == "__main__":
    unittest.main()
