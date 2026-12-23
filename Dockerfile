# M-Agent container. Runs the dashboard + API; talks to an Ollama service.
# The security toolkit can be installed at runtime from the dashboard (the
# container runs as root, so apt-based installs work inside it).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

# Minimal base utilities the provisioner / MForce commonly need.
RUN apt-get update && apt-get install -y --no-install-recommends \
      git curl ca-certificates jq \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .

# Bind to all interfaces inside the container; map the port on the host.
ENV MAGENT_SERVER__HOST=0.0.0.0 MAGENT_SERVER__OPEN_BROWSER=false
EXPOSE 8077

CMD ["python", "-m", "m_agent", "--no-browser", "--host", "0.0.0.0"]
