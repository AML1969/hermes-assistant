"""vasari bg — сторож фоновых задач (движок Vasari, 30.11.2026).

Фоновая задача = подзадача delegate_task: главный чат свободен, итог приходит новым сообщением.
Сторож — поток внутри шлюза, работает без модели и не тратит токены:
  • квитанция при запуске и статус каждые status_every_min минут — прямо в Telegram;
  • предупреждение на warn_min, автостоп на stop_min, автостоп по цене одной задачи task_usd;
  • «стоп» от человека останавливает фоновые задачи сразу (on_user_message, вызывается из vasari_route.pick);
  • расход за сутки по state.db (+ идущие подзадачи): сигнал креатору на daily_usd и на каждом кратном пороге.
Настройки: $HERMES_HOME/bg.json. Состояние: $HERMES_HOME/bg_state.json. Ошибка сторожа боту не мешает.
"""
import datetime, json, logging, os, re, sqlite3, threading, time, urllib.parse, urllib.request

logger = logging.getLogger("vasari.bg")
DEFAULTS = {"enabled": True, "tick_s": 30, "status_every_min": 5, "warn_min": 15, "stop_min": 30, "cron_stop_min": 60,
            "task_usd": 5.0, "daily_usd": 20.0, "daily_block_bg": False, "tz": "Europe/Paris",
            "creator_chat_id": "", "label": "Ассистент"}
STOP = re.compile(r"^\W*(стоп|stop|останови(те)?|отмени(те)?|отмена|прекрати(те)?|хватит)"
                  r"(\s+(фонов\w*|задач\w*|поиск\w*|работ\w*|это|вс[её]))*\W*$", re.I)
TOOLS = (("web_search", "ищу в интернете"), ("web_extract", "читаю страницы"), ("browser", "работаю в браузере"),
         ("vision", "рассматриваю изображения"), ("terminal", "обрабатываю данные"), ("execute_code", "обрабатываю данные"),
         ("read_file", "читаю файлы"), ("search_files", "читаю файлы"), ("write_file", "записываю результат"),
         ("patch", "записываю результат"), ("session_search", "смотрю прошлые разговоры"), ("skill", "сверяюсь с правилами"))
_thread = None
_tlock = threading.Lock()
_tasks = {}    # delegation_id -> состояние задачи в стороже
_routes = {}   # delegation_id -> "fast" | "deep": на какой модели сводить итог
_state = None  # расход за сутки (зеркало bg_state.json)
_sent = []     # в тестах: сюда вместо Telegram, если VASARI_BG_DRY=1


def _home():
    return os.environ.get("HERMES_HOME", "/root/.hermes")


def cfg():
    c = dict(DEFAULTS)
    try:
        with open(os.path.join(_home(), "bg.json"), encoding="utf-8") as f:
            c.update(json.load(f))
    except Exception:
        pass
    return c


def _send(chat_id, text, silent=False):
    """Сообщение в Telegram мимо модели. Токен в лог не попадает никогда."""
    if os.environ.get("VASARI_BG_DRY") == "1":
        _sent.append((str(chat_id), text, silent))
        return True
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token or not chat_id:
        return False
    data = urllib.parse.urlencode({"chat_id": str(chat_id), "text": text[:3900],
                                   "disable_notification": "true" if silent else "false"}).encode()
    try:
        with urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % token, data=data, timeout=10) as r:
            return r.status == 200
    except Exception as e:
        logger.warning("vasari bg: сообщение не ушло (%s)", type(e).__name__)
        return False


def _to_user(text, silent=False):
    return _send(os.environ.get("TELEGRAM_HOME_CHANNEL", ""), text, silent)


def _to_creator(c, text):
    return _send(c.get("creator_chat_id") or "", "%s · %s" % (c.get("label") or "bot", text))


def _is_cron(rec):
    return str(rec.get("goal") or "").startswith("Manual run of cron job")


def _goal(rec):
    goals = rec.get("goals") or []
    g = " ".join(str((goals[0] if goals else rec.get("goal")) or "задача").split())
    m = re.match(r"Manual run of cron job '([^']+)'", g)
    if m:
        g = "выпуск по расписанию — " + m.group(1)
    g = g[:140] + "…" if len(g) > 140 else g
    return g + (" (и ещё %d)" % (len(goals) - 1) if len(goals) > 1 else "")


def _agents(fn):
    """Дочерние агенты подзадачи — из замыкания progress_fn (delegate_tool_dispatch._dispatch_unit)."""
    for cell in getattr(fn, "__closure__", None) or ():
        try:
            v = cell.cell_contents
        except Exception:
            continue
        if isinstance(v, (list, tuple)) and v and all(hasattr(a, "session_estimated_cost_usd") for a in v):
            return list(v)
    return []


