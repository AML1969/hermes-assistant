#!/usr/bin/env bash
# Установка hermes-assistant: спрашивает ключ OpenAI, токен бота и ваш Telegram ID,
# проверяет их, пишет .env (права 600), собирает образ и запускает контейнер.
# Повторный запуск безопасен: уже введённые значения можно оставить (Enter).
set -euo pipefail
cd "$(dirname "$0")"

say()  { printf '%s\n' "$*"; }
die()  { printf '❌ %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null || die "нет docker — поставьте Docker Engine: https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || die "нет плагина docker compose (v2)"
command -v curl >/dev/null || die "нет curl"

old() { [ -f .env ] && grep -E "^$1=" .env | head -1 | cut -d= -f2- || true; }

ask_secret() { # имя, подсказка
  local cur val; cur="$(old "$1")"
  if [ -n "$cur" ]; then read -r -s -p "$2 [Enter — оставить прежний]: " val; else read -r -s -p "$2: " val; fi
  echo >&2; val="${val:-$cur}"; [ -n "$val" ] || die "$1 не может быть пустым"
  printf '%s' "$val"
}
ask_plain() { # имя, подсказка, дефолт
  local cur val; cur="$(old "$1")"; cur="${cur:-$3}"
  read -r -p "$2 [${cur}]: " val; printf '%s' "${val:-$cur}"
}

say "🔧 Установка личного ассистента (Hermes Agent + OpenAI)"
say ""
OPENAI_API_KEY="$(ask_secret OPENAI_API_KEY '🔑 Ключ OpenAI (ввод скрыт)')"
code="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${OPENAI_API_KEY}" https://api.openai.com/v1/models/gpt-6-luna || true)"
case "$code" in
  200) say "   ✅ ключ OpenAI работает, gpt-6-luna доступна";;
  401) die "OpenAI ответил 401 — ключ неверный";;
  404) say "   ⚠️ ключ работает, но gpt-6-luna ему недоступна — после установки выберите модель: switch-model list";;
  *)   say "   ⚠️ не удалось проверить ключ (HTTP $code) — продолжаю";;
esac

TELEGRAM_BOT_TOKEN="$(ask_secret TELEGRAM_BOT_TOKEN '🤖 Токен бота от @BotFather (ввод скрыт)')"
me="$(curl -s "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getMe" || true)"
if printf '%s' "$me" | grep -q '"ok":true'; then
  say "   ✅ бот: @$(printf '%s' "$me" | sed -E 's/.*"username":"([^"]+)".*/\1/')"
else
  die "Telegram не принял токен (getMe)"
fi

TELEGRAM_ALLOWED_USERS="$(ask_plain TELEGRAM_ALLOWED_USERS '👤 Ваш Telegram ID (узнать у @userinfobot; несколько — через запятую)' '')"
printf '%s' "$TELEGRAM_ALLOWED_USERS" | grep -Eq '^[0-9]+(,[0-9]+)*$' || die "ID — только цифры (через запятую)"
TZ_DEF="$(cat /etc/timezone 2>/dev/null || timedatectl show -p Timezone --value 2>/dev/null || echo Europe/Kyiv)"
TZ_VAL="$(ask_plain TZ '🕐 Часовой пояс' "$TZ_DEF")"
VOICE_LANGUAGE="$(ask_plain VOICE_LANGUAGE '🎙 Язык голосовых (ru, uk, en; пусто = авто)' 'ru')"

# .env: обязательные значения + всё, что владелец добавил туда сам раньше
umask 077
{
  echo "OPENAI_API_KEY=${OPENAI_API_KEY}"
  echo "TELEGRAM_BOT_TOKEN=${TELEGRAM_BOT_TOKEN}"
  echo "TELEGRAM_ALLOWED_USERS=${TELEGRAM_ALLOWED_USERS}"
  echo "TZ=${TZ_VAL}"
  echo "VOICE_LANGUAGE=${VOICE_LANGUAGE}"
  [ -f .env ] && grep -vE '^(OPENAI_API_KEY|TELEGRAM_BOT_TOKEN|TELEGRAM_ALLOWED_USERS|TZ|VOICE_LANGUAGE)=' .env || true
} > .env.new
mv .env.new .env && chmod 600 .env
say "   ✅ .env записан (права 600)"

mkdir -p data/hermes data/workspace
say ""
say "🏗  Собираю образ (первый раз 5–10 минут)…"
docker compose build
docker compose up -d
say ""
say "⏳ Жду запуска…"
for i in $(seq 1 40); do
  if docker compose logs --no-color 2>/dev/null | grep -qiE 'connected to telegram|polling'; then
    say "✅ Ассистент запущен. Напишите вашему боту в Telegram."
    say "   Логи:  docker compose logs -f"
    say "   Модель: docker compose exec assistant switch-model status"
    exit 0
  fi
  sleep 3
done
say "⚠️ Не увидел подключения к Telegram за 2 минуты. Посмотрите логи: docker compose logs --tail 100"
