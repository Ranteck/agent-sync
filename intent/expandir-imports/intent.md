Estado: aceptado (aprobado por Denis el 2026-12-14; vale como plan aceptado)

# Encargo: expandir los @imports de CLAUDE.md en las reglas de Codex y Antigravity

Origen: Denis aprobó este plan el 2026-12-14 en una sesión de Claude Code (perfil claude, cuenta flock)
y pidió lanzar un supervisor en el proyecto Orca de agent-sync "que arregle lo que tiene que arreglar".
También aprobó los push a `Ranteck/agent-sync` (main) y a `Ranteck/umbriel-dotfiles` (main).

## Problema

`codex_sync.build_shared_rules` arma `~/.codex/AGENTS.md` y `~/.gemini/GEMINI.md`: incluye aparte
RTK.md, HOUSE-RULES.md y AI-NATIVE-SDLC.md, y copia `~/.claude/CLAUDE.md` borrando todas las líneas
que empiezan con `@`. El CLAUDE.md global ahora termina con:

    Copia local, regenerada desde Notion (Claude Code · flock):
    @~/.claude/memorias-portables.md

Codex y Antigravity reciben el rótulo sin el contenido de `memorias-portables.md`.

## Plan aprobado

1. Tests primero (tests/test_codex.py), verlos fallar antes del cambio:
   - `@~/.claude/memorias-portables.md` en CLAUDE.md → su contenido aparece en AGENTS.md en el lugar del import;
   - `@RTK.md` o `@~/.claude/HOUSE-RULES.md` (ya incluidos aparte) no se duplican;
   - `@` a un archivo inexistente se sigue borrando (el test actual de `@mention-ignored` queda igual);
   - una ruta relativa se resuelve desde la carpeta de CLAUDE.md;
   - un cambio en el archivo importado lo detecta el hook (fingerprint).
2. Código:
   - en `build_shared_rules`, cada línea `@ruta` (con `~` o relativa a CLAUDE.md) se reemplaza por el contenido
     del archivo si existe y no es una de las tres reglas ya incluidas;
   - un solo nivel: las líneas `@` del archivo importado se borran (Claude Code anida hasta 5; hoy nadie lo usa),
     marcado con un comentario `shortcut:`;
   - `StateManager.compute_fingerprint` suma los archivos importados (lo exige el CLAUDE.md del repo);
   - actualizar CLAUDE.md y README del repo donde dicen "sin las líneas @import".
3. Verificación:
   - suite completa (`python3 -m unittest discover -s tests`, hoy 53 tests);
   - un agente de contexto nuevo intenta romper el cambio (house rule 6.4) y cada falla queda con su test;
   - después de integrar, ver punto 4.
4. Integración:
   - push a `Ranteck/agent-sync` main (el CI corre Python 3.11);
   - el sistema usa la copia enlazada con Stow en el submódulo `~/Proyectos/Linux/umbriel-dotfiles/agent-sync`
     (HEAD desacoplado). Llevarlo al commit nuevo (`git -C <submódulo> fetch && git -C <submódulo> checkout <sha>`),
     commitear el puntero en umbriel-dotfiles y hacer push a su main;
   - correr `sync-agents --dry-run`, después `sync-agents --apply`, y revisar que `~/.codex/AGENTS.md` y
     `~/.gemini/GEMINI.md` tengan el contenido de memorias-portables.md en el lugar del import.

## Riesgo a reportar

`~/.codex/AGENTS.md` pesa hoy unos 20,4 KB y memorias-portables.md unos 10,8 KB: juntos unos 31,3 KB, cerca del
límite por defecto `project_doc_max_bytes` de Codex (32 KiB). No está verificado si ese límite aplica al AGENTS.md
global. Medir el tamaño final, averiguar si aplica y avisarle a Denis.
