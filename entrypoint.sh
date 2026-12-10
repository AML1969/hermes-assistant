#!/usr/bin/env bash
# ============================================================================
# Точка входа hermes-assistant 2.0 (по образцу Vasari / Amlai).
#  Первый запуск: конфиг → схема Hermes; личность (SOUL, WELCOME, AGENTS, конфиг памяти) из заготовки и .env;
#                 настройки сторожа фоновых задач; банк памяти Hindsight.
#  Каждый запуск: навыки и mkdoc из образа, плагины, блоки правил, браузер Camofox (если включён),
#                 .env профиля из окружения контейнера; после смены версии Hermes — бэкап и миграция.
#  Без аргументов — шлюз (Telegram). С аргументами — выполняет их (например `hermes -z "..."`).
# Правки владельца в data/hermes/config.yaml не перезаписываются. Личность пересобирает `./assistant.sh apply`.
# ============================================================================
set -euo pipefail

export HERMES_HOME="${HERMES_HOME:-/root/.hermes}"
WORKSPACE="${HERMES_WORKSPACE:-/root/hermes-workspace}"
export HERMES_ENV="${HERMES_ENV:-$HERMES_HOME/.env}"
export TASKS_DIR="${TASKS_DIR:-$WORKSPACE/tasks}"
SEED=/opt/hermes-seed
mkdir -p "$HERMES_HOME" "$WORKSPACE" "$TASKS_DIR" "$WORKSPACE/knowledge" "$WORKSPACE/service" "$WORKSPACE/projects"
[ -f "$WORKSPACE/knowledge/README.md" ] || cp "$SEED/assistant/knowledge/README.md" "$WORKSPACE/knowledge/README.md" 2>/dev/null || true

on() { case "${1:-}" in 1|y|Y|yes|true|on) return 0;; *) return 1;; esac }
: "${OPENAI_API_KEY:?нужен OPENAI_API_KEY (впишите в .env)}"
export HINDSIGHT_URL="${HINDSIGHT_URL:-http://hindsight:8888}"
export ASSISTANT_NAME="${ASSISTANT_NAME:-Ассистент}"

# ── Первый запуск ───────────────────────────────────────────────────────────
if [ ! -f "$HERMES_HOME/.setup_done" ]; then
  echo "[entrypoint] первый запуск: раскладываю заготовку в $HERMES_HOME"
  cp "$SEED/config.yaml" "$HERMES_HOME/config.yaml"
  sed -i "s#^  cwd: .*#  cwd: ${WORKSPACE}#" "$HERMES_HOME/config.yaml"
  python -c "from hermes_cli.config import migrate_config; migrate_config(interactive=False, quiet=True)" \
    && echo "[entrypoint] config.yaml поднят до схемы Hermes" || echo "[entrypoint] ⚠️ migrate_config не отработал"
  [ -f "$HERMES_HOME/SOUL.md" ] && cp "$HERMES_HOME/SOUL.md" "$HERMES_HOME/SOUL.md.hermes-default"
  python "$SEED/render_seed.py"
  [ -f "$HERMES_HOME/bg.json" ] || cp "$SEED/bg.json" "$HERMES_HOME/bg.json"
  [ -f "$HERMES_HOME/route.json" ] || cp "$SEED/route.json" "$HERMES_HOME/route.json"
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
  ls -1dt "$HERMES_HOME"/backups/pre-* 2>/dev/null | tail -n +4 | xargs -r rm -rf || true
  python -c "from hermes_cli.config import migrate_config; migrate_config(interactive=False, quiet=True)" \
    && echo "[entrypoint] Hermes $PREV_VER → $PKG_VER: бэкап $B, конфиг мигрирован" || echo "[entrypoint] ⚠️ миграция не отработала, бэкап $B"
  echo "$PKG_VER" > "$HERMES_HOME/.hermes_pkg_version"
fi

