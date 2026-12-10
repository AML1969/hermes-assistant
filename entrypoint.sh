#!/usr/bin/env bash
# ============================================================================
# Точка входа контейнера hermes-assistant.
#  • Первый запуск: раскладывает сид (config.yaml, SOUL.md, AGENTS.md) в $HERMES_HOME и рабочую папку,
#    поднимает конфиг до схемы установленного Hermes.
#  • Каждый запуск: синхронизирует навыки и плагин web_direct из образа, пишет .env профиля из
#    окружения контейнера, после смены версии Hermes делает бэкап и миграцию конфига.
#  • Без аргументов — запускает шлюз (Telegram). С аргументами — выполняет их (например `hermes -z "..."`).
# Свои правки владелец делает в data/hermes/config.yaml и data/hermes/SOUL.md — они не перезаписываются.
# ============================================================================
set -euo pipefail

export HERMES_HOME="${HERMES_HOME:-/root/.hermes}"
WORKSPACE="${HERMES_WORKSPACE:-/root/hermes-workspace}"
export HERMES_ENV="${HERMES_ENV:-$HERMES_HOME/.env}"
SEED=/opt/hermes-seed
mkdir -p "$HERMES_HOME" "$WORKSPACE"

: "${OPENAI_API_KEY:?нужен OPENAI_API_KEY (впишите в .env)}"

# ── Первый запуск ───────────────────────────────────────────────────────────
if [ ! -f "$HERMES_HOME/.setup_done" ]; then
  echo "[entrypoint] первый запуск: раскладываю сид в $HERMES_HOME"
  cp "$SEED/config.yaml" "$HERMES_HOME/config.yaml"
  python - <<'PY' || echo "[entrypoint] ⚠️ migrate_config не отработал — Hermes подставит дефолты сам"
from hermes_cli.config import migrate_config
migrate_config(interactive=False, quiet=True)
print("[entrypoint] config.yaml поднят до схемы установленного Hermes")
PY
  # migrate_config кладёт дефолтный SOUL Hermes — заменяем своим (дефолтный оставляем рядом)
  [ -f "$HERMES_HOME/SOUL.md" ] && cp "$HERMES_HOME/SOUL.md" "$HERMES_HOME/SOUL.md.hermes-default"
  cp "$SEED/SOUL.md" "$HERMES_HOME/SOUL.md"
  [ -f "$WORKSPACE/AGENTS.md" ] || cp "$SEED/AGENTS.md" "$WORKSPACE/AGENTS.md"
  python -c "import importlib.metadata as m; print(m.version('hermes-agent'))" > "$HERMES_HOME/.hermes_pkg_version"
  touch "$HERMES_HOME/.setup_done"
fi

# ── Смена версии Hermes под живыми данными: бэкап + миграция ─────────────────
PKG_VER="$(python -c 'import importlib.metadata as m; print(m.version("hermes-agent"))' 2>/dev/null || echo unknown)"
PREV_VER="$(cat "$HERMES_HOME/.hermes_pkg_version" 2>/dev/null || echo none)"
if [ "$PREV_VER" != "$PKG_VER" ]; then
  B="$HERMES_HOME/backups/pre-${PKG_VER}-$(date +%Y%m%d-%H%M%S)"; mkdir -p "$B"
  cp -a "$HERMES_HOME/config.yaml" "$B/" 2>/dev/null || true
  for f in state.db state.db-wal state.db-shm; do [ -f "$HERMES_HOME/$f" ] && cp -a "$HERMES_HOME/$f" "$B/" || true; done
  python -c "from hermes_cli.config import migrate_config; migrate_config(interactive=False, quiet=True)" \
    && echo "[entrypoint] Hermes $PREV_VER → $PKG_VER: бэкап $B, конфиг мигрирован" \
    || echo "[entrypoint] ⚠️ миграция конфига не отработала, бэкап в $B"
  echo "$PKG_VER" > "$HERMES_HOME/.hermes_pkg_version"
fi

# ── Навыки из образа: seed/skills/<категория>/<навык> → $HERMES_HOME/skills (каждый старт) ──
# Обновляются только навыки из образа; всё, что владелец или агент поставили сами, не трогаем.
if [ -d "$SEED/skills" ]; then
  while IFS= read -r -d '' sk; do
    rel="${sk#$SEED/skills/}"; dst="$HERMES_HOME/skills/$rel"
    if ! diff -r -q "$sk" "$dst" >/dev/null 2>&1; then
      rm -rf "$dst"; mkdir -p "$(dirname "$dst")"; cp -r "$sk" "$dst"
      echo "[entrypoint] навык $rel развёрнут из образа"
    fi
  done < <(find "$SEED/skills" -mindepth 2 -maxdepth 2 -type d -print0)
