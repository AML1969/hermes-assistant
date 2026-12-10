#!/usr/bin/env bash
# Установка hermes-assistant 2.0. Спрашивает ключ OpenAI, токен бота, ваш Telegram ID и пару настроек,
# по желанию — Perplexity и браузер; проверяет ключи живыми запросами, пишет .env (600), собирает и запускает.
# Повторный запуск безопасен: введённое раньше можно оставить (Enter). Google подключается позже: ./assistant.sh google
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '%s\n' "$*"; }
die() { printf '❌ %s\n' "$*" >&2; exit 1; }
command -v docker >/dev/null || die "нет docker — поставьте Docker Engine (Linux) или Docker Desktop (Windows/macOS)"
docker compose version >/dev/null 2>&1 || die "нет плагина docker compose (v2)"
command -v curl >/dev/null || die "нет curl"
command -v openssl >/dev/null || die "нет openssl"

old() { [ -f .env ] && grep -E "^$1=" .env | head -1 | cut -d= -f2- || true; }
secret() { # имя подсказка [необязательный=1]
  local cur val; cur="$(old "$1")"
  if [ -n "$cur" ]; then read -r -s -p "$2 [Enter — оставить прежний]: " val
  else read -r -s -p "$2: " val; fi
  echo >&2; val="${val:-$cur}"
  [ -n "$val" ] || [ "${3:-0}" = 1 ] || die "$1 не может быть пустым"
  printf '%s' "$val"
}
plain() { # имя подсказка дефолт
  local cur val; cur="$(old "$1")"; cur="${cur:-$3}"
  read -r -p "$2 [${cur}]: " val; printf '%s' "${val:-$cur}"
}
yesno() { # подсказка дефолт(y/n)
  local a; read -r -p "$1 [$2]: " a; a="${a:-$2}"; case "$a" in y|Y|д|Д|yes|да) return 0;; *) return 1;; esac
}

say "🔧 Установка личного ассистента (Hermes Agent + OpenAI, движок Vasari)"
say ""
OPENAI_API_KEY="$(secret OPENAI_API_KEY '🔑 Ключ OpenAI (ввод скрыт)')"
code="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${OPENAI_API_KEY}" https://api.openai.com/v1/models/gpt-6-luna || true)"
case "$code" in
  200) say "   ✅ ключ OpenAI работает, gpt-6-luna доступна";;
  401) die "OpenAI ответил 401 — ключ неверный";;
  404) say "   ⚠️ ключ работает, но gpt-6-luna ему недоступна — после установки: ./assistant.sh model list";;
  *)   say "   ⚠️ не удалось проверить ключ (HTTP $code) — продолжаю";;
esac

TELEGRAM_BOT_TOKEN="$(secret TELEGRAM_BOT_TOKEN '🤖 Токен бота от @BotFather (ввод скрыт)')"
me="$(curl -s "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getMe" || true)"
printf '%s' "$me" | grep -q '"ok":true' || die "Telegram не принял токен (getMe)"
say "   ✅ бот: @$(printf '%s' "$me" | sed -E 's/.*"username":"([^"]+)".*/\1/')"
TELEGRAM_ALLOWED_USERS="$(plain TELEGRAM_ALLOWED_USERS '👤 Ваш Telegram ID (узнать у @userinfobot; несколько — через запятую)' '')"
printf '%s' "$TELEGRAM_ALLOWED_USERS" | grep -Eq '^[0-9]+(,[0-9]+)*$' || die "ID — только цифры (через запятую)"

say ""
ASSISTANT_NAME="$(plain ASSISTANT_NAME '🪪 Как назвать ассистента' 'Ассистент')"
USER_NAME="$(plain USER_NAME '🙋 Ваше имя (как к вам обращаться)' '')"
[ -n "$USER_NAME" ] || die "имя нужно — ассистент будет так к вам обращаться"
FORMALITY="$(plain FORMALITY '💬 На «ты» или на «Вы»' 'ты')"
TZ_DEF="$(cat /etc/timezone 2>/dev/null || timedatectl show -p Timezone --value 2>/dev/null || echo Europe/Kyiv)"
TZ_VAL="$(plain TZ '🕐 Часовой пояс' "$TZ_DEF")"
VOICE_LANGUAGE="$(plain VOICE_LANGUAGE '🎙 Язык голосовых (ru, uk, en; пусто = авто)' 'ru')"

say ""
say "Дополнительно (всё можно включить и потом):"
PERPLEXITY_API_KEY="$(secret PERPLEXITY_API_KEY '🔎 Ключ Perplexity для точного поиска (Enter — пропустить)' 1)"
BROWSER_DEF=y; [ -f .env ] && ! grep -q '^COMPOSE_PROFILES=browser' .env && BROWSER_DEF=n
if yesno '🦊 Браузер Camofox (сайты за Cloudflare и со входом; +1,5 ГБ памяти, сборка +10 минут)? y/n' "$BROWSER_DEF"; then
  BROWSER=1; CAMOFOX_API_KEY="$(old CAMOFOX_API_KEY)"; CAMOFOX_API_KEY="${CAMOFOX_API_KEY:-$(openssl rand -hex 32)}"
  CAMOFOX_VNC_PASSWORD="$(old CAMOFOX_VNC_PASSWORD)"; CAMOFOX_VNC_PASSWORD="${CAMOFOX_VNC_PASSWORD:-$(openssl rand -hex 8)}"
  case "$(uname -m)" in aarch64|arm64) CAMOFOX_ARCH=arm64;; *) CAMOFOX_ARCH=amd64;; esac
