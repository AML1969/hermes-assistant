#!/usr/bin/env python3
"""render_seed.py — собирает личность ассистента из заготовки в образе и настроек из .env.

Запускается entrypoint'ом при первом старте и командой `./assistant.sh apply` (после правки ROLE.md / USER.md /
WELCOME.md / assistant.yaml). Пишет в $HERMES_HOME: SOUL.md, WELCOME.md, hindsight/config.json, assistant.json;
в рабочую папку — AGENTS.md. Только стандартная библиотека.

Источники (по приоритету): переменные окружения (ASSISTANT_NAME, USER_NAME, USER_ADDRESS, FORMALITY, LANGUAGE, TZ)
→ $HERMES_HOME/assistant/* (если владелец положил свою роль) → /opt/hermes-seed/assistant/* (заготовка).
Плейсхолдеры {{имя}} в soul-parts, AGENTS.md.tmpl, WELCOME.md, hindsight/config.json.tmpl.
"""
import datetime as dt, io, json, os, re, sys

SEED = "/opt/hermes-seed"
HOME = os.environ.get("HERMES_HOME", "/root/.hermes")
WS = os.environ.get("HERMES_WORKSPACE", "/root/hermes-workspace")
LANG_NAMES = {"ru": "русский", "uk": "українська", "en": "English", "de": "Deutsch", "fr": "français",
              "es": "español", "it": "italiano", "pl": "polski"}


def read(p):
    return io.open(p, encoding="utf-8").read()


def write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    io.open(p, "w", encoding="utf-8").write(text)


def die(msg):
    print("render: ⛔ " + msg, file=sys.stderr)
    sys.exit(1)


def src(name):
    """Своя версия файла владельца ($HERMES_HOME/assistant/…) важнее заготовки из образа."""
    own = os.path.join(HOME, "assistant", name)
    return own if os.path.isfile(own) else os.path.join(SEED, "assistant", name)


def flat_yaml(text):
    out = {}
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#") or line.startswith((" ", "\t")) or ":" not in line:
            continue
        k, v = line.split(":", 1)
        v = v.strip()
        if v[:1] in ("'", '"') and v.count(v[0]) >= 2:
            v = v[1:v.index(v[0], 1)]
        else:
            v = re.split(r"\s+#", v, maxsplit=1)[0].strip()
        out[k.strip()] = v
    return out


def strip_comments(text):
    return re.sub(r"<!--.*?-->\s*", "", text, flags=re.S).strip("\n")


def subst(text, v, json_mode=False):
    def rep(m):
        key = m.group(1)
        if key not in v:
            die("неизвестный плейсхолдер {{%s}}" % key)
        val = str(v[key])
        return json.dumps(val, ensure_ascii=False)[1:-1] if json_mode else val
    return re.sub(r"\{\{\s*([a-z_]+)\s*\}\}", rep, text)


