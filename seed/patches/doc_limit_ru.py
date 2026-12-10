#!/usr/bin/env python3
# PASPARTU 3.0 — hermes-agent 0.21.5 (git tag v2026.9.24)
"""Патч: файл >20 МБ в Telegram -> прямой русский ответ пользователю, мимо модели.

Ретаргет 0.19.0 -> 0.21.5. Файл тот же — plugins/platforms/telegram/adapter.py,
но блок переехал из _handle_media_message в хелпер
_cache_inbound_document(self, msg, event) (~строка 6684). В 0.21.5 это
3 строки с self._dispatch_with_text(event, "The document is too large ...") —
английский текст по-прежнему уходит ЧЕРЕЗ МОДЕЛЬ и не проходит через i18n
(каталога locales/ в пакете 0.21.5 нет вообще). Поведение патча прежнее:
отвечаем пользователю напрямую и возвращаем True («событие обработано»).

Отличия от версии 0.19: в хелпере нет `update`, поэтому отвечаем через
msg.reply_text (msg — telegram.Message, как в соседнем
_surface_media_cache_failure); перед отправкой вызываем self._accept_update()
— в 0.21.5 появился update_admission (plugins/platforms/telegram/
update_admission.py): прямой ответ без «принятия» update мог бы быть
переигран при сбое/отмене. Текст сообщения и логика без изменений.

Путь: env HERMES_SITE_PACKAGES (если задан) имеет приоритет, иначе прежний
pipx-glob. Идемпотентный, timestamped .bak, py_compile с автооткатом.
Слетает при `hermes update` — перезапустить. Маркер: "doc-limit-ru-patch".
"""
import glob
import io
import os
import py_compile
import shutil
import sys
import time

REL = "plugins/platforms/telegram/adapter.py"
MARKER = "doc-limit-ru-patch"

OLD = """            if not doc.file_size or doc.file_size > self._max_doc_bytes:
                logger.info("[Telegram] Document too large: %s bytes", doc.file_size)
                return await self._dispatch_with_text(
                    event, f"The document is too large or its size could not be verified. Maximum: {self._max_doc_bytes // (1024 * 1024)} MB.")
"""

NEW = """            if not doc.file_size or doc.file_size > self._max_doc_bytes:
                limit_mb = self._max_doc_bytes // (1024 * 1024)
                # doc-limit-ru-patch: прямой ответ пользователю, без вызова модели
                if doc.file_size:
                    _sz = doc.file_size / (1024 * 1024)
                    _msg = (
                        f"\\u26a0\\ufe0f Файл ~{_sz:.0f} МБ, а Telegram разрешает ботам "
                        f"скачивать максимум {limit_mb} МБ."
                    )
                else:
                    _msg = (
                        f"\\u26a0\\ufe0f Telegram разрешает ботам скачивать файлы максимум {limit_mb} МБ "
                        "(размер этого файла проверить не удалось)."
                    )
                _msg += " Пришли это как фото (Telegram сожмёт сам) или дай ссылку на файл — скачаю по ней."
                try:
                    self._accept_update()  # update принят: повтор доставки недопустим (update_admission)
                    await msg.reply_text(_msg)
                except Exception:
                    logger.exception("[Telegram] doc-limit notice failed")
                logger.info("[Telegram] Document too large: %s bytes", doc.file_size)
                return True
"""

# Контекст, без которого NEW не имеет смысла: блок должен жить в хелпере с `msg`
# в сигнатуре, а _accept_update должен существовать в адаптере.
REQUIRED = (
    "    async def _cache_inbound_document(self, msg, event: MessageEvent) -> bool:",
    "    def _accept_update(self) -> None:",
)


def main():
    _env = os.environ.get("HERMES_SITE_PACKAGES")
    if _env:
        _hits = [p for p in [os.path.join(_env, REL)] if os.path.isfile(p)]
        if not _hits:
            print("FAIL: HERMES_SITE_PACKAGES задан, но %s там не найден: %s" % (REL, _env))
            sys.exit(2)
    else:
        _hits = glob.glob("/root/.local/share/pipx/venvs/hermes-agent/lib/python3*/site-packages/" + REL)
        if not _hits:
            print("FAIL: adapter.py не найден по ожидаемому pipx-пути — структура пакета изменилась (не 0.21?) или другой путь")
            sys.exit(2)
    tg = _hits[0]

    src = io.open(tg, encoding="utf-8").read()
    if MARKER in src:
        print("already applied — no-op")
        return
    if src.count(OLD) != 1:
        print("ERROR: original block not found or not unique (count=%d) — hermes version changed? aborting" % src.count(OLD))
        sys.exit(1)
    for req in REQUIRED:
        if src.count(req) != 1:
            print("ERROR: required context not found or not unique (count=%d): %r — aborting" % (src.count(req), req.strip()))
            sys.exit(1)
    # Блок должен стоять внутри _cache_inbound_document (ближайший def перед якорем).
    head = src[: src.index(OLD)]
    last_def = max(head.rfind("\n    def "), head.rfind("\n    async def "))
    if not head[last_def:].lstrip().startswith("async def _cache_inbound_document("):
        print("ERROR: якорь найден вне _cache_inbound_document — aborting")
        sys.exit(1)
    bak = tg + ".bak-" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns() % 10**9)
    shutil.copy2(tg, bak)
    print("backup:", bak)
    io.open(tg, "w", encoding="utf-8").write(src.replace(OLD, NEW, 1))
    try:
        py_compile.compile(tg, doraise=True)
    except Exception as e:
        shutil.copy2(bak, tg)
        print("COMPILE FAILED, reverted:", e)
        sys.exit(1)
    print("adapter.py py_compile OK — patched")


if __name__ == "__main__":
    main()
