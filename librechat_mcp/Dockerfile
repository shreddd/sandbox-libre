FROM python:3.12-slim

WORKDIR /app

COPY librechat_mcp/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY librechat_mcp /app/librechat_mcp

EXPOSE 8001

CMD ["python", "-m", "librechat_mcp.server", "streamable-http"]
