# save as mcp_smoke.py
import json, subprocess, sys

proc = subprocess.Popen(
    [sys.executable, "mcp_server.py"],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
)

def send(msg):
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()

def recv():
    return proc.stdout.readline().strip()

def recv_json():
    line = recv()
    return json.loads(line) if line else None

send({
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "manual", "version": "0.1"},
    },
})
print(recv_json())

send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
print(recv_json())

send({
    "jsonrpc": "2.0",
    "id": 3,
    "method": "tools/call",
    "params": {"name": "get_latest_status", "arguments": {}},
})
print(recv_json())

send({
    "jsonrpc": "2.0",
    "id": 4,
    "method": "tools/call",
    "params": {
        "name": "debug_dump",
        "arguments": {
            "out_path": "debug_rgb.jpg",
            "return_b64": False,
        },
    },
})
print(recv_json())

send({
    "jsonrpc": "2.0",
    "id": 5,
    "method": "tools/call",
    "params": {
        "name": "scan_scene",
        "arguments": {
            "duration_s": 1.5,
        },
    },
})
print(recv_json())
