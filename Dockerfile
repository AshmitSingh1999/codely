# Prep Forge in one container: the interface on 3210, the API inside only.
FROM node:24-trixie-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build && mkdir -p public

# Claude Code, for the coach and Research. Everything else works without signing in.
FROM node:24-trixie-slim AS claude
ARG CLAUDE_CODE_VERSION=2.1.352
RUN npm install -g --no-audit --no-fund @anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}

FROM python:3.14-slim-trixie
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=claude /usr/local/bin/claude /usr/local/bin/claude
# g++ runs the C++ you write in the editor.
RUN apt-get update && apt-get install -y --no-install-recommends g++ && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt backend/
RUN pip install --no-cache-dir --root-user-action=ignore -r backend/requirements.txt tzdata
COPY backend/app backend/app
COPY content content
COPY docker/run.sh docker/run.sh
RUN sed -i 's/\r$//' docker/run.sh
COPY --from=web /web/.next/standalone web
COPY --from=web /web/.next/static web/.next/static
COPY --from=web /web/public web/public
RUN useradd --create-home prep && mkdir -p data /home/prep/.claude && chown -R prep:prep data /home/prep/.claude web/.next
USER prep
ENV PREP_DOCKER=1 CLAUDE_CONFIG_DIR=/home/prep/.claude DISABLE_AUTOUPDATER=1 NEXT_TELEMETRY_DISABLED=1 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
VOLUME ["/app/data", "/home/prep/.claude"]
EXPOSE 3210
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --start-interval=2s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:3210/api/settings', timeout=4)"]
CMD ["bash", "docker/run.sh"]
