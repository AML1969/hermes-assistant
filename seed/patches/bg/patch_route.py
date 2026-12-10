import os, sys, shutil
root = os.environ.get("HERMES_SITE_PACKAGES", "/opt/hermes-agent")
p = os.path.join(root, "gateway", "run_turn_runner.py"); t = open(p).read()
MARK = "# vasari smart_route"
if MARK in t: print("уже"); sys.exit(0)
anchor = ("            model, runtime_kwargs = runner._resolve_session_agent_runtime(\n"
          "                source=ctx.source, session_key=ctx.session_key, user_config=ctx.user_config,\n"
          "            )\n")
assert t.count(anchor) == 1, "якорь не найден"
add = anchor + ("            " + MARK + "\n"
                "            try:\n"
                "                from gateway import vasari_route as _vr\n"
                "                model = _vr.pick(model, ctx, runner)\n"
                "            except Exception:\n"
                "                logger.debug('vasari route failed', exc_info=True)\n")
open(p, "w").write(t.replace(anchor, add))
shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "vasari_route.py"), os.path.join(root, "gateway", "vasari_route.py"))
print("патч применён")
