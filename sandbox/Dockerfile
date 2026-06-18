FROM python:3.12-slim

RUN useradd --create-home --shell /bin/bash sandbox

WORKDIR /app

COPY sandbox/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

RUN mkdir -p /workspace && chown -R sandbox:sandbox /workspace /app

COPY sandbox /app/sandbox

USER sandbox

EXPOSE 8080

CMD ["uvicorn", "sandbox.server:app", "--host", "0.0.0.0", "--port", "8080"]