# ── Навыки из образа → $HERMES_HOME/skills (каждый старт). Perplexity — только при наличии ключа ──
mkdir -p "$HERMES_HOME/skills"
while IFS= read -r -d '' sk; do
  rel="${sk#$SEED/skills/}"; dst="$HERMES_HOME/skills/$rel"
  if [ "$rel" = "openclaw-imports/perplexity" ] && [ -z "${PERPLEXITY_API_KEY:-}" ]; then rm -rf "$dst"; continue; fi
  if ! diff -r -q "$sk" "$dst" >/dev/null 2>&1; then
    rm -rf "$dst"; mkdir -p "$(dirname "$dst")"; cp -r "$sk" "$dst"; echo "[entrypoint] навык $rel развёрнут"
  fi
done < <(find "$SEED/skills" -mindepth 2 -maxdepth 2 -type d -print0)

# ── mkdoc: документы PDF/Word (имя ассистента в колонтитуле) ─────────────────
mkdir -p "$HERMES_HOME/bin"
if ! diff -r -q "$SEED/tools/mkdoc" "$HERMES_HOME/bin/mkdoc" >/dev/null 2>&1; then
  rm -rf "$HERMES_HOME/bin/mkdoc"; cp -r "$SEED/tools/mkdoc" "$HERMES_HOME/bin/mkdoc"; echo "[entrypoint] mkdoc развёрнут"
fi
printf '#!/bin/sh\nMKDOC_WORDMARK="${MKDOC_WORDMARK:-%s}" exec python3 "%s/bin/mkdoc/mkdoc.py" "$@"\n' "$ASSISTANT_NAME" "$HERMES_HOME" > /usr/local/bin/mkdoc
chmod +x /usr/local/bin/mkdoc

# ── Плагины профиля: web_direct (чтение страниц без ключей) и hindsight (память) ──
for pl in web_direct hindsight; do
  if ! diff -r -q "$SEED/plugins/$pl" "$HERMES_HOME/plugins/$pl" >/dev/null 2>&1; then
    mkdir -p "$HERMES_HOME/plugins"; rm -rf "$HERMES_HOME/plugins/$pl"; cp -r "$SEED/plugins/$pl" "$HERMES_HOME/plugins/$pl"
    echo "[entrypoint] плагин $pl развёрнут"
  fi
done

# ── Приведение конфига на каждом старте: язык, пояс, rich, браузер, ключи 0.21.5 ──
python - "$HERMES_HOME/config.yaml" <<'PY'
import os, sys, yaml
f = sys.argv[1]; c = yaml.safe_load(open(f, encoding="utf-8")) or {}
before = yaml.safe_dump(c, sort_keys=False, allow_unicode=True); msgs = []
d = c.setdefault("display", {})
lang = os.environ.get("LANGUAGE") or "ru"
if d.get("language") != lang: d["language"] = lang; msgs.append("display.language=" + lang)
tz = os.environ.get("TZ")
if tz and c.get("timezone") != tz: c["timezone"] = tz; msgs.append("timezone=" + tz)
vl = os.environ.get("VOICE_LANGUAGE")
if vl is not None:
    stt = c.setdefault("stt", {}); oa = stt.setdefault("openai", {})
    if stt.get("language") != vl or oa.get("language") != vl:
        stt["language"] = vl; oa["language"] = vl; msgs.append("stt.language=" + (vl or "auto"))
tg = c.setdefault("telegram", {}).setdefault("extra", {})
if not tg.get("rich_messages"): tg["rich_messages"] = True; tg["rich_drafts"] = True; msgs.append("rich")
if not c.get("context_file_max_chars"): c["context_file_max_chars"] = 60000; msgs.append("context_file_max_chars")
ts = c.setdefault("tools", {}).setdefault("tool_search", {})
if ts.get("enabled") in (None, "", "auto"): ts["enabled"] = "off"; msgs.append("tool_search=off")
pts = (c.get("platform_toolsets") or {}).get("cli")
if isinstance(pts, list) and "memory" not in pts: pts.append("memory"); msgs.append("toolset memory")
pl = c.setdefault("plugins", {}); en = pl.setdefault("enabled", [])
for p in ("web_direct", "hindsight"):
    if p not in en: en.append(p); msgs.append("plugin " + p)
