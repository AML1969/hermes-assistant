"""vasari smart_route — выбор модели на каждое сообщение (движок Vasari, 30.11.2026).

Простое (календарь, напоминания, письма, переводы, поездки, Диск, быт) → быстрая модель (Sonnet).
Искусствоведческое и сложное (разбор работ, рынок, оценка, провенанс, исследования, фото и документы) → Opus.
Настройки: $HERMES_HOME/route.json {"enabled": true, "fast": "...", "deep": "...", "classifier": "..."}.
Работает, когда сессия на одной из двух моделей (fast/deep) и нет ручного /model. Любая ошибка → модель не меняется.
С 01.12.2026: fast и deep могут быть у разных провайдеров (fast_provider / deep_provider) — pick_rt меняет и модель, и доступ.
С 30.11.2026 (1.3-bg): «стоп» → сторож фоновых задач (vasari_bg); итог фоновой задачи сводит та же модель, что её запускала.
"""
import json, logging, os, re, time
logger = logging.getLogger("vasari.route")
_LAST = {}  # session_key -> (route, ts)

DEEP = re.compile(r"худож|картин|живопис|скульпт|инсталляц|аукцион|торгах|торгов|\bлот|эстимейт|оценк|провенанс|атрибуц|подлинн|"
                  r"коллекц|собрани|досье|искусств|арт-?рын|art market|галере|музе|разбор|разбер|проанализ|анализ|сравни|исследов|"
                  r"справк|отч[её]т|стратег|инвест|рейтинг|индекс|тренд|рынок|рынк|arthur|artsy|sotheby|christie|phillips|"
                  r"liveauction|бюллетен|подробн|глубж|объясни почему", re.I)
SIMPLE = re.compile(r"напомн|напомин|запиш|внеси|календар|задач|встреч|письм|отправ|перевед|перевод|погод|который час|"
                    r"привет|спасибо|доброе утро|добрый|папк|диск|ссылк|адрес|телефон|номер|whatsapp|вотсап|ватсап|контакт|"
                    r"билет|отел|рейс|такси|маршрут|сколько ехать|список дел|дела на|голосов", re.I)
ACTION = re.compile(r"^\W*(напомн|напомин|запиш|внеси|добавь в календар|поставь|перевед|отправь|напиши письм)|календар", re.I)
MEDIA = re.compile(r"\[Image attached|\[The user sent a (text )?document|\[Replied-to image|Фото от ", re.I)
ASYNC = re.compile(r"\[ASYNC DELEGATION")
FOLLOWUP = re.compile(r"^\W*(а |и |ещё|еще|почему|зачем|подробн|дальше|продолж|да\b|нет\b|ок\b|хорошо|понял|поняла|а если)", re.I)

def _cfg():
    try:
        home = os.environ.get("HERMES_HOME", "/root/.hermes")
        return json.load(open(os.path.join(home, "route.json")))
    except Exception:
        return {}

def _text(msg):
    if isinstance(msg, str): return msg
    if isinstance(msg, list):
        return " ".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in msg)
    return str(msg or "")

def _classify_llm(text, model):
    try:
        import anthropic
        c = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"), timeout=5.0, max_retries=0)
        r = c.messages.create(model=model, max_tokens=5, messages=[{"role": "user", "content":
            "Ассистент искусствоведа. Сообщение пользователя:\n«" + text[:1500] + "»\n\n"
            "Ответь одним словом: DEEP — если нужен глубокий анализ (искусство, рынок, оценка, исследование, сложное рассуждение, "
            "длинный документ); FAST — если это бытовое или простое (календарь, напоминание, письмо, перевод, поездка, справочный вопрос)."}])
        out = "".join(getattr(b, "text", "") for b in r.content).upper()
        return "deep" if "DEEP" in out else "fast"
    except Exception as e:
        logger.debug("route classifier failed: %s", e)
        return None

def _is_stop(t):
    try:
        from gateway import vasari_bg as _bg
        return _bg.is_stop(t)
    except Exception:
        return False

def _bg_route(t, skey):
    """Итог фоновой задачи сводит та модель, на которой шёл запустивший её ход."""
    try:
        from gateway import vasari_bg as _bg
        m = re.search(r"deleg_[0-9a-zA-Z]+", t[:600])
        r = _bg.route_of(m.group(0)) if m else None
        if r: return r
    except Exception:
        pass
    last = _LAST.get(skey)
    return last[0] if last else "deep"

def decide(text, session_key):
    t = text.strip()
    if ASYNC.search(t[:600]): return _bg_route(t, session_key), "итог фоновой задачи"
    if _is_stop(t): return "fast", "стоп"
    if MEDIA.search(t): return "deep", "фото/документ"
    body = MEDIA.sub("", t)
    if ACTION.search(body): return "fast", "поручение"
    if DEEP.search(body): return "deep", "ключевые слова"
    last = _LAST.get(session_key)
    if last and time.time() - last[1] < 1800 and len(body) < 90 and FOLLOWUP.search(body) and not SIMPLE.search(body):
        return last[0], "продолжение"
    if SIMPLE.search(body): return "fast", "бытовое"
    if len(body) > 600: return "deep", "длинное"
    llm = _classify_llm(body, _cfg().get("classifier", "claude-haiku-5-5"))
    if llm: return llm, "классификатор"
    return "deep", "по умолчанию"

def pick(model, ctx, runner):
    try:  # сторож фоновых задач: живёт независимо от маршрутизации
        from gateway import vasari_bg as _bg
        _bg.ensure_started()
        _bg.on_user_message(_text(getattr(ctx, "message", "")), getattr(ctx, "session_key", "") or "")
    except Exception:
        logger.debug("vasari bg hook failed", exc_info=True)
    cfg = _cfg()
    if not cfg.get("enabled"): return model
    fast, deep = cfg.get("fast", "claude-sonnet-5-5"), cfg.get("deep", "claude-opus-5-5")
    skey = getattr(ctx, "session_key", "") or ""
    if model not in (fast, deep): return model  # запасная модель или что-то своё — не трогаем
    try:
        if runner._session_model_override(skey) is not None: return model  # ручной /model важнее
    except Exception:
        pass
    route, why = decide(_text(getattr(ctx, "message", "")), skey)
    _LAST[skey] = (route, time.time())
    chosen = fast if route == "fast" else deep
    logger.info("vasari route: %s (%s) → %s", route, why, chosen)
    return chosen

def pick_rt(model, rt, ctx, runner):
    """Как pick, но если выбранная модель у другого провайдера — подменяет и доступ (ключ, адрес, режим API)."""
    new = pick(model, ctx, runner)
    if new == model:
        return model, rt
    cfg = _cfg()
    prov = cfg.get("deep_provider") if new == cfg.get("deep") else cfg.get("fast_provider")
    if not prov or prov == (rt or {}).get("provider"):
        return new, rt
    try:
        from gateway.run import _resolve_runtime_agent_kwargs_for_provider
        nrt = _resolve_runtime_agent_kwargs_for_provider(prov, target_model=new)
        nrt.pop("_fallback_notice", None)
        nrt.pop("model", None)
        logger.info("vasari route: провайдер %s → %s", (rt or {}).get("provider"), prov)
        return new, nrt
    except Exception as e:
        logger.warning("vasari route: провайдер %s недоступен (%s) — остаюсь на %s", prov, type(e).__name__, model)
        return model, rt
