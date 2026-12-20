"""Reglas y skills compartidas, con instalación nativa de plugins de Codex."""

import hashlib
import re
from config import SyncResult, read_object, atomic_write_json, atomic_write_text, claude_import_path
from skills_sync import discover_skills_in_agents, link_skills
from native_codex import sync_native_codex

# Ya van en sus propios bloques; un @import de ellas en CLAUDE.md los duplicaría.
INCLUDED_RULES = {"RTK.md", "HOUSE-RULES.md", "AI-NATIVE-SDLC.md"}
FOREIGN_BLOCK_END = re.compile(r"<!-- ([A-Z0-9_]+)_END -->")


def build_shared_rules(paths):
    parts = []
    rtk = paths.claude_dir / "RTK.md"
    if not rtk.is_file():
        rtk = paths.codex_dir / "RTK.md"
    if rtk.is_file():
        parts.append(rtk.read_text().strip())
    for directory, filename, marker in [("house-rules", "HOUSE-RULES.md", "house-rules"),
                                         ("ai-native-sdlc", "AI-NATIVE-SDLC.md", "ai-native-sdlc")]:
        source = paths.projects_dir / directory / filename
        if not source.is_file():
            source = paths.claude_dir / filename
        if source.is_file():
            parts.append(f"<!-- {marker}:start -->\n{source.read_text().strip()}\n<!-- {marker}:end -->")
    source = paths.claude_dir / "CLAUDE.md"
    if source.is_file():
        lines = []
        for line in source.read_text().splitlines():
            imported = claude_import_path(line, paths)
            if not line.startswith("@"):
                lines.append(line)
            elif imported and imported.name not in INCLUDED_RULES and imported.is_file():
                # shortcut: un solo nivel (los @ del importado se borran); Claude Code anida hasta 5, expandir si alguien anida.
                lines.extend(l for l in imported.read_text().splitlines() if not l.startswith("@"))
        rules = "\n".join(lines).strip()
        if rules:
            parts.append(f"<!-- claude-guidelines:start -->\n{rules}\n<!-- claude-guidelines:end -->")
    return parts


def split_foreign_tail(text):
    lines = text.split("\n")
    blocks = []
    end = len(lines)
    while end:
        while end and not lines[end - 1].strip():
            end -= 1
        closing = FOREIGN_BLOCK_END.fullmatch(lines[end - 1]) if end else None
        if not closing:
            break
        opening = f"<!-- {closing[1]}_START -->"
        start = end - 2
        while start >= 0 and lines[start] != opening:
            start -= 1
        if start < 0:
            break
        blocks.append("\n".join(lines[start:end]))
        end = start
    remainder = "\n".join(lines[:end]) + "\n" if end else ""
    return remainder, blocks[::-1]


def sync_shared_rules(parts, target, state, state_key, label, dry_run, result):
    if not parts:
        return
    desired = "\n\n".join(parts) + "\n"
    current = target.read_text() if target.is_file() else ""
    owned = state.load_state().setdefault("managed", {})
    recorded_hash = owned.get(state_key)

    def is_managed(text):
        return (not text or text == desired or text.strip() in parts
                or recorded_hash == hashlib.sha256(text.encode()).hexdigest())

    merged = desired
    if not is_managed(current):
        remainder, tail = split_foreign_tail(current)
        if not is_managed(remainder):
            result.operations.append(f"{label}: {target.name} propio preservado; no coincide con una versión administrada.")
            if recorded_hash:
                result.warnings.append(f"Aviso: {label}: {target.name} cambió fuera de sync-agents y dejó de "
                                       "actualizarse. Decide el usuario: para regenerarlo, borrarlo y ejecutar "
                                       "sync-agents --apply; un cambio propio se conserva pasándolo antes a CLAUDE.md.")
            return
        desired_lines = "\n" + desired
        merged += "".join(f"\n{block}\n" for block in tail if f"\n{block}\n" not in desired_lines)
    if merged != current:
        atomic_write_text(target, merged, dry_run)
        result.operations.append(f"{label}: reglas compartidas actualizadas.")
    if not dry_run:
        owned[state_key] = hashlib.sha256(desired.encode()).hexdigest()


def sync_codex(paths, state, dry_run=False):
    result = SyncResult()
    if not paths.codex_dir.is_dir():
        result.operations.append("Codex no instalado; se omite su sincronización.")
        return result
    try:
        sync_shared_rules(build_shared_rules(paths), paths.codex_dir / "AGENTS.md", state,
                          "codex_rules_hash", "Codex", dry_run, result)
        origin = discover_skills_in_agents(paths.claude_dir / "skills")
        link_skills(origin, paths.codex_dir / "skills", state, "skills_codex", dry_run, result)
        hooks_path = paths.codex_dir / "hooks.json"
        if hooks_path.is_file():
            hooks = read_object(hooks_path)
            table = hooks.get("hooks", {})
            if not isinstance(table, dict) or not isinstance(table.get("SessionStart", []), list):
                raise ValueError("Forma inválida de hooks de Codex.")
            groups = table.get("SessionStart", [])
            for group in groups:
                if not isinstance(group, dict) or not isinstance(group.get("hooks", []), list):
                    raise ValueError("Grupo de hooks de Codex inválido.")
            present = any("sync-agents" in hook.get("command", "") or "sync-agent-env.py" in hook.get("command", "")
                          for group in groups for hook in group.get("hooks", []) if isinstance(hook, dict))
            if not present:
                table.setdefault("SessionStart", []).append({"hooks": [{"type": "command", "command": "sync-agents", "timeout": 5}]})
                hooks["hooks"] = table
                atomic_write_json(hooks_path, hooks, dry_run)
                result.operations.append("Codex: hook de inicio agregado; conserva la autorización nativa de hooks.")
        result.merge(sync_native_codex(paths, state, dry_run))
    except (OSError, ValueError) as exc:
        result.success = False
        result.errors.append(str(exc) if isinstance(exc, ValueError) else f"Codex: {type(exc).__name__}.")
    return result