b = c.setdefault("browser", {})
if os.environ.get("CAMOFOX_URL"):
    if b.get("cloud_provider") != "camofox": b["cloud_provider"] = "camofox"; msgs.append("browser=camofox")
    b.setdefault("camofox", {})["managed_persistence"] = True
elif b.get("cloud_provider") == "camofox":
    b.pop("cloud_provider"); msgs.append("browser: camofox выключен")
after = yaml.safe_dump(c, sort_keys=False, allow_unicode=True)
if after != before:
    open(f, "w", encoding="utf-8").write(after); print("[entrypoint] config: " + ", ".join(msgs))
PY

# ── Блоки правил в SOUL (заменяются целиком на каждом старте) ────────────────
python - "$HERMES_HOME/SOUL.md" "$SEED/NO_HEAVY_INSTALL_BLOCK.md" "$SEED/IMAGE_BLOCK.md" "$HERMES_HOME" "$WORKSPACE" <<'PY'
import io, re, sys
soul_p, noheavy_p, image_p, home, ws = sys.argv[1:6]
s = io.open(soul_p, encoding="utf-8").read(); orig = s
for p, tag in ((noheavy_p, "noheavy"), (image_p, "image")):
    blk = io.open(p, encoding="utf-8").read().replace("__HERMES_HOME__", home).replace("__WORKSPACE__", ws).strip("\n")
    pat = re.compile(r"<!-- %s:begin -->.*?<!-- %s:end -->" % (tag, tag), re.S)
    s = pat.sub(lambda m: blk, s) if pat.search(s) else s.rstrip("\n") + "\n\n" + blk + "\n"
if s != orig:
    io.open(soul_p, "w", encoding="utf-8").write(s); print("[entrypoint] SOUL: блоки картинок и «без тяжёлых установок» обновлены")
PY

# ── Сторож фоновых задач: сигналы — владельцу, часовой пояс — из .env ─────────
python - "$HERMES_HOME/bg.json" <<'PY'
import json, os, sys
p = sys.argv[1]
try: c = json.load(open(p, encoding="utf-8"))
except Exception: c = {}
owner = (os.environ.get("TELEGRAM_ALLOWED_USERS") or "").split(",")[0].strip()
want = {"creator_chat_id": owner, "tz": os.environ.get("TZ") or c.get("tz") or "Europe/Kyiv",
        "label": os.environ.get("ASSISTANT_NAME") or c.get("label") or "Ассистент"}
