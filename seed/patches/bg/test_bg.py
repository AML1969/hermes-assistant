"""Тест сторожа на НАСТОЯЩЕМ реестре фоновых задач Hermes: зацикленная задача, «стоп», цена, расход за сутки. Без модели и сети."""
import json, os, sqlite3, sys, tempfile, threading, time
home = tempfile.mkdtemp(prefix="bgtest-")
os.environ.update(HERMES_HOME=home, VASARI_BG_DRY="1", TELEGRAM_HOME_CHANNEL="111")
sys.path.insert(0, "/opt/hermes-agent")
from tools import async_delegation as ad
from gateway import vasari_bg as b

def setcfg(**kw):
    c = {"enabled": True, "status_every_min": 0.02, "warn_min": 0.06, "stop_min": 0.12, "task_usd": 0, "daily_usd": 20,
         "creator_chat_id": "999", "label": "TEST"}
    c.update(kw); json.dump(c, open(os.path.join(home, "bg.json"), "w")); return b.cfg()

class Child:  # вместо дочернего агента: считает шаги и цену
    def __init__(self): self.session_estimated_cost_usd = 0.0; self.n = 0; self.stop = threading.Event()

def spawn(goal, price=0.0):
    ch = Child(); child_agents = [ch]
    def runner():  # «зациклилась»: крутится, пока не остановят
        while not ch.stop.is_set():
            ch.n += 1; ch.session_estimated_cost_usd += price; time.sleep(0.1)
        return {"results": [{"task_index": 0, "status": "interrupted", "summary": "частичный итог"}], "total_duration_seconds": 1}
    h = ad.dispatch_async_delegation_batch(goals=[goal], context=None, toolsets=None, role="leaf", model="m", session_key="agent:test",
        runner=runner, interrupt_fn=ch.stop.set, max_async_children=2, progress_fn=lambda: ([(child_agents[0].n, "web_search", time.time())], False))
    assert h["status"] == "dispatched", h
    return ch, h["delegation_id"]

def run(c, secs, until=None):
    end = time.time() + secs
    while time.time() < end:
        b._tick(c); time.sleep(0.3)
        if until and until(): return True
    return not until

def texts(chat): return [t for (cid, t, s) in b._sent if cid == chat]
ok = lambda cond, what: (print(("✅" if cond else "❌"), what), cond)[1]
good = True

# 1) зацикленная задача: квитанция → статус → предупреждение → автостоп по времени
c = setcfg(); ch, did = spawn("Собрать результаты торгов за пять лет по всем домам")
done = run(c, 20, until=lambda: did not in b._live())
u, cr = texts("111"), texts("999")
good &= ok(done and ch.stop.is_set(), "зацикленная задача остановлена сторожем и завершилась (шагов %d)" % ch.n)
good &= ok(u and u[0].startswith("🔄 Работаю в фоне: «Собрать результаты торгов"), "квитанция о запуске")
good &= ok(any(t.startswith("⏳") and "ищу в интернете" in t for t in u), "статус с шагами и занятием")
good &= ok(any(s for (cid, t, s) in b._sent if t.startswith("⏳")), "статус приходит без звука")
good &= ok(any(t.startswith("⚠️") for t in u) and any("⚠️" in t for t in cr), "предупреждение — человеку и креатору")
good &= ok(any(t.startswith("⛔") and "предел" in t for t in u) and any("⛔" in t and "время" in t for t in cr), "автостоп по времени — оба сообщения")
good &= ok(all("Собрать результаты" not in t for t in cr), "креатору текст задачи не уходит")
b._tick(c); good &= ok(did not in b._tasks, "задача снята с учёта после завершения")

# 2) «стоп» от человека
b._sent.clear(); c = setcfg(warn_min=50, stop_min=60, status_every_min=50)
ch1, d1 = spawn("Первая"); ch2, d2 = spawn("Вторая"); b._tick(c)
good &= ok(ad.dispatch_async_delegation_batch(goals=["Третья"], context=None, toolsets=None, role="leaf", model="m", session_key="agent:test",
        runner=lambda: {}, max_async_children=2)["status"] == "rejected", "третья задача сверх лимита 2 отклонена")
good &= ok(b.on_user_message("найди ещё про Твомбли", "agent:test") == 0 and not ch1.stop.is_set(), "обычное сообщение задачи не трогает")
n = b.on_user_message("Стоп!", "agent:test"); time.sleep(0.6)
good &= ok(n == 2 and ch1.stop.is_set() and ch2.stop.is_set(), "«стоп» остановил обе задачи сразу")
good &= ok(any(t.startswith("⛔ Останавливаю фоновую работу (задач: 2)") for t in texts("111")), "подтверждение «стоп» человеку")
good &= ok(run(c, 10, until=lambda: not b._live()), "после «стоп» задачи завершились")

# 3) автостоп по цене задачи
b._sent.clear(); c = setcfg(warn_min=50, stop_min=60, status_every_min=50, task_usd=0.5)
ch, did = spawn("Дорогая задача", price=0.05)
good &= ok(run(c, 15, until=lambda: did not in b._live()) and any("слишком дорогой" in t for t in texts("111")), "автостоп по цене одной задачи")

# 4) расход за сутки
b._sent.clear(); b._state = None
try: os.remove(os.path.join(home, "bg_state.json"))
except OSError: pass
db = sqlite3.connect(os.path.join(home, "state.db"))
db.execute("create table if not exists sessions (id text primary key, estimated_cost_usd real)")
def add(sid, cost):  # настоящая схема Hermes: заполняем обязательные поля
    cols = {"id": sid, "estimated_cost_usd": cost}
    for _, name, typ, notnull, dflt, pk in db.execute("pragma table_info(sessions)"):
        if notnull and dflt is None and name not in cols:
            cols[name] = 0 if any(k in (typ or "").upper() for k in ("INT", "REAL", "NUM")) else "test"
    db.execute("insert into sessions (%s) values (%s)" % (",".join(cols), ",".join("?" * len(cols))), list(cols.values())); db.commit()
add("s1", 47.5)
c = setcfg(task_usd=0)
good &= ok(b.spend_today(c) == 0.0, "первый запуск: прежние траты в «сегодня» не входят")
db.execute("update sessions set estimated_cost_usd = 60.0 where id='s1'"); db.commit(); add("s2", 9.0)
total = b.spend_today(c); good &= ok(abs(total - 21.5) < 1e-6, "прирост по сессиям: $%.2f" % total)
b._check_daily(c, total); b._check_daily(c, total)
good &= ok(len(texts("999")) == 1 and "порог ×1" in texts("999")[0], "сигнал креатору на $20 — один раз")
db.execute("update sessions set estimated_cost_usd = 30.0 where id='s2'"); db.commit()
total = b.spend_today(c); b._check_daily(c, total)
good &= ok(abs(total - 42.5) < 1e-6 and len(texts("999")) == 2 and "порог ×2" in texts("999")[1], "второй сигнал на $40")
b._state = None; good &= ok(abs(b.spend_today(c) - 42.5) < 1e-6, "состояние переживает перезапуск")
st = b._load_state(); st["date"] = "2000-01-01"; b._save_state()
good &= ok(b.spend_today(c) == 0.0 and b._load_state()["alerts"] == [], "новые сутки — счётчик с нуля")
assert good, "тест сторожа не прошёл"
print("ВСЁ ПРОШЛО")
