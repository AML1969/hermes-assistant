#!/usr/bin/env bash
# Управление ассистентом. ./assistant.sh help — список команд.
set -euo pipefail
cd "$(dirname "$0")"
C=hermes-assistant
say() { printf '%s\n' "$*"; }
die() { printf '❌ %s\n' "$*" >&2; exit 1; }
envset() { # KEY VALUE — записать/заменить строку в .env (права 600)
  umask 077; touch .env
  { grep -vE "^$1=" .env || true; [ -n "$2" ] && echo "$1=$2"; } > .env.new; mv .env.new .env; chmod 600 .env
}
running() { docker ps --format '{{.Names}}' | grep -qx "$C"; }

case "${1:-help}" in
  status)
    docker compose ps
    running && docker exec "$C" switch-model status || true ;;
  logs)    docker compose logs --tail "${2:-80}" -f assistant ;;
  restart) docker compose restart assistant ;;
  stop)    docker compose down ;;
  start)   docker compose up -d ;;
  update)
    git pull --ff-only
    docker compose up -d --build
    say "✅ обновлено. Новые правила личности — после /new в чате." ;;

  model)   shift; docker exec "$C" switch-model "${@:-status}" ;;

  apply)
    # пересобрать личность после правки data/hermes/assistant/*.md (ROLE.md, USER.md, WELCOME.md, assistant.yaml)
    docker exec "$C" sh -c 'mkdir -p /root/.hermes/assistant && for f in ROLE.md USER.md WELCOME.md WELCOME.ty.md assistant.yaml; do
      [ -f /root/.hermes/assistant/$f ] || cp /opt/hermes-seed/assistant/$f /root/.hermes/assistant/$f; done
      cp /root/.hermes/SOUL.md /root/.hermes/SOUL.md.bak-$(date +%Y%m%d-%H%M%S) && python3 /opt/hermes-seed/render_seed.py'
    docker compose restart assistant
    say "✅ личность пересобрана. Правьте data/hermes/assistant/*.md и снова ./assistant.sh apply. В чате — /new." ;;

  perplexity)
    read -r -s -p "🔎 Ключ Perplexity (https://www.perplexity.ai/settings/api), Enter — убрать: " k; echo
    envset PERPLEXITY_API_KEY "$k"
    docker compose up -d assistant
    say "✅ Perplexity $([ -n "$k" ] && echo подключён || echo отключён). В чате — /new." ;;

  google)
    F="${2:-}"
    if [ -z "$F" ]; then cat <<'TXT'
Google (почта, Диск, Календарь, Документы, Таблицы) — один раз создать своё приложение Google:

1. https://console.cloud.google.com/ → новый проект.
2. «APIs & Services → Library»: включить Gmail API, Google Drive API, Google Calendar API,
   Google Sheets API, Google Docs API, People API.
3. «OAuth consent screen»: тип External, заполнить имя и почту; добавить себя в Test users.
   Чтобы вход не слетал каждые 7 дней — нажать «Publish app» (статус In production).
4. «Credentials → Create credentials → OAuth client ID», тип **Desktop app** → скачать JSON.
5. Положить файл на эту машину и выполнить:   ./assistant.sh google /путь/к/client_secret.json
6. Написать боту: «подключи Google» — он сам пришлёт ссылку для входа и примет код.
TXT
      exit 0; fi
    [ -f "$F" ] || die "нет файла $F"
    grep -q '"installed"' "$F" || say "⚠️ похоже, это не Desktop-клиент (нет ключа \"installed\") — бот может не принять"
    install -m 600 "$F" data/hermes/google_client_secret.json
    docker compose restart assistant
    say "✅ файл приложения Google на месте. Напишите боту: «подключи Google»." ;;

  browser)
    case "${2:-}" in
      on)
        k="$(grep -E '^CAMOFOX_API_KEY=' .env | cut -d= -f2- || true)"; k="${k:-$(openssl rand -hex 32)}"
        p="$(grep -E '^CAMOFOX_VNC_PASSWORD=' .env | cut -d= -f2- || true)"; p="${p:-$(openssl rand -hex 8)}"
        case "$(uname -m)" in aarch64|arm64) a=arm64;; *) a=amd64;; esac
        envset COMPOSE_PROFILES browser; envset CAMOFOX_URL http://camofox:9377; envset CAMOFOX_API_KEY "$k"
        envset CAMOFOX_USER_ID assistant; envset CAMOFOX_VNC_PASSWORD "$p"; envset CAMOFOX_ARCH "$a"
        mkdir -p data/camofox; docker compose up -d --build
        say "✅ браузер включён. В чате — /new." ;;
      off)
        docker compose stop camofox 2>/dev/null || true; docker compose rm -f camofox 2>/dev/null || true
        for v in COMPOSE_PROFILES CAMOFOX_URL CAMOFOX_USER_ID; do envset "$v" ""; done
        docker compose up -d assistant; say "✅ браузер выключен (профиль сайтов в data/camofox сохранён)." ;;
      *) say "./assistant.sh browser on|off" ;;
    esac ;;

  login)
    # Разовый вход на сайт в профиле браузера бота (пароль вводите вы, не бот):
    #   1) ./assistant.sh login https://сайт/вход   2) открыть noVNC и войти руками   3) ./assistant.sh login --save
    grep -q '^CAMOFOX_URL=' .env || die "браузер выключен: ./assistant.sh browser on"
    K="$(grep -E '^CAMOFOX_API_KEY=' .env | cut -d= -f2-)"; KA=hermes-assistant-login-keepalive
    if [ "${2:-}" = "--save" ]; then
      docker rm -f "$KA" >/dev/null 2>&1 || true
      docker exec -e K="$K" "$C" python3 -c '
