# ============================================================================
# hermes-assistant 2.0 — личный ассистент в Telegram на движке Vasari / Amlai, мозг — OpenAI.
# Hermes Agent 0.21.5 (Nous Research, tag v2026.9.24) + патчи фермы + сторож фоновых задач +
# Hindsight-клиент + документы (pandoc, WeasyPrint, LibreOffice, pymupdf, tesseract, openpyxl) + Node (презентации).
#
# Почему editable-install из клона тега: с 0.21 апстрим не собирает wheel/sdist, а пакет без дерева
# теряет locales/, встроенные навыки и манифесты плагинов.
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
    TASKS_DIR=/root/hermes-workspace/tasks \
    HF_HOME=/root/.hermes/cache/hf \
    HERMES_SRC=/opt/hermes-agent

# Системные пакеты: документы (pandoc, LibreOffice, poppler), OCR (tesseract rus/eng/ukr), шрифты, ffmpeg (голос),
# imagemagick, Node 22 (pptxgenjs для презентаций, Perplexity-скрипт).
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates git ripgrep ffmpeg openssl tini procps rsync openssh-client jq \
        pandoc libreoffice-writer libreoffice-impress libreoffice-calc poppler-utils \
        fonts-liberation fonts-dejavu fonts-crosextra-carlito fonts-crosextra-caladea \
        imagemagick file libharfbuzz-subset0 \
        tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng tesseract-ocr-ukr \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && npm install -g pptxgenjs@4.0.1 && npm cache clean --force \
    && rm -rf /var/lib/apt/lists/*

# Hermes + библиотеки документов. Extras: messaging (Telegram), voice, vision, google (навык Google Workspace), mcp.
RUN git clone --depth 1 --branch "${HERMES_GIT_TAG}" "${HERMES_GIT_URL}" "${HERMES_SRC}" \
    && rm -rf "${HERMES_SRC}/.git" \
    && pip install -e "${HERMES_SRC}[messaging,voice,vision,google,mcp]" \
        "ddgs==9.14.4" "markitdown[pptx]==0.1.6" "hindsight-client==0.10.2" \
        "scipy==1.18.0" "pdf2image==1.17.0" \
        "pymupdf==1.28.2" "openpyxl==3.1.5" "pandas==2.3.1" "pytesseract==0.3.13" \
        "av==17.0.1" "weasyprint==70.0" \
    && python -c "from importlib.metadata import version as v; h=v('hermes-agent'); \
assert h=='${HERMES_VERSION}', h; print('[build] hermes-agent', h, '| hindsight-client', v('hindsight-client'))" \
    && python -c "import fitz, openpyxl, pandas, pytesseract, weasyprint; print('[build] docs libs OK')" \
    && hermes --version

# Патчи (манифест seed/patches/patches.txt): набор фермы + приветствие по /start + сторож фоновых задач.
COPY seed/patches/ /opt/hermes-seed/patches/
RUN set -eu; \
    SP="$(python -c 'import gateway,os;print(os.path.dirname(os.path.dirname(os.path.abspath(gateway.__file__))))')"; \
    [ "$SP" = "${HERMES_SRC}" ] || { echo "[build] FATAL: gateway импортируется не из ${HERMES_SRC}, а из $SP"; exit 1; }; \
    export HERMES_SITE_PACKAGES="$SP"; N=0; \
    for p in $(grep -vE '^[[:space:]]*(#|$)' /opt/hermes-seed/patches/patches.txt); do \
        N=$((N+1)); echo "[build] patch ${p}"; python "/opt/hermes-seed/patches/${p}"; \
    done; \
    echo "[build] applied $N patches"; \
    grep -q "vasari smart_route" "$SP/gateway/run_turn_runner.py"; grep -q "vasari bg_watchdog" "$SP/gateway/run_startup.py"; \
    find "$SP" -name '*.bak-*' -delete 2>/dev/null || true; \
    mkdir -p /tmp/hh && HERMES_HOME=/tmp/hh python -c "import gateway.stream_consumer, gateway.platforms.base, \
tools.send_message_senders, tools.skill_manager_tool, plugins.platforms.telegram.adapter, gateway.run_startup, \
gateway.run_turn_runner, gateway.vasari_bg, gateway.vasari_route; print('[build] import smoke OK')" \
    && rm -rf /tmp/hh

COPY seed/ /opt/hermes-seed/
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 755 /usr/local/bin/entrypoint.sh /opt/hermes-seed/tools/switch_model.py /opt/hermes-seed/render_seed.py \
    && ln -sf /opt/hermes-seed/tools/switch_model.py /usr/local/bin/switch-model \
    && HERMES_HOME=/tmp/rh HERMES_WORKSPACE=/tmp/rw python /opt/hermes-seed/render_seed.py \
    && rm -rf /tmp/rh /tmp/rw

ENV NODE_PATH=/usr/lib/node_modules
LABEL org.opencontainers.image.title="hermes-assistant" \
      org.opencontainers.image.version="2.0" \
      org.opencontainers.image.description="Личный ассистент в Telegram на Hermes Agent 0.21.5 (движок Vasari/Amlai); OpenAI GPT-6 Luna по умолчанию"

HEALTHCHECK --interval=60s --timeout=10s --start-period=180s --retries=3 \
  CMD pgrep -f "hermes.*gateway" >/dev/null || exit 1
ENTRYPOINT ["/usr/bin/tini","--","/usr/local/bin/entrypoint.sh"]