if any(c.get(k) != v for k, v in want.items()):
    c.update(want); json.dump(c, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY
chmod 600 "$HERMES_HOME/bg.json"

# ── Память Hindsight: банк и его настройки — один раз (ждём демон до 3 минут) ──
if [ ! -f "$HERMES_HOME/.bank_done" ]; then
  python - <<'PY' && touch "$HERMES_HOME/.bank_done" || echo "[entrypoint] ⚠️ банк памяти пока не создан — повторю при следующем старте"
import json, os, time, urllib.request, urllib.error
api = os.environ["HINDSIGHT_URL"].rstrip("/"); bank = os.environ.get("HINDSIGHT_BANK") or "assistant-main"
cfg = json.load(open(os.path.join(os.environ["HERMES_HOME"], "hindsight", "config.json"), encoding="utf-8"))
for i in range(36):
    try:
        if urllib.request.urlopen(api + "/health", timeout=5).status == 200: break
    except Exception: time.sleep(5)
else:
    raise SystemExit("Hindsight не ответил")
def call(m, path, body=None):
    req = urllib.request.Request(api + "/v1/default" + path, method=m, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req, timeout=60); return r.status
    except urllib.error.HTTPError as e:
        return e.code
st1 = call("PUT", "/banks/" + bank, {"name": bank})
st2 = call("PATCH", "/banks/%s/config" % bank, {"updates": {
    "store_document_text": True,
    "memory_defense": {"enabled": True, "rules": [{"on": "sensitive_data", "action": "redact"}]},
    "retain_mission": cfg.get("bank_retain_mission", ""),
    "reflect_mission": "Отвечай на языке пользователя, кратко, опираясь только на факты из памяти; указывай даты и источники."}})
print("[entrypoint] Hindsight: банк %s создан (%s/%s)" % (bank, st1, st2))
if st1 >= 400 or st2 >= 400: raise SystemExit(1)
PY
fi

# ── .env профиля Hermes — из окружения контейнера, на каждом старте ───────────
GW_TOKEN="${HERMES_GATEWAY_TOKEN:-$(cat "$HERMES_HOME/.gateway_token" 2>/dev/null || true)}"
if [ -z "$GW_TOKEN" ]; then GW_TOKEN="$(openssl rand -hex 24)"; echo "$GW_TOKEN" > "$HERMES_HOME/.gateway_token"; chmod 600 "$HERMES_HOME/.gateway_token"; fi
python - "$HERMES_HOME/.env" "$GW_TOKEN" "$HERMES_HOME" "$WORKSPACE" <<'PY'
import os, sys
path, gw, home, ws = sys.argv[1:5]
skip = {"HOME", "HOSTNAME", "PATH", "PWD", "SHLVL", "TERM", "LANG", "GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256",
        "DEBIAN_FRONTEND", "PIP_NO_CACHE_DIR", "HERMES_HOME", "HERMES_ENV", "HERMES_WORKSPACE", "HERMES_SRC", "NODE_PATH",
        "TASKS_DIR", "HF_HOME", "_"}
env = {k: v for k, v in os.environ.items() if k not in skip and v != "" and "\n" not in v}
env["HERMES_GATEWAY_TOKEN"] = gw
env.setdefault("HINDSIGHT_API_KEY", "local-no-auth")
env.setdefault("HERMES_RICH_MESSAGES", "1")
env.setdefault("HERMES_MEDIA_ALLOW_DIRS", f"{home}/cache/images:{ws}")
if env.get("TELEGRAM_ALLOWED_USERS") and not env.get("TELEGRAM_HOME_CHANNEL"):
    env["TELEGRAM_HOME_CHANNEL"] = env["TELEGRAM_ALLOWED_USERS"].split(",")[0].strip()
with open(path, "w", encoding="utf-8") as f:
    for k in sorted(env):
        f.write(f"{k}={env[k]}\n")
os.chmod(path, 0o600)
PY

echo "[entrypoint] $ASSISTANT_NAME · модель: $(python3 "$SEED/tools/switch_model.py" status --short 2>/dev/null || echo '?') · память: Hindsight · браузер: $([ -n "${CAMOFOX_URL:-}" ] && echo Camofox || echo нет) · Perplexity: $([ -n "${PERPLEXITY_API_KEY:-}" ] && echo да || echo нет) · Google: $([ -f "$HERMES_HOME/google_client_secret.json" ] && echo приложение есть || echo не подключён)"

if [ "$#" -gt 0 ]; then
  exec "$@"
fi
export TELEGRAM_HOME_CHANNEL="${TELEGRAM_HOME_CHANNEL:-${TELEGRAM_ALLOWED_USERS%%,*}}"
: "${TELEGRAM_BOT_TOKEN:?нужен TELEGRAM_BOT_TOKEN (впишите в .env)}"
: "${TELEGRAM_ALLOWED_USERS:?нужен TELEGRAM_ALLOWED_USERS — ваш Telegram ID (впишите в .env)}"
echo "[entrypoint] старт шлюза (HERMES_HOME=$HERMES_HOME, рабочая папка $WORKSPACE)"
exec hermes gateway run