import os, urllib.request
r = urllib.request.Request("http://camofox:9377/sessions/assistant", method="DELETE", headers={"Authorization": "Bearer " + os.environ["K"]})
print("✅ вход сохранён" if urllib.request.urlopen(r, timeout=60).status < 300 else "ошибка")'
      exit 0
    fi
    URL="${2:?укажите адрес страницы входа: ./assistant.sh login https://сайт/login}"
    docker rm -f "$KA" >/dev/null 2>&1 || true
    TAB="$(docker exec -e K="$K" -e URL="$URL" "$C" python3 -c '
import json, os, urllib.request
r = urllib.request.Request("http://camofox:9377/tabs", method="POST", headers={"Authorization": "Bearer " + os.environ["K"], "Content-Type": "application/json"},
    data=json.dumps({"userId": "assistant", "sessionKey": "login", "url": os.environ["URL"]}).encode())
d = json.load(urllib.request.urlopen(r, timeout=60)); print(d.get("tabId") or d.get("id"))')"
    # держим вкладку открытой до 45 минут (Camofox закрывает простаивающие вкладки через 5 минут)
    docker run -d --rm --name "$KA" --network container:"$C" -e K="$K" -e TAB="$TAB" --entrypoint python3 hermes-assistant:2.0 -c '
import os, time, urllib.request
for _ in range(22):
    try:
        urllib.request.urlopen(urllib.request.Request("http://camofox:9377/tabs/%s/snapshot?userId=assistant" % os.environ["TAB"],
            headers={"Authorization": "Bearer " + os.environ["K"]}), timeout=30)
    except Exception: pass
    time.sleep(120)' >/dev/null
    say "1) Откройте noVNC: на этой машине http://localhost:6080/vnc.html"
    say "   с другого компьютера — туннель: ssh -N -L 6080:127.0.0.1:6080 <пользователь>@<сервер>, потом тот же адрес"
    say "   пароль noVNC: $(grep -E '^CAMOFOX_VNC_PASSWORD=' .env | cut -d= -f2-)"
    say "2) Войдите на сайт руками (почтой и паролем, не через «Войти с Google»)."
    say "3) Когда готово: ./assistant.sh login --save" ;;

  backup)
    f="backup-$(date +%Y%m%d-%H%M%S).tgz"
    docker compose stop assistant
    tar czf "$f" .env data
    docker run --rm -v "$(basename "$PWD")_hindsight-pg0:/v:ro" -v "$PWD:/b" alpine tar czf "/b/${f%.tgz}-memory.tgz" -C /v .
    docker compose start assistant
    chmod 600 "$f" "${f%.tgz}-memory.tgz"; say "✅ $f и ${f%.tgz}-memory.tgz (в них ключи — храните бережно)" ;;

  help|*)
    cat <<'TXT'
./assistant.sh status              что запущено, какая модель
./assistant.sh logs [N]            логи бота (Ctrl+C — выйти)
./assistant.sh restart | stop | start
./assistant.sh update              git pull + пересборка (данные не трогаются)
./assistant.sh model [команда]     модели OpenAI: status | list | set <модель> [--effort high] | effort <уровень> | reset
./assistant.sh apply               пересобрать личность из data/hermes/assistant/*.md
./assistant.sh perplexity          подключить / убрать ключ Perplexity
./assistant.sh google [файл.json]  подключить Google (без файла — инструкция)
./assistant.sh browser on|off      браузер Camofox
./assistant.sh login <url> | --save  разовый вход на сайт в браузере бота
./assistant.sh backup              архив .env + data + память
TXT
    ;;
esac
