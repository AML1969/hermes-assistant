#!/usr/bin/env python3
# PASPARTU 3.0 — hermes-agent 0.21.5 (git tag v2026.9.24)
# rich_v9_send_cli.py — rich для standalone-отправок (идемпотентный патч Hermes)
#
# ПРОБЛЕМА (12.07.2026, актуальна и в 0.21.5 — проверено 07.10.2026): всё,
# что уходит МИМО живого адаптера gateway — `hermes send`
# (hermes_cli/send_cmd.py), cron-джобы (standalone-лейн доставки), скрипты,
# карточки task-tracker, kanban-нотификатор и MCP-сервер — идёт через
# _send_telegram, а он шлёт sendMessage с parse_mode=MarkdownV2. Итог:
# таблицы/заголовки ломаются, длинный текст режется на куски по 4096.
#
# ПРОВЕРКА 0.21.5: tools/send_message_tool.py распилен — все платформенные
# отправители уехали в tools/send_message_senders.py, _send_telegram теперь
# там (senders.py:258), send_message_tool.py его только реимпортирует (:19).
# Нативный rich (sendRichMessage, opt-in platforms.telegram.extra.rich_messages)
# по-прежнему живёт ТОЛЬКО в plugins/platforms/telegram/adapter.py::send()
# (adapter.py:1347-1574); в senders.py слова «rich» нет вообще, а
# _send_to_platform для Telegram сворачивает напрямую в _send_telegram
# (send_message_tool.py:698-701). Патч по-прежнему нужен.
#
# РЕТАРГЕТ: старый якорь (`from telegram import Bot` / `ParseMode` внутри try)
# исчез — импорты ушли в хелперы _telegram_bot/_telegram_format. Новый якорь —
# первая строка тела _send_telegram:
#     try:
#         formatted, send_parse_mode, _has_html = _telegram_format(message)
# (ровно 1 вхождение, senders.py:260-261). Вставка — перед ним, в самом начале
# функции, как и раньше. Тело блока без изменений: пробуем Bot API 10.1
# sendRichMessage (rich_message.markdown — GFM-суперсет, до 32768 символов);
# при любой осечке (медиа, HTML-текст, не-числовой chat_id, HTTP-ошибка,
# HERMES_RICH_MESSAGES=0) — тихо проваливаемся в штатный путь ниже.
# HTML-сообщения не перехватываем: _telegram_format сам шлёт их parse_mode=HTML.
# Нужные имена (re, os, logger, _sanitize_error_text) есть в senders.py —
# скрипт это проверяет.
#
# Идемпотентно: маркер "RICH v9", проверка якоря, бэкап .bak-<ts>,
# py_compile-проверка, авто-откат при ошибке.
# Путь: env HERMES_SITE_PACKAGES (если задан) имеет приоритет, иначе pipx-glob.
# Слетает при `hermes update` — включён в манифест seed/patches/patches.txt.

import glob
import os
import py_compile
import shutil
import sys
import time

REL = "tools/send_message_senders.py"
MARKER = "RICH v9"

ANCHOR = """    try:
        formatted, send_parse_mode, _has_html = _telegram_format(message)
"""

# Имена, которые использует вставка; должны существовать в целевом файле.
REQUIRED = ("\nimport re\n", "\nimport os\n", "\nlogger = logging.getLogger(", "\ndef _sanitize_error_text(")