def _sample(rec):
    """(шагов, текущий инструмент, цена в $) по живой подзадаче."""
    steps, tool, cost = 0, None, 0.0
    fn = rec.get("progress_fn")
    try:
        token, _ = fn()
        for part in token or ():
            if isinstance(part, (list, tuple)) and len(part) >= 2:
                steps += int(part[0] or 0)
                tool = tool or part[1]
    except Exception:
        pass
    for a in _agents(fn):
        try:
            cost += float(getattr(a, "session_estimated_cost_usd", 0.0) or 0.0)
        except Exception:
            pass
    return steps, tool, cost


def _doing(tool):
    t = str(tool or "").lower()
    if not t:
        return "обдумываю и свожу найденное"
    for key, text in TOOLS:
        if key in t:
            return text
    return "работаю с инструментами"


def _live():
    from tools import async_delegation as ad
    with ad._records_lock:
        return {did: r for did, r in ad._records.items() if r.get("status") in ("running", "stalling")}


def _interrupt(rec):
    fn = rec.get("interrupt_fn")
    if not callable(fn):
        return False
    try:
        fn()
        return True
    except Exception:
        logger.warning("vasari bg: остановка не прошла", exc_info=True)
        return False


def _mins(sec):
    return max(1, int(round(sec / 60.0)))


def _stop(did, rec, t, why, user_text, c, creator=True):
    ok = _interrupt(rec)
    t.update(stopped=why, stop_ts=time.time())
    logger.warning("vasari bg: задача %s остановлена (%s), шагов %s, ~$%.2f, сигнал=%s", did, why, t.get("steps"), t.get("cost") or 0.0, ok)
    if user_text:
        _to_user(user_text)
    if creator:
        _to_creator(c, "⛔ фоновая задача остановлена (%s): шла %d мин, шагов %s, ~$%.2f" % (
            why, _mins(time.time() - t["started"]), t.get("steps"), t.get("cost") or 0.0))


# ── расход за сутки ──────────────────────────────────────────────────────────────────────────────────────────

def _state_path():
    return os.path.join(_home(), "bg_state.json")


def _load_state():
    global _state
    if _state is None:
        try:
            with open(_state_path(), encoding="utf-8") as f:
                _state = json.load(f)
        except Exception:
            _state = {}
    return _state


def _save_state():
    try:
        tmp = _state_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_state, f, ensure_ascii=False)
        os.replace(tmp, _state_path())
    except Exception:
        logger.debug("vasari bg: состояние не записалось", exc_info=True)


def _today(c):
    try:
        import zoneinfo
        return datetime.datetime.now(zoneinfo.ZoneInfo(c.get("tz") or "UTC")).strftime("%Y-%m-%d")
    except Exception:
        return datetime.datetime.utcnow().strftime("%Y-%m-%d")


def _session_costs():
    con = sqlite3.connect("file:%s?mode=ro" % os.path.join(_home(), "state.db"), uri=True, timeout=5)
    try:
        return {str(sid): float(cost or 0.0) for sid, cost in con.execute("select id, coalesce(estimated_cost_usd, 0) from sessions")}
    finally:
        con.close()


def spend_today(c=None, inflight=0.0):
    """Расход за сегодня в $ (оценка Hermes): прирост по всем сессиям state.db с полуночи + идущие подзадачи."""
    c = c or cfg()
    st = _load_state()
    try:
        costs = _session_costs()
    except Exception:
        logger.debug("vasari bg: state.db не прочитан", exc_info=True)
        return float(st.get("spent") or 0.0) + inflight
    today = _today(c)
    if "last" not in st:  # первый запуск: потраченное раньше в «сегодня» не входит
        st.update(date=today, spent=0.0, last=costs, alerts=[])
    else:
        if st.get("date") != today:
            st.update(date=today, spent=0.0, alerts=[])
        last = st.get("last") or {}
        st["spent"] = round(float(st.get("spent") or 0.0) + sum(max(0.0, v - float(last.get(k, 0.0))) for k, v in costs.items()), 4)
        st["last"] = costs
    _save_state()
    return float(st["spent"]) + inflight


