"""Reglas y skills compartidas, con instalación nativa de plugins de Codex."""

import hashlib
import re
from config import SyncResult, read_object, atomic_write_json, atomic_write_text, claude_import_path
from skills_sync import discover_skills_in_agents, link_skills
from native_codex import sync_native_codex

# Ya van en sus propios bloques; un @import de ellas en CLAUDE.md los duplicaría.
INCLUDED_RULES = {"RTK.md", "HOUSE-RULES.md", "AI-NATIVE-SDLC.md"}
FOREIGN_BLOCK = re.compile(r"<!-- ([A-Z0-9_]+)_START -->.*?<!-- \1_END -->", re.DOTALL)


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


def split_foreign_blocks(text):
    sections = []
    blocks = []
    offset = 0
    for match in FOREIGN_BLOCK.finditer(text):
        start, end = match.span()
        if (start == 0 or text[start - 1] == "\n") and text[end:end + 1] in ("", "\n"):
            # El separador de un bloque en sus propias líneas tampoco pertenece a las reglas.
            if start > offset and text[start - 2:start] == "\n\n":
                start -= 1
            elif text[end:end + 2] == "\n\n":
                end += 1
            end = min(end + 1, len(text))
        sections.append(text[offset:start])
        blocks.append((match[1], match[0]))
        offset = end
    sections.append(text[offset:])
    return "".join(sections), blocks


def sync_shared_rules(parts, target, state, state_key, label, dry_run, result):
    if not parts:
        return
    desired = "\n\n".join(parts) + "\n"
    current = target.read_text() if target.is_file() else ""
    desired_rules, desired_blocks = split_foreign_blocks(desired)
    current_rules, current_blocks = split_foreign_blocks(current)
    owned = state.load_state().setdefault("managed", {})
    recorded = owned.get(state_key)
    if (current and current_rules != desired_rules and current.strip() not in parts
            and recorded != hashlib.sha256(current_rules.encode()).hexdigest()
            and recorded != hashlib.sha256(current.encode()).hexdigest()):
        result.operations.append(f"{label}: {target.name} propio preservado; no coincide con una versión administrada.")
        return

    desired_names = {name for name, _ in desired_blocks}
    merged = desired + "".join(f"\n{block}\n" for name, block in current_blocks if name not in desired_names)
    if merged != current:
        atomic_write_text(target, merged, dry_run)
        result.operations.append(f"{label}: reglas compartidas actualizadas.")
    if not dry_run:
        owned[state_key] = hashlib.sha256(desired_rules.encode()).hexdigest()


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
