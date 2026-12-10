import sys; sys.path.insert(0, "/opt/hermes-agent")
from gateway import vasari_route as v
cases = [("Напомни завтра в 10 позвонить в галерею", "fast"), ("Запиши встречу в среду в 16:00", "fast"),
         ("Переведи на английский: спасибо за приглашение", "fast"), ("Что скажете о цене на эту работу Твомбли на аукционе?", "deep"),
         ("[Image attached at: /x.jpg] Что это?", "deep"), ("Сделай разбор рынка Lucy Bull за год", "deep"),
         ("Привет!", "fast"), ("Найди такси из аэропорта Праги", "fast"),
         ("стоп", "fast"), ("Останови задачу!", "fast"), ("Отмени поиск", "fast"),
         ("[ASYNC DELEGATION COMPLETE — deleg_abc123]\nA background subagent... аукцион Sotheby", "deep")]
ok = True
for txt, exp in cases:
    got, why = v.decide(txt, "t")
    print(("✅" if got == exp else "❌"), got, f"({why})", "|", txt); ok &= got == exp
assert ok, "тест маршрутизации не прошёл"

from gateway import vasari_bg as b
b._routes["deleg_f00d"] = "fast"
got, why = v.decide("[ASYNC DELEGATION COMPLETE — deleg_f00d]\nрынок, аукцион, оценка", "t")
print(("✅" if got == "fast" else "❌"), got, f"({why})", "| итог фоновой задачи, запущенной на быстрой модели"); assert got == "fast"
for txt, exp in [("стоп", True), ("Стоп!", True), ("останови поиск", True), ("хватит", True), ("отмена", True),
                 ("стоп, не то — найди лучше про Твомбли", False), ("Остановимся в отеле у вокзала", False), ("", False)]:
    got = b.is_stop(txt); print(("✅" if got == exp else "❌"), got, "| is_stop:", repr(txt)); assert got == exp

# pick_rt: смена провайдера при переходе deep ↔ fast
import json, os, tempfile
home = tempfile.mkdtemp(); os.environ["HERMES_HOME"] = home
json.dump({"enabled": True, "fast": "deepseek-v4-pro", "fast_provider": "deepseek", "deep": "claude-sonnet-5-5",
           "deep_provider": "anthropic", "classifier": "x"}, open(home + "/route.json", "w"))
import gateway.run as gr
gr._resolve_runtime_agent_kwargs_for_provider = lambda prov, target_model=None: {"provider": prov, "api_key": "k", "model": target_model}
class R:
    def _session_model_override(self, k): return None
class C:
    def __init__(s, m): s.message, s.session_key = m, "s1"
m, rt = v.pick_rt("deepseek-v4-pro", {"provider": "deepseek"}, C("Сделай разбор рынка Lucy Bull"), R())
print(("✅" if (m, rt["provider"]) == ("claude-sonnet-5-5", "anthropic") else "❌"), m, rt["provider"], "| deepseek → разбор"); assert (m, rt["provider"]) == ("claude-sonnet-5-5", "anthropic") and "model" not in rt
m, rt = v.pick_rt("deepseek-v4-pro", {"provider": "deepseek"}, C("Напомни завтра позвонить"), R())
print(("✅" if (m, rt["provider"]) == ("deepseek-v4-pro", "deepseek") else "❌"), m, rt["provider"], "| deepseek → поручение"); assert (m, rt["provider"]) == ("deepseek-v4-pro", "deepseek")
m, rt = v.pick_rt("gpt-5.4", {"provider": "openai-api"}, C("Сделай разбор рынка"), R())
print(("✅" if m == "gpt-5.4" else "❌"), m, "| запасная модель не трогается"); assert m == "gpt-5.4"
