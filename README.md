# hermes-assistant — личный ассистент в Telegram на ключе OpenAI

Готовый личный ассистент на [Hermes Agent](https://github.com/NousResearch/hermes-agent) 0.21.5
(Nous Research) в Docker. Тот же движок, что у наших рабочих ботов (документы, память, фоновые задачи,
браузер), только общий, а не под одну профессию, и целиком на OpenAI. Для старта нужны ключ OpenAI и
токен Telegram-бота; Google, Perplexity, браузер и любые другие сервисы подключаются, когда захотите.

## Что умеет

| | |
|---|---|
| 🧠 Модель | **GPT-6 Luna**, усилие `medium`; запасная — GPT-6 Sol. Все вспомогательные задачи тоже на OpenAI |
| 🔀 Смена модели | голосом или текстом: «переключись на Sol», «думай глубже», «верни как было» — любая модель OpenAI, доступная ключу |
| 🗂 Память Hindsight | долговременная векторная память (отдельный контейнер, эмбеддинги OpenAI): сама запоминает важное из разговоров и находит по смыслу; «Запомни: …» |
| 📄 Документы | справки и отчёты в **PDF** (свой макет) и **Word**, таблицы **Excel**, презентации; читает присланные PDF, Word, Excel, сканы (OCR) |
| 🖼 Картинки | создание и правка изображений через OpenAI тем же ключом |
| 📷 Фото | видит фото сама, читает мелкий текст (увеличение + OCR) |
| 🎙 Голос | голосовые распознаются OpenAI, ответ голосом — `/voice` |
| 🌐 Интернет | поиск и чтение страниц без платных ключей; правила проверки ссылок и фактов |
| ⏳ Фоновые задачи | долгую работу уводит в фон, присылает статусы, «стоп» — останавливает; сторож лимитов по времени и деньгам |
| ⏰ Напоминания | задачи по расписанию |
| 🧭 Карты, YouTube, глубокое исследование | навыки maps, youtube-content, deep-research и др. |
| 🔒 Доступ | только Telegram ID из белого списка; в группах — по @упоминанию |

**Подключается потом, по желанию** (`./assistant.sh …`):

| | |
|---|---|
| 📬 Google | почта, Диск, Календарь, Документы, Таблицы — `./assistant.sh google` |
| 🔎 Perplexity | точный поиск со ссылками (цены, расписания, курсы) — `./assistant.sh perplexity` |
| 🦊 Браузер Camofox | сайты с JavaScript и с вашим логином — `./assistant.sh browser on`, затем `./assistant.sh login <адрес>` |
| 🔌 Всё остальное | MCP-серверы, ключи других сервисов, свои навыки — штатно через Hermes (ниже) |

## Что нужно

- Linux-сервер или любая машина с **Docker Engine и `docker compose` v2**; **4 ГБ RAM** (с браузером — 6 ГБ), 15 ГБ диска.
  Входящие порты не нужны: бот сам ходит в Telegram.
- **Ключ OpenAI** — https://platform.openai.com/api-keys (на счёте должны быть деньги).
- **Бот в Telegram** — создать у [@BotFather](https://t.me/BotFather) (`/newbot`), взять токен.
- **Ваш Telegram ID** — узнать у [@userinfobot](https://t.me/userinfobot).

## Установка

```bash
git clone https://github.com/AML1969/hermes-assistant.git
cd hermes-assistant
./install.sh
```

Скрипт спросит ключ OpenAI и токен бота (проверит их живыми запросами), ваш ID, как зовут вас и
ассистента, «ты» или «Вы», часовой пояс и язык голосовых. Потом предложит сразу подключить Perplexity
и браузер — Enter, чтобы отложить. Запишет `.env` (права 600), соберёт образ (первый раз 10–15 минут)
и запустит. Дальше напишите боту в Telegram `/start`.

Без скрипта: `cp .env.example .env`, заполнить, `docker compose up -d --build`.

### Windows

Работает через WSL2 и Docker Desktop:

1. Установить WSL с Ubuntu: в PowerShell от администратора `wsl --install`, перезагрузиться.
2. Установить [Docker Desktop](https://www.docker.com/products/docker-desktop/) и в настройках включить
   *Settings → Resources → WSL integration → Ubuntu*; там же *Resources → Memory* — не меньше 4 ГБ.
3. Открыть терминал **Ubuntu** (не PowerShell) и выполнить те же три команды установки.
   Клонировать внутри Ubuntu (в `~`), а не в папку Windows.

Бот работает, пока включён компьютер и запущен Docker Desktop. Круглые сутки — на недорогом Linux-сервере (VPS).

## Управление

```bash
./assistant.sh              # список команд
./assistant.sh status       # что запущено, какая модель
./assistant.sh logs         # логи бота
./assistant.sh restart
./assistant.sh update       # git pull + пересборка; данные и память не трогаются
./assistant.sh backup       # архив .env, data/ и памяти
```

Консоль Hermes с тем же профилем, что у бота: `docker compose exec assistant hermes`.

## Модели

По умолчанию `gpt-6-luna`, усилие `medium`; если она не отвечает — `gpt-6-sol`.

- **Боту голосом или текстом**: «переключись на GPT-6 Sol», «поставь Astra и думай глубже», «верни как было», «какие модели есть?»;
- **командой в чате**: `/model gpt-6-sol` (только этот разговор) или `/model gpt-6-sol --global`;
- **с сервера**: `./assistant.sh model set gpt-6-sol --effort high`, `./assistant.sh model list`.

Новая модель работает со следующего сообщения.

## Подключения

**Perplexity.** Ключ — https://www.perplexity.ai/settings/api, затем `./assistant.sh perplexity`.
Без него бот ищет через встроенный поиск и подтверждает цифры по первоисточникам.

**Google.** `./assistant.sh google` покажет шаги: своё приложение в Google Cloud (тип *Desktop app*,
шесть API, статус *In production*, чтобы вход не слетал раз в неделю), скачанный JSON —
`./assistant.sh google client_secret.json`. Потом написать боту «подключи Google»: он пришлёт ссылку
входа и сам примет код.

**Браузер Camofox** (Firefox с защитой от антибот-проверок, отдельный контейнер; собирается из
[jo-inc/camofox-browser](https://github.com/jo-inc/camofox-browser)): `./assistant.sh browser on`.
Чтобы бот работал на сайте под вашим логином — один раз войти руками:
`./assistant.sh login https://сайт/login`, открыть noVNC (адрес и пароль скрипт покажет), войти,
затем `./assistant.sh login --save`. Пароли бот не видит и не вводит.

**Остальное** — штатно, документация Hermes: https://hermes-agent.nousresearch.com/docs
- ключи других сервисов и провайдеров — строкой в `.env`, затем `docker compose up -d`;
- MCP-серверы — раздел `mcp_servers` в `data/hermes/config.yaml`, затем `./assistant.sh restart`;
- навыки — `data/hermes/skills/<категория>/<имя>/SKILL.md` или `hermes skills` в консоли.

## Характер и правила

Личность собирается из частей (`seed/soul-parts/`) и ваших файлов:

```
data/hermes/assistant/ROLE.md         кто он по роли (по умолчанию — универсальный ассистент)
data/hermes/assistant/USER.md         пара строк о вас
data/hermes/assistant/assistant.yaml  тон, длина ответов
data/workspace/knowledge/             ваши материалы: заметки, таблицы, PDF
```

После правки: `./assistant.sh apply`, затем `/new` в чате. (Первый `apply` скопирует заготовки в
`data/hermes/assistant/`, если их там ещё нет.) В правилах уже есть: проверка ссылок перед отправкой,
поиск для всего, что могло измениться, пометки «подтверждено / предположение», черновик перед
любым действием наружу, честная граница «я не юрист / врач / финансовый советник».

## Фоновые задачи

Долгие задачи бот запускает фоном (до двух одновременно) и пишет статус каждые 5 минут.
Сторож останавливает задачу через 30 минут или при расходе больше $3, предупреждает на 15-й минуте,
суточный предел — $10. «Стоп» в чате — остановить. Пределы — `data/hermes/bg.json`.

## Где что лежит

```
.env                     ключи и токены (не в git)
data/hermes/config.yaml  настройки Hermes — перечитываются на каждом сообщении
data/hermes/SOUL.md      собранная личность (правьте части через apply, а не этот файл)
data/hermes/skills/      навыки (ваши и из образа)
data/workspace/          файлы, которые делает ассистент; knowledge/ — ваши материалы
data/camofox/            профиль браузера (если включён)
том hindsight-pg0        долговременная память (Postgres внутри контейнера hindsight)
```

## Что внутри

- Образ на `python:3.12-slim`: Hermes Agent **0.21.5** (тег `v2026.9.24`) с extras
  `messaging, voice, vision, google, mcp`; pandoc, LibreOffice, WeasyPrint, Tesseract (rus/ukr/eng), Node 22.
- Патчи к Hermes (`seed/patches/`, порядок — `patches.txt`): приветствие на `/start`, оформление
  Telegram (rich-сообщения, карусели), без «(empty)» в потоковых ответах, русские сообщения о лимите
  файлов, кавычки в описаниях навыков; сторож фоновых задач (`seed/patches/bg/`).
- Плагины: `hindsight` (память), `web_direct` (чтение страниц без платного сервиса).
- `mkdoc` — PDF/DOCX из Markdown; навыки документов, OCR, таблиц, картинок, карт, исследования.
- [Hindsight](https://github.com/vectorize-io/hindsight) 0.10.2 (Vectorize) — сервер памяти, на том же ключе OpenAI.

## Безопасность

- Бот отвечает только ID из `TELEGRAM_ALLOWED_USERS`.
- Агент выполняет команды в своём контейнере (root внутри контейнера). Не монтируйте туда лишнего.
- Опасные команды согласуются отдельно (`approvals.mode: smart`).
- `.env` и `data/` в `.gitignore`. noVNC браузера слушает только `127.0.0.1`.

## Лицензия

Файлы этой заготовки — MIT. Hermes Agent — MIT (Nous Research). Hindsight — MIT (Vectorize).
Camofox — MIT (jo-inc). Сторонние навыки — по лицензиям в их папках.
