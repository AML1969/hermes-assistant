#!/usr/bin/env python3
"""Патч v2 (порт на hermes 0.21.5 / PASPARTU 3.0): авто-починка YAML-frontmatter
в skill_manage (двоеточие в description).

Причина (найдено в аудите 16.08.2026): модель создаёт скилл с описанием вида
`description: ... photos accurately. Trigger: user sends a photo` — двоеточие
внутри plain-скаляра ломает YAML, skill_manage отбивает
"YAML frontmatter parse error: mapping values are not allowed here",
и попытка самообучения молча теряется.

Что делает: перед валидацией пытается нормализовать frontmatter — если YAML
не парсится, переписывает `description` в блочный скаляр `>-` (двоеточия внутри
блочного скаляра безопасны) и валидирует повторно. Если после починки YAML
валиден — используется исправленный текст. Если нет — поведение прежнее (ошибка).

Проверено на 0.21.5 (v2026.9.24): tools/skill_manager_tool.py::_validate_frontmatter
по-прежнему жёстко отбивает parse error (строки 168-171), автопочинки апстрим не
добавил — патч нужен.

Что уехало относительно 0.19 (только якоря, логика та же):
- сигнатура стала keyword-only:
    def _validate_frontmatter(content: str, *, new_skill: bool = False) -> Optional[str]:
- вызовы превратились в walrus-выражения внутри if (create/edit):
    _create_skill: if err := (_validate_name(name) or _validate_category(category)
                              or _validate_frontmatter(content, new_skill=True) or ...):
    _edit_skill:   if err := _validate_frontmatter(content) or _validate_content_size(content):
  → перед КАЖДЫМ из двух вставляется `content = _autofix_frontmatter(content)`.
- _patch_skill (fuzzy-replace, якорь `_validate_frontmatter(new_content)`) как и в
  оригинале v2 НЕ трогаем. batch-операции идут через те же _create_skill/_edit_skill.

Конвенции v2: путь через env HERMES_SITE_PACKAGES (приоритет) или pipx-glob;
маркер идемпотентности, abort если якорь не найден, timestamped .bak,
py_compile с автооткатом.
Маркер: "skill-desc-autoquote-patch".
"""
import glob
import os
import py_compile
import shutil
import sys
import time

SP = os.environ.get("HERMES_SITE_PACKAGES", "")
if not SP:
    cands = glob.glob("/root/.local/share/pipx/venvs/hermes-agent/lib/python3*/site-packages")
    SP = cands[0] if cands else ""
if not SP or not os.path.isdir(SP):
    print("[skill_desc_autoquote] FATAL: site-packages не найден (HERMES_SITE_PACKAGES/pipx)")
    sys.exit(1)

TARGET = SP + "/tools/skill_manager_tool.py"
MARKER = "skill-desc-autoquote-patch"

HELPER = '''
def _autofix_frontmatter(content: str) -> str:
    """skill-desc-autoquote-patch.

    Если frontmatter не парсится YAML-ом, чаще всего виновато двоеточие внутри
    plain-скаляра `description:` ("... Trigger: user sends a photo").
    Переписываем description в блочный скаляр `>-` и проверяем ещё раз.
    Возвращаем исправленный текст только если он стал валидным; иначе — исходный
    (тогда сработает обычная валидация со своим сообщением об ошибке).
    """
    try:
        if not content.startswith("---"):
            return content
        end_match = re.search(r'\\n---\\s*\\n', content[3:])
        if not end_match:
            return content
        fm = content[3:end_match.start() + 3]
        rest = content[end_match.start() + 3:]
        try:
            parsed = yaml.safe_load(fm)
            if isinstance(parsed, dict):
                return content          # уже валиден — не трогаем
        except yaml.YAMLError:
            pass

        m = re.search(r'^description:[ \\t]*([\\s\\S]+?)(?=^[A-Za-z_][\\w-]*:|\\Z)', fm, re.M)
        if not m:
            return content
        desc = " ".join(m.group(1).split())
        if not desc:
            return content
        block = "description: >-\\n" + "".join(
            "  " + desc[i:i + 4000] + "\\n" for i in range(0, len(desc), 4000)
        )
        fixed_fm = fm[:m.start()] + block + fm[m.end():]
        candidate = "---" + fixed_fm + rest
        try:
            reparsed = yaml.safe_load(candidate[3:re.search(r'\\n---\\s*\\n', candidate[3:]).start() + 3])
        except Exception:
            return content
        if isinstance(reparsed, dict) and "description" in reparsed:
            return candidate
        return content
    except Exception:
        return content

'''

# Якорь-определение (0.21.5: keyword-only new_skill) — хелпер вставляется перед ним.
ANCHOR_DEF = "def _validate_frontmatter(content: str, *, new_skill: bool = False) -> Optional[str]:"

# Якоря-вызовы (0.21.5): по одному в _create_skill и _edit_skill, каждый должен быть ровно 1 раз.
CALL_CREATE = (
    "    if err := (_validate_name(name) or _validate_category(category)\n"
    "               or _validate_frontmatter(content, new_skill=True) or _validate_content_size(content)):\n"
)
CALL_EDIT = "    if err := _validate_frontmatter(content) or _validate_content_size(content):\n"

INJECT = "    content = _autofix_frontmatter(content)  # skill-desc-autoquote-patch\n"


def main() -> int:
    if not os.path.isfile(TARGET):
        print("[skill_desc_autoquote] FATAL: нет %s" % TARGET)
        return 1
    src = open(TARGET, encoding="utf-8").read()
    if MARKER in src:
        print("[skill_desc_autoquote] already applied")
        return 0

    if src.count(ANCHOR_DEF) != 1:
        print("[skill_desc_autoquote] FATAL: якорь-определение найден %d раз (ожидался 1)" % src.count(ANCHOR_DEF))
        return 1
    for label, anchor in (("create", CALL_CREATE), ("edit", CALL_EDIT)):
        n = src.count(anchor)
        if n != 1:
            print("[skill_desc_autoquote] FATAL: якорь-вызов %s найден %d раз (ожидался 1)" % (label, n))
            return 1

    new_src = src.replace(ANCHOR_DEF, HELPER.lstrip("\n") + "\n" + ANCHOR_DEF, 1)
    new_src = new_src.replace(CALL_CREATE, INJECT + CALL_CREATE, 1)
    new_src = new_src.replace(CALL_EDIT, INJECT + CALL_EDIT, 1)

    bak = TARGET + ".bak-descquote-" + time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(TARGET, bak)
    open(TARGET, "w", encoding="utf-8").write(new_src)
    try:
        py_compile.compile(TARGET, doraise=True)
    except Exception as exc:
        shutil.copy2(bak, TARGET)
        print("[skill_desc_autoquote] FATAL: compile failed, rolled back: %s" % exc)
        return 1
    print("[skill_desc_autoquote] applied (call sites patched: 2 — create, edit)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