fi

# ── web_direct: бесключевое чтение веб-страниц (без него web_extract без платного бэкенда не работает) ──
if [ -d "$SEED/plugins/web_direct" ] && ! diff -r -q "$SEED/plugins/web_direct" "$HERMES_HOME/plugins/web_direct" >/dev/null 2>&1; then
  mkdir -p "$HERMES_HOME/plugins"; rm -rf "$HERMES_HOME/plugins/web_direct"
  cp -r "$SEED/plugins/web_direct" "$HERMES_HOME/plugins/web_direct"
  echo "[entrypoint] плагин web_direct развёрнут"
fi

# ── Часовой пояс и язык голосовых из окружения (если заданы) ─────────────────
python - "$HERMES_HOME/config.yaml" <<'PY'
import os, sys, yaml
f = sys.argv[1]; c = yaml.safe_load(open(f, encoding="utf-8")) or {}
before = yaml.safe_dump(c, sort_keys=False, allow_unicode=True); msgs = []
tz = os.environ.get("TZ")
if tz and c.get("timezone") != tz:
    c["timezone"] = tz; msgs.append("timezone=" + tz)
lang = os.environ.get("VOICE_LANGUAGE")
if lang is not None:
    stt = c.setdefault("stt", {}); oa = stt.setdefault("openai", {})
    if stt.get("language") != lang or oa.get("language") != lang:
        stt["language"] = lang; oa["language"] = lang; msgs.append("stt.language=" + (lang or "auto"))
if msgs:
    open(f, "w", encoding="utf-8").write(yaml.safe_dump(c, sort_keys=False, allow_unicode=True))
    print("[entrypoint] config: " + ", ".join(msgs))
PY

# ── .env профиля Hermes — из окружения контейнера, на каждом старте ───────────
# Свои ключи (другие провайдеры, MCP и т.п.) владелец добавляет в .env проекта рядом с docker-compose.yml:
# всё, что там есть, попадает сюда без изменений.
GW_TOKEN="${HERMES_GATEWAY_TOKEN:-$(cat "$HERMES_HOME/.gateway_token" 2>/dev/null || true)}"
if [ -z "$GW_TOKEN" ]; then GW_TOKEN="$(openssl rand -hex 24)"; echo "$GW_TOKEN" > "$HERMES_HOME/.gateway_token"; chmod 600 "$HERMES_HOME/.gateway_token"; fi
python - "$HERMES_HOME/.env" "$GW_TOKEN" "$HERMES_HOME" "$WORKSPACE" <<'PY'
import os, sys
path, gw, home, ws = sys.argv[1:5]
skip = {"HOME", "HOSTNAME", "PATH", "PWD", "SHLVL", "TERM", "LANG", "GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256",
        "DEBIAN_FRONTEND", "PIP_NO_CACHE_DIR", "HERMES_HOME", "HERMES_ENV", "HERMES_WORKSPACE", "HERMES_SRC", "_"}
env = {k: v for k, v in os.environ.items() if k not in skip and v != "" and "\n" not in v}
env["HERMES_GATEWAY_TOKEN"] = gw
env.setdefault("HERMES_MEDIA_ALLOW_DIRS", f"{home}/cache/images:{ws}")
if env.get("TELEGRAM_ALLOWED_USERS") and not env.get("TELEGRAM_HOME_CHANNEL"):
    env["TELEGRAM_HOME_CHANNEL"] = env["TELEGRAM_ALLOWED_USERS"].split(",")[0].strip()
with open(path, "w", encoding="utf-8") as f:
    for k in sorted(env):
        f.write(f"{k}={env[k]}\n")
os.chmod(path, 0o600)
PY

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

: "${TELEGRAM_BOT_TOKEN:?нужен TELEGRAM_BOT_TOKEN (впишите в .env)}"
: "${TELEGRAM_ALLOWED_USERS:?нужен TELEGRAM_ALLOWED_USERS — ваш Telegram ID (впишите в .env)}"
echo "[entrypoint] модель: $(python3 /opt/hermes-seed/tools/switch_model.py status --short 2>/dev/null || echo '?')"
echo "[entrypoint] старт шлюза (HERMES_HOME=$HERMES_HOME, рабочая папка $WORKSPACE)"
exec hermes gateway run