else BROWSER=0; fi

umask 077
KEEP='^(OPENAI_API_KEY|TELEGRAM_BOT_TOKEN|TELEGRAM_ALLOWED_USERS|ASSISTANT_NAME|USER_NAME|USER_ADDRESS|FORMALITY|TZ|VOICE_LANGUAGE|LANGUAGE|PERPLEXITY_API_KEY|COMPOSE_PROFILES|CAMOFOX_[A-Z_]+)='
{
  echo "OPENAI_API_KEY=${OPENAI_API_KEY}"
  echo "TELEGRAM_BOT_TOKEN=${TELEGRAM_BOT_TOKEN}"
  echo "TELEGRAM_ALLOWED_USERS=${TELEGRAM_ALLOWED_USERS}"
  echo "ASSISTANT_NAME=${ASSISTANT_NAME}"
  echo "USER_NAME=${USER_NAME}"
  echo "USER_ADDRESS=${USER_NAME%% *}"
  echo "FORMALITY=${FORMALITY}"
  echo "LANGUAGE=ru"
  echo "TZ=${TZ_VAL}"
  echo "VOICE_LANGUAGE=${VOICE_LANGUAGE}"
  [ -n "$PERPLEXITY_API_KEY" ] && echo "PERPLEXITY_API_KEY=${PERPLEXITY_API_KEY}"
  if [ "$BROWSER" = 1 ]; then
    echo "COMPOSE_PROFILES=browser"
    echo "CAMOFOX_URL=http://camofox:9377"
    echo "CAMOFOX_API_KEY=${CAMOFOX_API_KEY}"
    echo "CAMOFOX_USER_ID=assistant"
    echo "CAMOFOX_VNC_PASSWORD=${CAMOFOX_VNC_PASSWORD}"
    echo "CAMOFOX_ARCH=${CAMOFOX_ARCH}"
  fi
  [ -f .env ] && grep -vE "$KEEP" .env || true
} > .env.new
mv .env.new .env && chmod 600 .env
say "   ✅ .env записан (права 600)"

mkdir -p data/hermes data/workspace data/camofox
say ""
say "🏗  Собираю (первый раз 10–20 минут)…"
docker compose build
docker compose up -d
say ""
say "⏳ Жду запуска (первый раз — до 4 минут: поднимается память)…"
for i in $(seq 1 80); do
  if docker compose logs --no-color assistant 2>/dev/null | grep -qiE 'connected to telegram'; then
    say "✅ ${ASSISTANT_NAME} запущен. Напишите вашему боту в Telegram и нажмите Start."
    say ""
    say "   Управление:   ./assistant.sh help"
    say "   Google:       ./assistant.sh google   (когда захотите)"
    [ -z "$PERPLEXITY_API_KEY" ] && say "   Perplexity:   ./assistant.sh perplexity   (когда захотите)"
    exit 0
  fi
  sleep 3
done
say "⚠️ Не увидел подключения к Telegram за 4 минуты. Логи: ./assistant.sh logs"
