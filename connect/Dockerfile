FROM python:3.12-slim
# the hubs' Ed25519 signatures are checked in this process; every wheel by its sha256: a substituted package would
# accept any signature
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/requirements.txt && rm /tmp/requirements.txt
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HUB_CONNECT_HTTP=8080 HUB_CONNECT_PHONE=8443 HUB_CONNECT_STREAM=8444
WORKDIR /app
COPY server.py splice.py fcm.py apns.py probe.py ./
# a server on one machine (site/compose.yaml): its entrance's configuration is written from here into the volume /site
COPY site/setup.py site/envoy.yaml site/certificate.sh ./site/
RUN groupadd --gid 10002 app && useradd --uid 10002 --gid 10002 --no-create-home app \
    && install -d -o 10002 -g 10002 -m 700 /site
# by number: a pod with runAsNonRoot checks the image's user only when it is a number; a UID of its own — the kernel
# counts pipe pages per user (spec d3121692 §5.6)
USER 10002:10002
EXPOSE 8080 8443 8444
# not only "it answers": bytes go through the data path between two sockets
HEALTHCHECK --interval=30s --timeout=10s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4)" && python server.py check || exit 1
CMD ["python", "server.py", "serve"]
