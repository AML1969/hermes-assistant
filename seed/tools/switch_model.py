#!/usr/bin/env python3
"""switch-model — выбор модели OpenAI для ассистента (меняет data/hermes/config.yaml с бэкапом).

Hermes перечитывает config.yaml на каждом сообщении, поэтому новая модель работает со следующего
сообщения, без перезапуска.

  switch-model status [--short]         текущая модель и усилие
  switch-model list [фильтр]            модели OpenAI, доступные этому ключу (живой запрос /v1/models)
  switch-model set <модель> [--effort УРОВЕНЬ] [--force]
                                         сделать основной; имя проверяется по /v1/models
  switch-model effort <уровень>         none | low | medium | high | xhigh | max
  switch-model reset                    вернуть заводское: gpt-6-luna, medium

Имена можно давать по-человечески: «луна», «сол», «астра», «gpt 6 sol», «5.5» — см. ALIASES.
"""
import json, os, re, shutil, sys, time, urllib.request
import yaml

HOME = os.environ.get("HERMES_HOME", "/root/.hermes")
CFG = os.path.join(HOME, "config.yaml")
BASE = "https://api.openai.com/v1"
DEFAULT_MODEL, DEFAULT_EFFORT = "gpt-6-luna", "medium"
EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")
ALIASES = {
    "луна": "gpt-6-luna", "luna": "gpt-6-luna",
    "сол": "gpt-6-sol", "соль": "gpt-6-sol", "sol": "gpt-6-sol",
    "астра": "gpt-6-astra", "astra": "gpt-6-astra",
}
# Не чат-модели: в основные не годятся
NOT_CHAT = re.compile(r"(embedding|whisper|tts|transcribe|dall-e|image|moderation|realtime|audio|search|live|babbage|davinci|sora)", re.I)


def load():
    return yaml.safe_load(open(CFG, encoding="utf-8")) or {}


def save(c, why):
    bak = f"{CFG}.bak-{why}-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(CFG, bak)
    with open(CFG, "w", encoding="utf-8") as f:
        yaml.safe_dump(c, f, sort_keys=False, allow_unicode=True)
    # храним 10 последних бэкапов
    baks = sorted(p for p in os.listdir(HOME) if p.startswith("config.yaml.bak-"))
    for p in baks[:-10]:
        os.remove(os.path.join(HOME, p))
    return bak


def current(c):
    m, a = c.get("model") or {}, c.get("agent") or {}
    eff = (a.get("reasoning_overrides") or {}).get(m.get("default")) or a.get("reasoning_effort") or "по умолчанию API"
    return m.get("default"), m.get("provider"), eff


def openai_models():
    key = os.environ.get("OPENAI_API_KEY") or ""
    if not key:  # ключ в .env профиля
        try:
            for line in open(os.path.join(HOME, ".env"), encoding="utf-8"):
                if line.startswith("OPENAI_API_KEY="):
                    key = line.split("=", 1)[1].strip()
        except OSError:
            pass
    if not key:
        raise SystemExit("нет OPENAI_API_KEY")
    req = urllib.request.Request(BASE + "/models", headers={"Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=30) as r:
        ids = [m["id"] for m in json.load(r).get("data", [])]
    return sorted(i for i in ids if not NOT_CHAT.search(i))


def normalize(name):
    n = name.strip().lower().replace("«", "").replace("»", "")
    if n in ALIASES:
        return ALIASES[n]
    n = re.sub(r"\s+", "-", n)
    n = n.replace("gpt-6-", "gpt-6-").replace("джипити", "gpt").replace("гпт", "gpt")
    if re.fullmatch(r"\d+(\.\d+)?", n):  # «5.5» → gpt-5.5
        n = "gpt-" + n
    return n


def set_model(model, effort=None):
    c = load()
    c["model"] = {"default": model, "provider": "openai-api", "base_url": BASE}
    a = c.setdefault("agent", {})
    if effort:
        a["reasoning_effort"] = effort
        ov = a.get("reasoning_overrides") or {}
        ov.pop(model, None)
        a["reasoning_overrides"] = ov
    bak = save(c, "model")
    assert load()["model"]["default"] == model
    return bak


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__); return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "status":
        m, p, e = current(load())
        print(f"{m} (усилие {e})" if "--short" in rest else f"Сейчас: модель {m}, провайдер {p}, усилие {e}")
        return 0
    if cmd == "list":
        flt = (rest[0].lower() if rest else "")
        ids = [i for i in openai_models() if flt in i.lower()]
        print("\n".join(ids) if ids else "ничего не найдено")
        return 0
    if cmd == "effort":
        if not rest or rest[0] not in EFFORTS:
            print("уровень: " + " | ".join(EFFORTS)); return 2
        c = load(); a = c.setdefault("agent", {}); a["reasoning_effort"] = rest[0]
        m = (c.get("model") or {}).get("default")
        ov = a.get("reasoning_overrides") or {}; ov.pop(m, None); a["reasoning_overrides"] = ov
        save(c, "effort"); print(f"Готово: усилие {rest[0]} для {m}, со следующего сообщения"); return 0
    if cmd == "reset":
        set_model(DEFAULT_MODEL, DEFAULT_EFFORT)
        print(f"Готово: {DEFAULT_MODEL}, усилие {DEFAULT_EFFORT}"); return 0
    if cmd == "set":
        if not rest:
            print("укажите модель"); return 2
        effort = None
        if "--effort" in rest:
            i = rest.index("--effort"); effort = rest[i + 1] if i + 1 < len(rest) else None
            if effort not in EFFORTS:
                print("уровень: " + " | ".join(EFFORTS)); return 2
        force = "--force" in rest
        name = " ".join(x for x in rest if not x.startswith("--") and x != effort)
        model = normalize(name)
        if not force:
            ids = openai_models()
            if model not in ids:
                near = [i for i in ids if model.replace("gpt-", "") in i][:8]
                print(f"Модели «{model}» нет у этого ключа OpenAI." + (" Похожие: " + ", ".join(near) if near else
                      " Полный список: switch-model list"))
                return 3
        set_model(model, effort)
        m, _, e = current(load())
        print(f"Готово: основная модель {m}, усилие {e}. Работает со следующего сообщения.")
        return 0
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
