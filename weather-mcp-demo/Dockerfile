FROM python:3.11-slim

WORKDIR /app

# Install node + npm (for mcp-proxy)
RUN apt-get update && apt-get install -y --no-install-recommends \
    nodejs npm ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Install python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install mcp-proxy (provides /mcp and /sse)
RUN npm i -g mcp-proxy

# Copy server
COPY weather_mcp_server.py .

# Expose mcp-proxy port
EXPOSE 8080

# Start proxy as server, spawning the stdio MCP server (python)
# mcp-proxy listens on /mcp (streamable HTTP) and /sse (SSE). :contentReference[oaicite:1]{index=1}
CMD ["mcp-proxy", "--port=8080", "--", "python", "weather_mcp_server.py"]
