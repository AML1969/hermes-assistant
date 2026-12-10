#!/usr/bin/env python3
# AMLAI — hermes-agent 0.21.5
"""Идемпотентный патч: приветствие при ПЕРВОМ /start.

В Hermes /start (Telegram шлёт его, когда человек впервые нажимает «Start») — молчаливый «platform ping».
Для ассистента нужно: ровно ОДИН раз на человека прислать готовое приветствие из файла $HERMES_HOME/WELCOME.md
(без вызова модели), а повторные /start (и /new, который /start не вызывает) оставить молчаливыми.

Кто уже получал приветствие — файл $HERMES_HOME/welcome_sent.json ({"<user_id>": <unix time>}). Чтобы показать
приветствие снова — удалить id из этого файла. Нет WELCOME.md или он пуст → поведение апстрима (молчание).
Путь: env HERMES_SITE_PACKAGES. Идемпотентный, timestamped .bak, py_compile с автооткатом. Маркер: "amlai welcome_on_start".
"""
import io
import os
import py_compile
import shutil
import sys
import time

REL = "gateway/run_inbound.py"
_env = os.environ.get("HERMES_SITE_PACKAGES")
if not _env:
    print("FAIL: задайте HERMES_SITE_PACKAGES (каталог исходников hermes-agent)")
    sys.exit(2)
F = os.path.join(_env, REL)
if not os.path.isfile(F):
    print("FAIL: %s не найден" % F)
    sys.exit(2)

MARKER = "amlai welcome_on_start"
src = io.open(F, encoding="utf-8").read()
if MARKER in src:
    print("already patched — OK")
    sys.exit(0)

OLD = '''    async def _hm_cmd_start(self, event, source, _quick_key):
        logger.info("Ignoring /start platform ping for session %s", _quick_key)
        return True, ""
'''
NEW = '''    async def _hm_cmd_start(self, event, source, _quick_key):
        # amlai welcome_on_start: первое приветствие из WELCOME.md — один раз на человека
        try:
            import json as _json
            import os as _os
            import time as _time
            _home = _os.environ.get("HERMES_HOME") or _os.path.expanduser("~/.hermes")
            _wf = _os.path.join(_home, "WELCOME.md")
            _uid = str(getattr(source, "user_id", None) or getattr(source, "chat_id", None) or "")
            if _uid and _os.path.isfile(_wf):
                _flag = _os.path.join(_home, "welcome_sent.json")
                try:
                    with open(_flag, encoding="utf-8") as _fh:
                        _sent = _json.load(_fh)
                except Exception:
                    _sent = {}
                if _uid not in _sent:
                    with open(_wf, encoding="utf-8") as _fh:
                        _text = _fh.read().strip()
                    if _text:
                        _sent[_uid] = int(_time.time())
                        with open(_flag, "w", encoding="utf-8") as _fh:
                            _json.dump(_sent, _fh)
                        logger.info("Sending first-start welcome to user %s", _uid)
                        return True, _text
        except Exception:
            logger.exception("welcome_on_start failed; falling back to silent /start")
        logger.info("Ignoring /start platform ping for session %s", _quick_key)
        return True, ""
'''
if OLD not in src:
    print("FAIL: якорь _hm_cmd_start не найден (другая версия Hermes?)")
    sys.exit(2)
new_src = src.replace(OLD, NEW, 1)
bak = "%s.bak-%s" % (F, time.strftime("%Y%m%d-%H%M%S"))
shutil.copy2(F, bak)
io.open(F, "w", encoding="utf-8").write(new_src)
try:
    py_compile.compile(F, doraise=True)
except Exception as e:
    shutil.copy2(bak, F)
    print("FAIL: py_compile %s — откат из %s" % (e, bak))
    sys.exit(2)
print("OK: welcome_on_start применён (бэкап %s)" % bak)