def knowledge_index():
    kd = os.path.join(WS, "knowledge")
    files = []
    for root, _, fns in os.walk(kd):
        for fn in sorted(fns):
            if not fn.startswith(".") and fn.lower() != "readme.md":
                files.append(os.path.join(root, fn))
    if not files:
        return "_Папка пуста — первичной информации нет; работай по памяти и уточняй у пользователя._"
    out = []
    for p in files:
        title = ""
        if p.lower().endswith((".md", ".txt")):
            for ln in read(p).splitlines():
                if ln.strip():
                    title = ln.lstrip("#").strip()[:80]
                    break
        out.append("- `%s`%s (%d КБ)" % (os.path.relpath(p, kd), " — " + title if title else "",
                                        max(1, os.path.getsize(p) // 1024)))
    return "\n".join(out)


def main():
    y = flat_yaml(read(src("assistant.yaml")))
    env = os.environ.get
    name = env("ASSISTANT_NAME") or y.get("name") or "Ассистент"
    lang = env("LANGUAGE") or y.get("language") or "ru"
    user_name = env("USER_NAME") or y.get("user_name") or "владелец"
    v = {
        "bot_name": name,
        "bot_slug": "assistant",
        "role": y.get("role") or "универсальный личный ассистент",
        "language": lang,
        "language_name": LANG_NAMES.get(lang, lang),
        "timezone": env("TZ") or y.get("timezone") or "Europe/Kyiv",
        "user_name": user_name,
        "user_address": env("USER_ADDRESS") or y.get("user_address") or user_name.split()[0],
        "formality": env("FORMALITY") or y.get("formality") or "ты",
        "tone": y.get("tone") or "по делу, тепло, без лести и пафоса",
        "answer_length": y.get("answer_length") or "короткая",
        "brain": "openai",
        "version": y.get("version") or "2.0",
        "bank": env("HINDSIGHT_BANK") or "assistant-main",
        "image": "hermes-assistant",
        "knowledge_index": knowledge_index(),
        "knowledge_date": dt.date.today().strftime("%d.%m.%Y"),
        "role_md": strip_comments(read(src("ROLE.md"))),
        "user_md": "",
    }
    user_md = strip_comments(read(src("USER.md"))) if os.path.isfile(src("USER.md")) else ""
    if user_md and not user_md.startswith("Кто он (одной-двумя строками)"):
        v["user_md"] = "Что о нём известно (из USER.md):\n" + user_md + "\n"

    # SOUL: части по алфавиту, *.md.tmpl — динамические (роль, снимок пользователя)
    d = os.path.join(SEED, "soul-parts")
    parts = []
    for fn in sorted(os.listdir(d), key=lambda s: s.lstrip("_")):
        if fn.endswith(".md.tmpl"):
            pn = re.sub(r"^_?\d+[a-z]?_", "", fn[:-len(".md.tmpl")])
        elif fn.endswith(".md"):
            pn = re.sub(r"^\d+[a-z]?_", "", fn[:-3])
        else:
            continue
        parts.append("<!-- amlai-part:%s:begin -->\n%s\n<!-- amlai-part:%s:end -->"
                     % (pn, subst(read(os.path.join(d, fn)), v).strip("\n"), pn))
    soul = "\n\n".join(parts) + "\n"
    wf = "WELCOME.ty.md" if v["formality"].strip().lower() == "ты" and os.path.isfile(src("WELCOME.ty.md")) else "WELCOME.md"
    welcome = subst(read(src(wf)), v)
    agents = subst(read(os.path.join(SEED, "AGENTS.md.tmpl")), v).replace("__WORKSPACE__", WS).replace("__HERMES_HOME__", HOME)
    hcfg = subst(read(os.path.join(SEED, "hindsight", "config.json.tmpl")), v, json_mode=True)
    hc = json.loads(hcfg)
    hc["api_url"] = env("HINDSIGHT_URL") or "http://hindsight:8888"
    for t, what in ((soul, "SOUL"), (welcome, "WELCOME"), (agents, "AGENTS")):
        m = re.search(r"\{\{[^}]*\}\}", t)
        if m:
            die("%s: остался плейсхолдер %s" % (what, m.group(0)))

    if "--soul-only" not in sys.argv:
        write(os.path.join(HOME, "WELCOME.md"), welcome)
        write(os.path.join(HOME, "hindsight", "config.json"), json.dumps(hc, ensure_ascii=False, indent=2) + "\n")
    write(os.path.join(HOME, "SOUL.md"), soul)
    write(os.path.join(WS, "AGENTS.md"), agents)
    write(os.path.join(HOME, "assistant.json"), json.dumps(
        {"name": name, "role": v["role"], "user": user_name, "language": lang, "timezone": v["timezone"],
         "bank": v["bank"], "rendered_at": dt.datetime.now().isoformat(timespec="seconds")},
        ensure_ascii=False, indent=2) + "\n")
    print("render: %s · %s · для %s · SOUL %d частей, %d знаков" % (name, v["role"], user_name, len(parts), len(soul)))


if __name__ == "__main__":
    main()