def _check_daily(c, total):
    """Сигнал креатору на каждом кратном daily_usd пороге (20, 40, 60 …) — один раз за сутки на порог."""
    limit = float(c.get("daily_usd") or 0)
    if limit <= 0:
        return False
    st = _load_state()
    level = int(total // limit)
    done = st.setdefault("alerts", [])
    if level >= 1 and level not in done:
        done.extend(n for n in range(1, level + 1) if n not in done)
        _save_state()
        _to_creator(c, "💸 расход за сегодня — $%.2f (лимит $%.0f в день, порог ×%d). Оценка Hermes." % (total, limit, level))
    return total >= limit


# ── один проход сторожа ──────────────────────────────────────────────────────────────────────────────────────

def _tick(c):
    now = time.time()
    live = _live()
    samples = {did: _sample(rec) for did, rec in live.items()}
    total = spend_today(c, sum(s[2] for s in samples.values()))
    over = _check_daily(c, total)
    for did, rec in live.items():
        steps, tool, cost = samples[did]
        t = _tasks.get(did)
        if t is None:
            t = _tasks[did] = {"started": float(rec.get("dispatched_at") or now), "last_status": now, "warned": False, "stopped": None,
                               "stop_ts": 0.0, "kicks": 0, "goal": _goal(rec), "skey": rec.get("session_key") or "", "cron": _is_cron(rec)}
            _remember_route(did, t["skey"])
            logger.info("vasari bg: новая фоновая задача %s", did)
            _to_user("🔄 Работаю в фоне: «%s».\nЧат свободен — можно писать мне дальше. Каждые %d мин сообщаю, как идёт дело. "
                     "Остановить: напишите «стоп»." % (t["goal"], int(c["status_every_min"])))
        t.update(steps=steps, cost=cost)
        age = now - t["started"]
        if t["stopped"]:
            if now - t["stop_ts"] >= 120 and t["kicks"] < 3:  # не остановилась — повторяем сигнал
                t["kicks"] += 1
                t["stop_ts"] = now
                _interrupt(rec)
            continue
        stop_min = float(c["cron_stop_min"] if t["cron"] else c["stop_min"])
        if c.get("task_usd") and cost >= float(c["task_usd"]):
            _stop(did, rec, t, "цена задачи", "⛔ Фоновая задача остановлена — она вышла слишком дорогой: «%s». "
                  "Сейчас пришлю то, что уже собрано." % t["goal"], c)
        elif age >= stop_min * 60:
            _stop(did, rec, t, "время", "⛔ Фоновая задача остановлена — она шла %d мин, это предел: «%s». "
                  "Сейчас пришлю то, что уже собрано." % (_mins(age), t["goal"]), c)
        elif over and c.get("daily_block_bg"):
            _stop(did, rec, t, "лимит дня", "⛔ Фоновая задача остановлена: «%s». На сегодня лимит фоновой работы исчерпан — "
                  "основной чат работает как обычно." % t["goal"], c)
        elif age >= float(c["warn_min"]) * 60 and not t["warned"]:
            t.update(warned=True, last_status=now)
            _to_user("⚠️ Фоновая задача идёт уже %d мин: «%s». Шагов сделано: %d. Если результат уже не нужен — напишите «стоп». "
                     "Через %d мин она остановится сама, и я пришлю собранное." % (
                         _mins(age), t["goal"], steps, max(1, int(round(stop_min - age / 60.0)))))
            _to_creator(c, "⚠️ фоновая задача идёт %d мин, шагов %d, ~$%.2f" % (_mins(age), steps, cost))
        elif now - t["last_status"] >= float(c["status_every_min"]) * 60:
            t["last_status"] = now
            _to_user("⏳ Фоновая задача идёт %d мин: «%s». Шагов сделано: %d. Сейчас %s." % (
                _mins(age), t["goal"], steps, _doing(tool)), silent=True)
    for did in [d for d in _tasks if d not in live]:
        t = _tasks.pop(did)
        logger.info("vasari bg: задача %s завершилась (остановка=%s, шагов %s, ~$%.2f, %d мин)", did, t.get("stopped"),
                    t.get("steps"), t.get("cost") or 0.0, _mins(now - t["started"]))


def _loop():
    logger.info("vasari bg: сторож фоновых задач запущен")
    while True:
        c = cfg()
        try:
            if c.get("enabled"):
                _tick(c)
        except Exception:
            logger.warning("vasari bg: сбой прохода", exc_info=True)
        time.sleep(max(5.0, float(c.get("tick_s") or 30)))


def ensure_started():
    global _thread
    with _tlock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(target=_loop, name="vasari-bg-watchdog", daemon=True)
        _thread.start()


# ── вызывается из vasari_route ───────────────────────────────────────────────────────────────────────────────

def _remember_route(did, skey):
    try:
        from gateway import vasari_route as vr
        last = vr._LAST.get(skey)
        _routes[did] = last[0] if last else "deep"
        while len(_routes) > 60:
            _routes.pop(next(iter(_routes)))
    except Exception:
        pass


def route_of(did):
    return _routes.get(did)


def is_stop(text):
    return bool(STOP.match((text or "").strip()))


def on_user_message(text, skey=""):
    """«стоп» от человека: останавливаем все идущие фоновые задачи сразу, не дожидаясь модели. → сколько остановлено."""
    c = cfg()
    if not c.get("enabled") or not is_stop(text):
        return 0
    n = 0
    for did, rec in _live().items():
        t = _tasks.get(did)
        if t is None:
            t = _tasks[did] = {"started": float(rec.get("dispatched_at") or time.time()), "last_status": time.time(), "warned": False,
                               "stopped": None, "stop_ts": 0.0, "kicks": 0, "goal": _goal(rec), "skey": rec.get("session_key") or "",
                               "cron": _is_cron(rec)}
        if t["stopped"]:
            continue
        _stop(did, rec, t, "по слову «стоп»", None, c, creator=False)
        n += 1
    if n:
        threading.Thread(target=_to_user, daemon=True, args=(
            "⛔ Останавливаю фоновую работу (задач: %d). Сейчас пришлю то, что уже собрано." % n,)).start()
    return n
