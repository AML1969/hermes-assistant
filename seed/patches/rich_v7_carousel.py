#!/usr/bin/env python3
# PASPARTU 3.0 — hermes-agent 0.21.5 (git tag v2026.9.24)
# rich_v7_carousel.py — RU carousel-fix (идемпотентный патч Hermes Gateway)
#
# ПРОБЛЕМА (30.06.2026, актуальна и в 0.21.5 — проверено 07.10.2026): модель
# (DeepSeek) иногда вставляет путь картинки с ДВОЙНЫМ слэшем —
# ![alt](//root/.hermes/cache/images/x.png). Файл существует (в POSIX //
# схлопывается), но extract_local_files() в gateway/platforms/base.py
# использует lookbehind (?<![/:\w.]) и НЕ матчит //root -> список локальных
# файлов пустой -> альбом (send_multiple_images / send_media_group) не
# собирается -> картинки/карусель не доходят в Telegram вообще.
#
# ПРОВЕРКА 0.21.5: регексп extract_local_files не изменился (base.py:3293),
# extract_images (base.py:2974) берёт только https?://-URL, нормализации
# слэшей нигде нет (media_repair.py чинит только computer_use-скриншоты,
# _normalize_media_tag_path снимает только кавычки). Баг воспроизведён на
# чистом 0.21.5 изолированным прогоном extract_local_files: `](//…/x.png)`
# -> []. Патч по-прежнему нужен.
#
# РЕТАРГЕТ: старый якорь `_LOCAL_MEDIA_EXTS = MEDIA_DELIVERY_EXTS` из функции
# убрали; первая строка тела теперь
# `ext_part = '|'.join(e.lstrip('.') for e in MEDIA_DELIVERY_EXTS)` (ровно 1
# вхождение, base.py:3288). Вставка та же: нормализуем ](//  ->  ](/ в начале
# extract_local_files(). Единая точка покрывает обычный (нестриминговый) путь
# доставки — base.py::_extract_response_content (~4375). ВНИМАНИЕ: стриминговый
# путь (gateway/run_notifications.py::_deliver_media_from_response) в 0.21.5
# стал EXPLICIT-ONLY (#20834) и голые пути вообще не доставляет — это
# upstream-решение, патч его не трогает; стриминг по умолчанию выключен.
#
# Идемпотентно: маркер "RU carousel-fix", проверка якоря (ровно 1 вхождение,
# внутри extract_local_files), бэкап .bak-<ts>, py_compile-проверка, авто-откат.
# Путь: env HERMES_SITE_PACKAGES (если задан) имеет приоритет, иначе pipx-glob.
# Слетает при `hermes update` — включён в манифест seed/patches/patches.txt.

import glob
import os
import py_compile
import shutil
import sys
import time

REL = "gateway/platforms/base.py"
MARKER = "RU carousel-fix"

ANCHOR = "        ext_part = '|'.join(e.lstrip('.') for e in MEDIA_DELIVERY_EXTS)"
NEW = (
    "        content = re.sub(r'\\]\\(/{2,}', '](/', content)  # RU carousel-fix: model emits //root double-slash\n"
    "        ext_part = '|'.join(e.lstrip('.') for e in MEDIA_DELIVERY_EXTS)"
)


def _resolve_target() -> str:
    env = os.environ.get("HERMES_SITE_PACKAGES")
    if env:
        cand = os.path.join(env, REL)
        if not os.path.isfile(cand):
            print(f"FAIL: HERMES_SITE_PACKAGES задан, но {REL} там не найден: {env}")
            sys.exit(2)
        return cand
    hits = glob.glob(
        "/root/.local/share/pipx/venvs/hermes-agent/lib/python3*/site-packages/" + REL
    )
    if not hits:
        print(f"FAIL: {REL} не найден по ожидаемому pipx-пути — структура пакета изменилась (не 0.21?) или другой путь")
        sys.exit(2)
    return hits[0]


def main() -> int:
    base = _resolve_target()
    src = open(base, encoding="utf-8").read()
    if MARKER in src:
        print("base.py: уже пропатчен (RU carousel-fix), пропуск")
        return 0
    n = src.count(ANCHOR)
    if n != 1:
        print(f"base.py: якорь найден {n} раз (ожидалось 1) — АБОРТ, изменений нет")
        return 2
    # Якорь обязан стоять внутри extract_local_files (ближайший def перед ним).
    head = src[: src.index(ANCHOR)]
    last_def = max(head.rfind("\n    def "), head.rfind("\n    async def "))
    if not head[last_def:].lstrip().startswith("def extract_local_files("):
        print("base.py: якорь найден вне extract_local_files — АБОРТ, изменений нет")
        return 2
    bak = base + ".bak-" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns() % 10**9)
    shutil.copy2(base, bak)
    patched = src.replace(ANCHOR, NEW, 1)
    open(base, "w", encoding="utf-8").write(patched)
    try:
        py_compile.compile(base, doraise=True)
    except Exception as e:  # noqa: BLE001
        shutil.copy2(bak, base)
        print(f"base.py: py_compile ОШИБКА, откат из {bak}: {e}")
        return 3
    print(f"base.py: RU carousel-fix применён. Бэкап: {bak}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
