# hermes-assistant — личный ассистент в Telegram на одном ключе OpenAI

Чистая заготовка ассистента на [Hermes Agent](https://github.com/NousResearch/hermes-agent) 0.21.5
(Nous Research) в Docker. Без Google, без памяти на внешних сервисах, без лишних интеграций:
поставили, ввели ключ OpenAI и токен бота, пишете или говорите боту. Всё остальное подключаете сами.

**Что умеет сразу**

| | |
|---|---|
| 🧠 Модель | **GPT-6 Luna**, усилие `medium` (дёшево: $0,10 / $0,50 за 1 млн токенов) |
| 🔀 Смена модели | голосом или текстом: «переключись на Sol», «думай глубже», «какая сейчас модель» — любая модель OpenAI, доступная ключу |
| 🎙 Голосовые | распознаются через OpenAI (`gpt-4o-mini-transcribe`), ответ голосом — `/voice` |
| 🖼 Фото и файлы | модель видит фото сама; PDF и тексты читает |
| 🌐 Интернет | поиск (DuckDuckGo) и чтение страниц без платных ключей |
| 💻 Терминал | команды и скрипты внутри своего контейнера |
| 🗂 Память | встроенная память Hermes (факты о владельце, договорённости) |
| ⏰ Напоминания | задачи по расписанию (cron Hermes) |
| 🔒 Доступ | только Telegram ID из белого списка; в группах — только по @упоминанию |

## Что нужно

- Linux-сервер (или любая машина) с **Docker Engine и плагином `docker compose` v2**; 2 ГБ RAM, 5 ГБ диска.
  Входящие порты не нужны: бот сам ходит в Telegram.
- **Ключ OpenAI** — https://platform.openai.com/api-keys (на счёте должны быть деньги).
- **Бот в Telegram** — создать у [@BotFather](https://t.me/BotFather) (`/newbot`), взять токен.
- **Ваш Telegram ID** — узнать у [@userinfobot](https://t.me/userinfobot).

## Установка

```bash
git clone <адрес этого репозитория> hermes-assistant
cd hermes-assistant
./install.sh
```

Скрипт спросит ключ OpenAI, токен бота, ваш ID, часовой пояс и язык голосовых. Ключ и токен он
проверит живыми запросами, запишет в `.env` (права 600), соберёт образ (первый раз 5–10 минут) и
запустит контейнер. Дальше напишите боту в Telegram.

Без скрипта: `cp .env.example .env`, заполнить, `docker compose up -d --build`.

### Windows

Работает через WSL2 и Docker Desktop:

1. Установить WSL с Ubuntu: в PowerShell от администратора `wsl --install`, перезагрузиться.
2. Установить [Docker Desktop](https://www.docker.com/products/docker-desktop/) и в настройках включить
   *Settings → Resources → WSL integration → Ubuntu*.
3. Открыть терминал **Ubuntu** (не PowerShell) и выполнить те же три команды установки.
   Клонировать именно внутри Ubuntu (в `~`), а не в папку Windows: так скрипты не получат
   виндовые переводы строк и диск будет быстрее.

Бот работает, пока включён компьютер и запущен Docker Desktop. Чтобы он был на связи круглые сутки,
лучше поставить его на недорогой Linux-сервер (VPS).

## Управление

```bash
docker compose logs -f                              # логи
docker compose restart                              # перезапуск
docker compose down                                 # остановить
docker compose exec assistant switch-model status   # какая модель сейчас
docker compose exec assistant hermes doctor         # самопроверка Hermes
docker compose exec assistant hermes                # консоль Hermes (тот же профиль, что у бота)
```

Обновить заготовку: `git pull && docker compose up -d --build`. Данные в `data/` при этом не трогаются;
если в новой версии образа другая версия Hermes, при старте делается бэкап и миграция конфига.

## Модели

По умолчанию — `gpt-6-luna` с усилием `medium`; если она не отвечает, бот сам переходит на `gpt-6-sol`.

Сменить модель:
- **голосом или текстом боту**: «переключись на GPT-6 Sol», «поставь Astra и думай глубже»,
  «верни как было», «какие модели есть?» — бот сам выполнит `switch-model`;
- **командой в чате**: `/model gpt-6-sol` (только текущий разговор) или `/model gpt-6-sol --global`;
- **с сервера**: `docker compose exec assistant switch-model set gpt-6-sol --effort high`.

Список моделей, доступных ключу: `docker compose exec assistant switch-model list`.
Новая модель работает со следующего сообщения, перезапуск не нужен.

## Где что лежит

```
.env                     ключи и токены (не в git)
data/hermes/config.yaml  настройки Hermes — перечитываются на каждом сообщении
data/hermes/SOUL.md      личность и правила ассистента — правьте под себя, затем /new в чате
data/hermes/memories/    память о владельце
data/hermes/skills/      навыки (ваши и из образа)
data/workspace/          файлы, которые делает ассистент
seed/                    заводские настройки, из которых собирается первый запуск
```

`SOUL.md`, `AGENTS.md` и список навыков фиксируются в начале разговора: после правки отправьте боту `/new`.

## Как подключать своё

Всё штатными средствами Hermes, документация: https://hermes-agent.nousresearch.com/docs

- **Ключи других сервисов** (Anthropic, Perplexity, ElevenLabs…) — строкой в `.env`, затем
  `docker compose up -d` (контейнер пересоздастся). Модели других провайдеров — в `model` /
  `fallback_providers` в `data/hermes/config.yaml`.
- **MCP-серверы** — раздел `mcp_servers` в `data/hermes/config.yaml`, затем `docker compose restart`.
- **Google (почта, календарь, диск)** — встроенный навык Google Workspace Hermes: попросите бота
  «подключи Google» или смотрите документацию Hermes; понадобится свой OAuth-клиент в Google Cloud.
- **Навыки** — папка `data/hermes/skills/<категория>/<имя>/SKILL.md` или каталог навыков Hermes
  (`hermes skills` в консоли).
- **Голосовые ответы по умолчанию**, другой голос, локальное распознавание — разделы `tts` / `stt` конфига.

## Что внутри образа

- `python:3.12-slim` + ffmpeg, git, ripgrep, poppler-utils.
- Hermes Agent **0.21.5** (тег `v2026.9.24`), editable-install из клона тега, extras
  `messaging, voice, vision, mcp`.
- Пять небольших патчей к Hermes (`seed/patches/`, порядок — `patches.txt`), проверены в работе:
  без «(empty)» в потоковых ответах, русские сообщения о лимите файлов, оформление Telegram
  (rich-сообщения и карусели), отправка rich-сообщений из CLI, кавычки в описаниях навыков.
- Плагин `web_direct` — чтение веб-страниц без платного сервиса.
- Навык `model-switch` и команда `switch-model`.

## Безопасность

- Бот отвечает только ID из `TELEGRAM_ALLOWED_USERS`.
- Агент выполняет команды в своём контейнере с правами root внутри контейнера. Не монтируйте
  в контейнер то, к чему не хотите давать ему доступ.
- Опасные команды Hermes согласует отдельно (`approvals.mode: smart`).
- `.env` и `data/` в `.gitignore` — ключи и переписка в репозиторий не попадают.

## Лицензия

Hermes Agent — MIT (Nous Research). Файлы этой заготовки — MIT.
