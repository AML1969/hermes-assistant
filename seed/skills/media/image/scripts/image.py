#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""image.py — картинки ассистента через OpenAI Images API (GPT-Image-2.5), без fal.

Производная от qwen.py фермы (11.09/14.09.2026): оставлены автопромптинг по гайду OpenAI
(модель OpenAI собирает помеченные секции Task/Subject/Composition/Style/Text/Preserve/Avoid),
vision-описание исходников, кириллица по буквам, авто-параметры quality/background/size,
квитанция MEDIA:. Убраны: fal, Qwen, выбор движка, файл image_engine.

Режимы:
  generate --raw "запрос"                      → POST /v1/images/generations
  edit --image A [--image B …] --raw "запрос"  → POST /v1/images/edits (до 16 исходников)

Ключи читаются из окружения, а если песочница терминала их вырезала — из .env профиля:
  OPENAI_API_KEY (обязателен: картинки, описание фото и автопромпт моделью IMAGE_PLAN_MODEL, по умолчанию gpt-6-luna),
  PERPLEXITY_API_KEY (только для --research).

Вывод: один JSON — image (путь), telegram ("MEDIA:/путь" — вставить в ответ как есть), model, size,
quality, prompt_used, prompt_source, build_s, elapsed_s. Ошибка → {"error": …}, код выхода 1.
Бюджет времени: сборка промпта ≤ 35 с, вызов OpenAI ≤ 140 с — укладываемся в 180 с терминала.
"""
import argparse, base64, io, json, mimetypes, os, re, sys, time, urllib.error, urllib.request

MODELS = {"sunburst": "gpt-image-2.5-sunburst", "flare": "gpt-image-2.5-flare"}
DEFAULT_MODEL = "sunburst"          # точность правок и текст; flare — быстрее/дешевле для простых генераций
QUALITIES = ("low", "medium", "high", "xhigh", "max", "auto")
BACKGROUNDS = ("auto", "transparent", "opaque")
MAX_IMAGES = 16
MAX_BYTES = 6 * 1024 * 1024
MAX_SIDE = 2048
API_TIMEOUT = 140
BUILD_BUDGET = 35

KEEP = ("Keep every person's face, identity, expression, hairstyle, body and clothing EXACTLY "
        "unchanged — same people. Do not add, remove or invent anything that was not requested.")
NO_TEXT = "No text, captions, watermarks, signatures or logos anywhere."

RULEBOOK = """Ты — промпт-инженер для модели картинок OpenAI GPT-Image-2.5.
Тебе дают: (1) дословный запрос пользователя (обычно по-русски), (2) описания его исходных фото,
(3) иногда факты из интернета. Верни РОВНО ОДИН JSON-объект — и больше ничего (без markdown, без пояснений):
{"sections": {"task": "", "subject": "", "composition": "", "style": "", "text": "", "preserve": "", "avoid": ""},
 "people": true|false, "text": true|false, "transparent": true|false,
 "text_items": ["дословные надписи, которые должны быть НА картинке"],
 "aspect": "square|portrait|story|poster|landscape|wide|auto"}

Оценки:
- people = true, если на исходных фото есть люди ИЛИ на результате должны быть люди.
- text = true, если на результате должен быть читаемый текст: надпись, вывеска, подпись, постер/афиша/
  открытка/меню с текстом, логотип с буквами, даты.
- transparent = true, только если просят объект БЕЗ ФОНА (логотип, стикер, иконка, PNG с прозрачностью).
- text_items — дословно, на языке пользователя, только надписи, которые должны появиться НА картинке; иначе [].
- aspect — форма кадра: story (сторис/reels/вертикальное видео), poster (афиша/плакат/обложка),
  portrait, landscape, wide (баннер/шапка), square (аватар/иконка); не ясно → "auto".

"sections" — задача, разложенная по помеченным секциям, как требует гайд OpenAI GPT-Image-2.5
(scene, subject, details, constraints). Пиши по-английски, каждая секция 1-2 фразы, пустая строка —
если сказать нечего:
- task — что именно сделать. Для правки фото формулируй как "Change only <X>" — ровно одно изменение.
- subject — кто/что в кадре. Если исходных фото несколько, назови РОЛЬ каждого:
  "image 1 — the woman (subject)", "image 2 — the street (background)"; поза, кадрирование, куда смотрит.
