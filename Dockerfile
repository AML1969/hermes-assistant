# ============================================================================
# hermes-assistant — «пустой» личный ассистент в Telegram на Hermes Agent 0.21.5
# (Nous Research, tag v2026.9.24). Один ключ: OpenAI. Основная модель GPT-6 Luna (усилие medium),
# переключение на любую модель OpenAI — голосом или текстом в чате.
#
# Почему editable-install из клона тега: с 0.21 апстрим не собирает wheel/sdist
# («distributed via shell installer, Docker image, or Nix»), а пакет без дерева теряет locales/,
# встроенные навыки и манифесты плагинов.
# ============================================================================
FROM python:3.12-slim
SHELL ["/bin/bash","-o","pipefail","-c"]

ARG HERMES_VERSION=0.21.5
ARG HERMES_GIT_TAG=v2026.9.24
ARG HERMES_GIT_URL=https://github.com/NousResearch/hermes-agent.git

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    HERMES_HOME=/root/.hermes \
    HERMES_ENV=/root/.hermes/.env \
    HERMES_WORKSPACE=/root/hermes-workspace \
    HERMES_SRC=/opt/hermes-agent

# Минимум системных пакетов: git/curl (навыки, MCP), ffmpeg (голосовые), ripgrep (поиск по файлам),
# poppler-utils (чтение PDF), tini (PID 1). Остальное агент или владелец доставит сам.
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates git ripgrep ffmpeg openssl tini procps file poppler-utils jq \
    && rm -rf /var/lib/apt/lists/*

# Hermes: клон тега без истории + editable-install. Extras: messaging (Telegram), voice (STT/TTS),
# vision, mcp, google (библиотеки для навыка Google Workspace — подключение владелец делает сам).
# ddgs — бесключевой веб-поиск.
RUN git clone --depth 1 --branch "${HERMES_GIT_TAG}" "${HERMES_GIT_URL}" "${HERMES_SRC}" \
    && rm -rf "${HERMES_SRC}/.git" \
    && pip install -e "${HERMES_SRC}[messaging,voice,vision,mcp,google]" "ddgs==9.14.4" \
    && python -c "from importlib.metadata import version as v; h=v('hermes-agent'); \
assert h=='${HERMES_VERSION}', h; print('[build] hermes-agent', h)" \
    && hermes --version

# Патчи к дереву Hermes (манифест seed/patches/patches.txt, порядок важен). Каждый патч идемпотентен,
# ищет свой якорь и откатывается при ошибке компиляции.
COPY seed/patches/ /opt/hermes-seed/patches/
RUN set -eu; \
    SP="$(python -c 'import gateway,os;print(os.path.dirname(os.path.dirname(os.path.abspath(gateway.__file__))))')"; \
    [ "$SP" = "${HERMES_SRC}" ] || { echo "[build] FATAL: gateway импортируется не из ${HERMES_SRC}, а из $SP"; exit 1; }; \
    export HERMES_SITE_PACKAGES="$SP"; N=0; \
    for p in $(grep -vE '^[[:space:]]*(#|$)' /opt/hermes-seed/patches/patches.txt); do \
        N=$((N+1)); echo "[build] patch ${p}"; python "/opt/hermes-seed/patches/${p}"; \
    done; \
    echo "[build] applied $N patches"; \
    find "$SP" -name '*.bak-*' -delete 2>/dev/null || true; \
    mkdir -p /tmp/hh && HERMES_HOME=/tmp/hh python -c "import gateway.stream_consumer, gateway.platforms.base, \
tools.send_message_senders, tools.skill_manager_tool, plugins.platforms.telegram.adapter; print('[build] import smoke OK')" \
    && rm -rf /tmp/hh

COPY seed/ /opt/hermes-seed/
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 755 /usr/local/bin/entrypoint.sh /opt/hermes-seed/tools/switch_model.py \
    && ln -sf /opt/hermes-seed/tools/switch_model.py /usr/local/bin/switch-model \
    && python -c "import yaml; c=yaml.safe_load(open('/opt/hermes-seed/config.yaml')); \
print('[build] seed model:', c['model']['provider'], c['model']['default'], '| effort', c['agent']['reasoning_effort'])"

LABEL org.opencontainers.image.title="hermes-assistant" \
      org.opencontainers.image.version="1.0" \
      org.opencontainers.image.description="Личный ассистент в Telegram на Hermes Agent 0.21.5; OpenAI GPT-6 Luna по умолчанию"

HEALTHCHECK --interval=60s --timeout=10s --start-period=120s --retries=3 \
  CMD pgrep -f "hermes.*gateway" >/dev/null || exit 1
ENTRYPOINT ["/usr/bin/tini","--","/usr/local/bin/entrypoint.sh"]