NEW = '''    # --- RICH v9 (2026-07-12, ретаргет 0.19.0: 2026-07-31, 0.21.5: 2026-10-07) ---
    # Bot API 10.1 rich messages для standalone-пути: `hermes send`, cron
    # (standalone-лейн), скрипты, kanban/MCP. Нативный rich 0.21.5 живёт
    # только в plugins/platforms/telegram/adapter.py::send() (гейтвей-ответы),
    # а здесь markdown уезжал сырым MarkdownV2. Пробуем rich; при осечке —
    # штатный путь ниже. HTML-сообщения не трогаем: у них свой parse_mode=HTML.
    if (
        message
        and message.strip()
        and not media_files
        and "MEDIA:" not in message
        and len(message) <= 32000
        and not re.search(r'<[a-zA-Z/][^>]*>', message)
        and os.environ.get("HERMES_RICH_MESSAGES", "1").strip().lower()
        not in ("0", "false", "no")
    ):
        try:
            import httpx as _httpx

            _payload = {
                "chat_id": int(chat_id),
                "rich_message": {"markdown": message},
            }
            if thread_id is not None and str(thread_id) not in ("1", "None", ""):
                _payload["message_thread_id"] = int(thread_id)
            async with _httpx.AsyncClient(timeout=30) as _client:
                _resp = await _client.post(
                    "https://api.telegram.org/bot%s/sendRichMessage" % token,
                    json=_payload,
                )
            _data = _resp.json() if _resp.status_code == 200 else {}
            if _data.get("ok"):
                logger.info(
                    "[Telegram] rich send OK (chars=%d, msg_id=%s)",
                    len(message),
                    _data["result"]["message_id"],
                )
                return {
                    "success": True,
                    "platform": "telegram",
                    "chat_id": chat_id,
                    "message_id": str(_data["result"]["message_id"]),
                    "rich": True,
                }
            logger.warning(
                "[Telegram] rich send rejected (HTTP %s) — fallback to legacy path",
                _resp.status_code,
            )
        except Exception as _rich_err:  # noqa: BLE001 — отправка не должна падать
            logger.warning(
                "[Telegram] rich send failed (%s) — fallback to legacy path",
                _sanitize_error_text(_rich_err),
            )
    # --- /RICH v9 --------------------------------------------------------

'''


def _resolve_target() -> str:
    env = os.environ.get("HERMES_SITE_PACKAGES")
    if env:
        cand = os.path.join(env, REL)
        if not os.path.isfile(cand):
            print("FAIL: HERMES_SITE_PACKAGES задан, но %s там не найден: %s" % (REL, env))
            sys.exit(2)
        return cand
    hits = glob.glob(
        "/root/.local/share/pipx/venvs/hermes-agent/lib/python3*/site-packages/" + REL
    )
    if not hits:
        print("FAIL: %s не найден по ожидаемому pipx-пути — структура пакета изменилась (не 0.21?) или другой путь" % REL)
        sys.exit(2)
    return hits[0]


def main():
    base = _resolve_target()
    src = open(base, encoding="utf-8").read()

    if MARKER in src:
        print("rich_v9: already applied — skip")
        return 0

    if src.count(ANCHOR) != 1:
        print("rich_v9: FATAL — якорь найден %d раз (ожидался 1) — АБОРТ, изменений нет" % src.count(ANCHOR))
        return 2

    head = src.split(ANCHOR)[0]
    if "async def _send_telegram(" not in head:
        print("rich_v9: FATAL — якорь вне _send_telegram — АБОРТ, изменений нет")
        return 2
    # Якорь должен быть ПЕРВЫМ оператором _send_telegram (ближайший def перед ним).
    last_def = max(head.rfind("\ndef "), head.rfind("\nasync def "))
    if not head[last_def:].lstrip().startswith("async def _send_telegram("):
        print("rich_v9: FATAL — между def _send_telegram и якорем другая функция — АБОРТ, изменений нет")
        return 2
    for req in REQUIRED:
        if req not in src:
            print("rich_v9: FATAL — в %s нет %r (нужно вставке) — АБОРТ, изменений нет" % (REL, req.strip()))
            return 2

    bak = base + ".bak-" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns() % 10**9)
    shutil.copy2(base, bak)

    open(base, "w", encoding="utf-8").write(src.replace(ANCHOR, NEW + ANCHOR, 1))

    try:
        py_compile.compile(base, doraise=True)
    except Exception as exc:
        shutil.copy2(bak, base)
        print("rich_v9: FATAL — не компилируется, откатил: %s" % exc)
        return 3

    print("rich_v9: applied OK (backup: %s)" % bak)
    return 0


if __name__ == "__main__":
    sys.exit(main())
