#!/usr/bin/env python3
# PASPARTU 2.0 — hermes-agent 0.19.0
"""Идемпотентный патч: stream consumer не должен показывать sentinel "(empty)".

DeepSeek после tool-call'ов может вернуть пустой текст; агент подставляет
внутренний sentinel "(empty)". Nudge-scaffolding (agent/conversation_loop.py)
кладёт assistant("(empty)") в контекст модели, и модель может отзеркалить его
как НАСТОЯЩИЕ дельты стрима. gateway/run.py конвертирует sentinel в
предупреждение только для финального ответа на обычном send-пути; стриминговая
воронка (on_delta -> _clean_for_display -> send/edit) доставила бы его дословно
в чат + дубль-предупреждение. Fix: гасим sentinel первой строкой
_clean_for_display — в 0.19 это @staticmethod (~строка 920), единая воронка
ВСЕХ display-путей стрима (_send_new_chunk, _send_or_edit, _send_fallback_final,
_send_commentary, _visible_prefix, segment tail, silence-marker checks).
Путь: env HERMES_SITE_PACKAGES (если задан) имеет приоритет, иначе прежний pipx-glob.
Идемпотентный, timestamped .bak, py_compile с автооткатом. Слетает при
`hermes update` — перезапустить. Маркер: "RU empty-sentinel guard".
"""
import glob
import io
import os
import py_compile
import shutil
import sys
import time

REL = "gateway/stream_consumer.py"
_env = os.environ.get("HERMES_SITE_PACKAGES")
if _env:
    _hits = [p for p in [os.path.join(_env, REL)] if os.path.isfile(p)]
    if not _hits:
        print("FAIL: HERMES_SITE_PACKAGES задан, но %s там не найден: %s" % (REL, _env))
        sys.exit(2)
else:
    _hits = glob.glob("/root/.local/share/pipx/venvs/hermes-agent/lib/python3*/site-packages/" + REL)
    if not _hits:
        print("FAIL: stream_consumer.py не найден по ожидаемому pipx-пути — структура пакета изменилась (не 0.19?) или другой путь")
        sys.exit(2)
F = _hits[0]

MARKER = "RU empty-sentinel guard"
src = io.open(F, encoding="utf-8").read()
if MARKER in src:
    print("already patched — OK")
    sys.exit(0)

# 0.19: единственный выход _clean_for_display — общий регекс-очиститель
# MEDIA/audio_as_voice из gateway/platforms/base.py. Вставляем guard прямо
# перед ним (после docstring), чтобы покрыть все display-пути разом.
ANCHOR = "        return _BasePlatformAdapter.strip_media_directives_for_display(text)"
GUARD = ("        if (text or \"\").strip() == \"(empty)\":  # " + MARKER + "\n"
         "            return \"\"\n")
if src.count(ANCHOR) != 1:
    print("ANCHOR not found or not unique (count=%d) — aborting, no changes" % src.count(ANCHOR))
    sys.exit(1)
bak = F + ".bak-" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns() % 10**9)
shutil.copy2(F, bak)
print("backup:", bak)
io.open(F, "w", encoding="utf-8").write(src.replace(ANCHOR, GUARD + ANCHOR, 1))
try:
    py_compile.compile(F, doraise=True)
    print("stream_consumer.py py_compile OK — patched")
except Exception as e:
    shutil.copy2(bak, F)
    print("COMPILE FAILED — reverted:", e)
    sys.exit(1)