- composition — расположение в кадре, план, что где стоит, сколько воздуха.
- style — материалы, свет, цвет, носитель; фото-термины (photorealistic photo, genuine camera shot,
  natural lighting, sharp focus, 50mm). НИКОГДА illustration / artistic / painterly, если не просили рисунок.
- text — надписи ДОСЛОВНО в двойных кавычках на языке пользователя (не переводи и не транслитерируй),
  где стоят и каким шрифтом. Если текста быть не должно — "No text anywhere."
- preserve — что обязано остаться неизменным. Для правки реальных фото обязательно: лица, личность,
  выражение, причёска, одежда, поза, геометрия кадра, свет.
- avoid — чего быть не должно (лишние надписи, водяные знаки, логотипы, подписи, рамки).

Общее: сохраняй суть запроса пользователя целиком, ничего не теряй; не выдумывай деталей, которых не просили."""

SEC_ORDER = (("task", "Task"), ("subject", "Subject"), ("composition", "Composition"),
             ("style", "Style and rendering"), ("text", "Text"), ("preserve", "Preserve exactly"),
             ("avoid", "Avoid"))
# Форма кадра → размер OpenAI (стороны кратны 16, соотношение в пределах 1:3…3:1)
ASPECTS = {"square": "1024x1024", "portrait": "1024x1536", "story": "1088x1920", "poster": "1024x1408",
           "landscape": "1536x1024", "wide": "1920x1088"}
ASPECT_RE = ((re.compile(r"сторис|стори|stories|reels|рилс|тикток|tiktok|shorts|шортс", re.I), "story"),
             (re.compile(r"постер|плакат|афиш|обложк", re.I), "poster"),
             (re.compile(r"баннер|banner|шапк|широкоформат", re.I), "wide"),
             (re.compile(r"портрет|вертикальн", re.I), "portrait"),
             (re.compile(r"пейзаж|панорам|горизонтальн", re.I), "landscape"),
             (re.compile(r"аватар|квадратн|square|иконк|стикер", re.I), "square"))
TRANSPARENT_RE = re.compile(r"прозрачн|без\s+фона|на\s+прозрачном|transparent|стикер|\bsticker", re.I)


def fail(msg, **extra):
    out = {"error": msg}; out.update(extra)
    print(json.dumps(out, ensure_ascii=False)); sys.exit(1)


def _env(name):
    v = os.environ.get(name, "").strip()
    if v:
        return v
    home = os.environ.get("HERMES_HOME", "") or os.path.expanduser("~/.hermes")
    for envf in (os.path.join(home, ".env"), "/root/.hermes/.env", "/data/hermes/.env"):
        try:
            with open(envf, encoding="utf-8") as f:
                for line in f:
                    if line.startswith(name + "="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            continue
    return ""


def _http_json(url, payload, headers, timeout=120):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def data_uri(path):
    """Исходник → data-URL; большие файлы ужимаем (Pillow есть в образе; без него — как есть)."""
    raw = open(path, "rb").read()
    mime = mimetypes.guess_type(path)[0] or "image/png"
    small = len(raw) <= MAX_BYTES
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        if small and max(im.size) <= MAX_SIDE:
            return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode())
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        if im.mode not in ("RGB", "RGBA", "L"):
            im = im.convert("RGB")
        buf = io.BytesIO()
        if im.mode == "RGBA":
            im.save(buf, format="PNG", optimize=True); return "data:image/png;base64,%s" % base64.b64encode(buf.getvalue()).decode()
        im.save(buf, format="JPEG", quality=92, optimize=True)
        return "data:image/jpeg;base64,%s" % base64.b64encode(buf.getvalue()).decode()
    except ImportError:
        if not small:
            fail("фото %.1f МБ, а Pillow не установлен — уменьши файл" % (len(raw) / 1048576))
        return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode())
    except Exception as e:  # noqa: BLE001
        fail("не смог прочитать/ужать %s: %s" % (path, e))


def to_url(img):
    img = img.strip()
    if img.startswith(("http://", "https://")):
        return img
    if not os.path.isfile(img):
        fail("файл не найден: %s" % img)
    return data_uri(img)


def describe_images(urls):
    """Vision-описание исходников (OpenAI), параллельно."""
    key = _env("OPENAI_API_KEY")
    if not key:
        return []

    def one(item):
        n, u = item
        try:
            r = _http_json("https://api.openai.com/v1/chat/completions",
                           {"model": os.environ.get("IMAGE_VISION_MODEL", "gpt-6-luna"),
                            "messages": [{"role": "user", "content": [
                                {"type": "text", "text": "Опиши это фото для промпт-инженера: кто/что на нём "
                                 "(люди, их число, лица, одежда, поза), фон, освещение, ракурс. 2-3 предложения, по-русски."},
                                {"type": "image_url", "image_url": {"url": u}}]}]},
                           {"Authorization": "Bearer " + key}, timeout=60)
            return "image %d: %s" % (n, r["choices"][0]["message"]["content"].strip())
        except Exception as e:  # noqa: BLE001
            return "image %d: (описать не удалось: %s)" % (n, str(e)[:80])

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(one, enumerate(urls, 1)))


def research(question):
    """Факты из интернета через Perplexity (sonar), если есть ключ; иначе пусто."""
    key = _env("PERPLEXITY_API_KEY")
    if not key or not question:
        return ""
    try:
        r = _http_json("https://api.perplexity.ai/chat/completions",
                       {"model": "sonar", "messages": [
                           {"role": "system", "content": "Отвечай кратко, по-русски, только проверяемыми фактами о внешнем виде."},
                           {"role": "user", "content": question}]},
                       {"Authorization": "Bearer " + key}, timeout=40)
        return r["choices"][0]["message"]["content"].strip()[:1500]
    except Exception as e:  # noqa: BLE001
        return "(поиск не удался: %s)" % str(e)[:80]


def plan_prompt(raw, descriptions, facts, editing):
    """Модель OpenAI → JSON-план (секции + оценки). Сбой → None (промпт = запрос как есть)."""
    key = _env("OPENAI_API_KEY")
    if not key:
        return None, "нет OPENAI_API_KEY"
    user = "Запрос пользователя: %s\nРежим: %s\n" % (raw, "правка исходных фото" if editing else "генерация с нуля")
    if descriptions:
        user += "Описания исходных фото:\n" + "\n".join(descriptions) + "\n"
    if facts:
        user += "Факты из интернета:\n" + facts + "\n"
    model = os.environ.get("IMAGE_PLAN_MODEL", "gpt-6-luna")
    try:
        r = _http_json("https://api.openai.com/v1/chat/completions",
                       {"model": model, "response_format": {"type": "json_object"},
                        "messages": [{"role": "system", "content": RULEBOOK}, {"role": "user", "content": user}]},
                       {"Authorization": "Bearer " + key}, timeout=BUILD_BUDGET)
        txt = r["choices"][0]["message"]["content"].strip()
        m = re.search(r"\{.*\}", txt, re.S)
        return (json.loads(m.group(0)) if m else None), model
    except Exception as e:  # noqa: BLE001
        return None, "сбой автопромпта: %s" % str(e)[:80]


def spell_out(items):
    out = []
    for it in list(items or [])[:4]:
        for w in re.findall(r"[^\W\d_]{2,}", str(it), re.U)[:6]:
            if any(ord(c) > 127 for c in w):
                out.append("%s = %s" % (w, "-".join(w.upper())))
    return out[:8]


def build_prompt(plan, raw, editing):
    """Секции → промпт с метками (гайд OpenAI). Нет плана → запрос как есть (+ фраза сохранения лиц при правке)."""
    if not plan or not isinstance(plan.get("sections"), dict):
        return raw + (" " + KEEP if editing else ""), False
    sec, want_text, items = plan["sections"], bool(plan.get("text")), plan.get("text_items") or []
    lines = []
    for key, label in SEC_ORDER:
        v = str(sec.get(key) or "").strip()
        if key == "text":
            if want_text:
                if not v and items:
                    v = "Render exactly: " + ", ".join('"%s"' % t for t in items) + "."
                spelled = spell_out(items)
                if spelled:
                    v += " Spell each word letter by letter: " + "; ".join(spelled) + "."
                if v:
                    v += " Exact wording and spelling, legible; do not add any other text."
            else:
                v = NO_TEXT
        elif key == "preserve" and editing and "unchanged" not in v.lower():
            v = (v + " " if v else "") + KEEP
        if v:
            lines.append("%s: %s" % (label, v))
    if not lines:
        return raw + (" " + KEEP if editing else ""), False
    if not lines[0].startswith("Task:"):
        lines.insert(0, "Task: " + raw)
    return "\n".join(lines), True


def pick_size(flag, plan, raw, editing):
    """--size > оценка модели > слова запроса > auto. Правка фото без флага — auto (не навязываем форму)."""
    if flag:
        s = flag.strip().lower()
        if s in ASPECTS:
            return ASPECTS[s], "флаг --size " + s
        m = re.fullmatch(r"(\d{3,4})x(\d{3,4})", s)
        if s == "auto":
            return "auto", "флаг --size auto"
        if not m:
            fail("--size: ожидаю auto | square|portrait|story|poster|landscape|wide | WxH (стороны кратны 16)")
        w, h = int(m.group(1)), int(m.group(2))
        w, h = max(16, w - w % 16), max(16, h - h % 16)
        ratio = w / h
        if ratio > 3 or ratio < 1 / 3:
            fail("--size: соотношение сторон должно быть в пределах 1:3…3:1")
        if max(w, h) > 3840 or min(w, h) > 2160:
            fail("--size: максимум 3840x2160 (или 2160x3840)")
        return "%dx%d" % (w, h), "флаг --size (подогнан к кратности 16)"
    if editing:
        return "auto", "правка фото: размер исходника"
    a = str((plan or {}).get("aspect") or "").strip().lower()
    if a in ASPECTS:
        return ASPECTS[a], "оценка модели: " + a
    for rx, name in ASPECT_RE:
        if rx.search(raw or ""):
            return ASPECTS[name], "по запросу: " + name
    return "auto", "auto"


def call_openai(endpoint, payload, key):
    url = "https://api.openai.com/v1/images/" + endpoint
    try:
        return _http_json(url, payload, {"Authorization": "Bearer " + key}, timeout=API_TIMEOUT), None
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:600]
        return None, "HTTP %d: %s" % (e.code, body)
    except Exception as e:  # noqa: BLE001
        return None, str(e)[:200]


def main():
    ap = argparse.ArgumentParser(description="Картинки через OpenAI GPT-Image-2.5 (generate / edit)",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("mode", choices=("generate", "edit"))
    ap.add_argument("--raw", default="", help="дословный запрос пользователя (скрипт сам соберёт промпт)")
    ap.add_argument("--prompt", default="", help="готовый английский промпт (если уверен)")
    ap.add_argument("--image", action="append", default=[], help="исходное фото: путь или URL; повторяется, до 16")
    ap.add_argument("--mask", default="", help="маска (PNG с прозрачностью там, где менять)")
    ap.add_argument("--context", default="", help="факты для промпт-инженера")
    ap.add_argument("--research", default="", help="что уточнить в интернете перед сборкой промпта")
    ap.add_argument("--model", default=DEFAULT_MODEL, choices=tuple(MODELS) + tuple(MODELS.values()))
    ap.add_argument("--quality", default="", choices=("",) + QUALITIES)
    ap.add_argument("--background", default="", choices=("",) + BACKGROUNDS)
    ap.add_argument("--size", default="")
    ap.add_argument("--num", type=int, default=1)
    ap.add_argument("--format", default="", choices=("", "png", "jpeg", "webp"))
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--dry-run", action="store_true", help="собрать промпт и показать параметры, не рисуя")
    a = ap.parse_args()

    t0 = time.time()
    key = _env("OPENAI_API_KEY")
    if not key and not a.dry_run:
        fail("OPENAI_API_KEY не найден: ни в окружении, ни в .env профиля")
    editing = a.mode == "edit"
    if editing and not a.image:
        fail("режим edit требует хотя бы одно --image")
    if a.image and not editing:
        fail("исходные фото переданы — используй режим edit")
    if len(a.image) > MAX_IMAGES:
        fail("максимум %d исходных фото" % MAX_IMAGES)
    if not a.raw and not a.prompt:
        fail("нужен --raw (запрос пользователя) или --prompt")
    model = MODELS.get(a.model, a.model)

    urls = [to_url(p) for p in a.image]
    plan, source = None, "ручной --prompt"
    if a.prompt:
        prompt, structured = a.prompt + (" " + KEEP if editing and "unchanged" not in a.prompt.lower() else ""), False
    else:
        descriptions = describe_images(urls) if urls else []
        facts = "\n".join(x for x in (a.context.strip(), research(a.research)) if x)
        plan, source = plan_prompt(a.raw, descriptions, facts, editing)
        prompt, structured = build_prompt(plan, a.raw, editing)
        if not structured:
            source = source + " → промпт = запрос как есть"
    build_s = round(time.time() - t0, 1)

    want_text = bool((plan or {}).get("text"))
    transparent = bool((plan or {}).get("transparent")) or bool(TRANSPARENT_RE.search(a.raw or a.prompt))
    quality = a.quality or ("xhigh" if want_text else "high")
    background = a.background or ("transparent" if transparent else "auto")
    fmt = a.format or ("png" if background == "transparent" else "png")
    size, size_why = pick_size(a.size, plan, a.raw, editing)

    payload = {"model": model, "prompt": prompt, "n": max(1, min(4, a.num)), "quality": quality,
               "output_format": fmt, "background": background}
    if size != "auto":
        payload["size"] = size
    if editing:
        payload["images"] = [{"image_url": u} for u in urls]
        if a.mask:
            payload["mask"] = {"image_url": to_url(a.mask)}
    endpoint = "edits" if editing else "generations"

    if a.dry_run:
        print(json.dumps({"dry_run": True, "endpoint": endpoint, "model": model, "size": size, "size_why": size_why,
                          "quality": quality, "background": background, "format": fmt, "inputs": len(urls),
                          "prompt_source": source, "prompt_used": prompt, "plan": plan, "build_s": build_s},
                         ensure_ascii=False, indent=2))
        return 0

    resp, err = call_openai(endpoint, payload, key)
    if err and ("size" in err.lower() or "background" in err.lower() or "quality" in err.lower()):
        # «lean»-повтор (как у фермы): без доп. параметров, прежде чем сдаваться
        lean = {k: v for k, v in payload.items() if k in ("model", "prompt", "n", "images", "mask")}
        resp, err2 = call_openai(endpoint, lean, key)
        err = None if resp else err + " | lean: " + (err2 or "")
    if err:
        fail("OpenAI Images: " + err, endpoint=endpoint, model=model, prompt_used=prompt)

    home = os.environ.get("HERMES_HOME", "") or os.path.expanduser("~/.hermes")
    out_dir = a.out_dir or os.path.join(home, "cache", "images")
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for i, item in enumerate(resp.get("data") or [], 1):
        b64 = item.get("b64_json")
        if not b64:
            continue
        ext = {"jpeg": "jpg"}.get(resp.get("output_format") or fmt, resp.get("output_format") or fmt)
        p = os.path.join(out_dir, "openai_%s_%s%s.%s" % (a.mode, time.strftime("%Y%m%d-%H%M%S"), "" if i == 1 else "_%d" % i, ext))
        with open(p, "wb") as f:
            f.write(base64.b64decode(b64))
        paths.append(p)
    if not paths:
        fail("OpenAI вернул ответ без изображений", response=str(resp)[:300])
    print(json.dumps({"image": paths[0], "images": paths, "telegram": "MEDIA:" + paths[0],
                      "engine": "OpenAI GPT-Image-2.5 " + ("Sunburst" if "sunburst" in model else "Flare"),
                      "model": model, "endpoint": endpoint, "size": resp.get("size") or size, "size_why": size_why,
                      "quality": resp.get("quality") or quality, "background": resp.get("background") or background,
                      "prompt_source": source, "prompt_used": prompt,
                      "build_s": build_s, "elapsed_s": round(time.time() - t0, 1)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
