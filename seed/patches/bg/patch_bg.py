"""Патч 1.3-bg: сторож фоновых задач стартует вместе со шлюзом; модули vasari_bg / vasari_route — в gateway/."""
import os, sys, shutil
root = os.environ.get("HERMES_SITE_PACKAGES", "/opt/hermes-agent")
here = os.path.dirname(os.path.abspath(__file__))
for name in ("vasari_bg.py", "vasari_route.py"):
    shutil.copy(os.path.join(here, name), os.path.join(root, "gateway", name))
p = os.path.join(root, "gateway", "run_startup.py"); t = open(p, encoding="utf-8").read()
MARK = "# vasari bg_watchdog"
anchor = '            logger.info("Gateway running with %s platform(s)", connected_count)\n'
assert MARK in t or t.count(anchor) == 1, "якорь не найден"
add = anchor + ("        " + MARK + "\n"
                "        try:\n"
                "            from gateway import vasari_bg as _vb\n"
                "            _vb.ensure_started()\n"
                "        except Exception:\n"
                "            logger.debug('vasari bg start failed', exc_info=True)\n")
if MARK not in t: open(p, "w", encoding="utf-8").write(t.replace(anchor, add))
print("патч применён")
p2 = os.path.join(root, "gateway", "run_turn_runner.py"); t2 = open(p2, encoding="utf-8").read()
old = "                model = _vr.pick(model, ctx, runner)\n"
new = "                model, runtime_kwargs = _vr.pick_rt(model, runtime_kwargs, ctx, runner)\n"
if new not in t2:
    assert t2.count(old) == 1, "вызов pick не найден"
    open(p2, "w", encoding="utf-8").write(t2.replace(old, new))
print("маршрутизация между провайдерами включена")
