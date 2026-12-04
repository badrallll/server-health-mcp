"""Read-only server health checks over SSH, exposed as MCP tools.

Every tool runs a FIXED command on a server from servers.toml. Arguments are
validated against strict patterns and never pasted into a shell unchecked, so
the AI calling these tools cannot run arbitrary commands or change anything.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import tomllib
from pathlib import Path

from fastmcp import FastMCP

HERE = Path(__file__).resolve().parent
CONFIG = tomllib.loads((HERE / "servers.toml").read_text())["servers"]
KNOWN_HOSTS = HERE / "known_hosts"  # this project's own file; first connect pins the host key
TIMEOUT_S = 25
MAX_OUTPUT = 20_000

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,127}$")  # container / unit names

mcp = FastMCP(
    "server-health",
    instructions=(
        "Read-only health checks for the servers in servers.toml. Start with list_servers, "
        "then health_overview. Nothing here can change a server."
    ),
)


def _run(server: str, command: str) -> str:
    """Run one fixed, read-only command on a configured server over SSH."""
    if server not in CONFIG:
        raise ValueError(f"Unknown server {server!r}. Known: {', '.join(CONFIG)}")
    s = CONFIG[server]
    ssh = [
        "ssh",
        "-o", "BatchMode=yes",  # key only; never prompt for a password
        "-o", "ConnectTimeout=8",
        "-o", f"UserKnownHostsFile={KNOWN_HOSTS}",
        "-o", "StrictHostKeyChecking=accept-new",  # pin on first use, refuse if it changes
        "-p", str(s.get("port", 22)),
        f"{s['user']}@{s['host']}",
        command,
    ]
    try:
        r = subprocess.run(ssh, capture_output=True, text=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return f"[timeout after {TIMEOUT_S}s: {server} did not answer]"
    out = r.stdout
    if r.returncode != 0:
        out += f"\n[exit {r.returncode}] {r.stderr.strip()}"
    if len(out) > MAX_OUTPUT:
        out = out[:MAX_OUTPUT] + f"\n[... cut at {MAX_OUTPUT} chars]"
    return out.strip()


def _name(value: str, what: str) -> str:
    if not NAME_RE.match(value):
        raise ValueError(f"Invalid {what} name: {value!r}")
    return shlex.quote(value)


@mcp.tool
def list_servers() -> list[dict]:
    """List the servers these tools can check, with a short note on each."""
    return [
        {"name": n, "host": s["host"], "user": s["user"], "note": s.get("note", "")}
        for n, s in CONFIG.items()
    ]


@mcp.tool
def health_overview(server: str) -> str:
    """Uptime and load, memory and swap, disk usage, and the top 5 processes by
    memory and by CPU. A good first check for a slow or full server."""
    return _run(server, (
        "echo '== uptime'; uptime; "
        "echo; echo '== memory'; free -h; "
        "echo; echo '== disk'; df -h -x tmpfs -x devtmpfs -x squashfs -x overlay; "
        "echo; echo '== top memory'; ps -eo pid,user,%mem,%cpu,etime,comm --sort=-%mem | head -6; "
        "echo; echo '== top cpu'; ps -eo pid,user,%cpu,%mem,etime,comm --sort=-%cpu | head -6"
    ))


@mcp.tool
def docker_containers(server: str) -> str:
    """All Docker containers (running and stopped) with status, restart info and
    current CPU/memory use. Needs the SSH user to be in the docker group."""
    return _run(server, (
        "docker ps -a --format 'table {{.Names}}\\t{{.Status}}\\t{{.Image}}'; echo; "
        "docker stats --no-stream --format 'table {{.Name}}\\t{{.CPUPerc}}\\t{{.MemUsage}}\\t{{.MemPerc}}'"
    ))


@mcp.tool
def container_logs(server: str, container: str, lines: int = 100) -> str:
    """The last N log lines (max 300) of one Docker container. Logs can contain
    customer data, so ask for only what you need."""
    lines = max(1, min(int(lines), 300))
    return _run(server, f"docker logs --tail {lines} --timestamps {_name(container, 'container')} 2>&1")


@mcp.tool
def service_status(server: str, unit: str) -> str:
    """systemd status of one service (e.g. gitlab-runner, nginx, docker) plus
    its last 30 journal lines."""
    u = _name(unit, "unit")
    return _run(server, f"systemctl status --no-pager --lines=0 {u}; echo; journalctl -u {u} -n 30 --no-pager 2>&1")


@mcp.tool
def ssh_login_activity(server: str, hours: int = 24) -> str:
    """SSH logins over the last N hours (max 168): accepted logins with user and
    source IP, the number of failed attempts, and the top 10 attacking IPs."""
    hours = max(1, min(int(hours), 168))
    j = f"journalctl -t sshd -t sshd-session --since '-{hours}h' --no-pager -q 2>/dev/null"
    return _run(server, (
        f"echo '== accepted logins'; {j} | grep 'Accepted' | tail -30; "
        f"echo; echo '== failed attempts:'; {j} | grep -cE 'Failed password|Invalid user'; "
        f"echo; echo '== top failing IPs'; {j} | grep -oE 'from [0-9a-f.:]+' | sort | uniq -c | sort -rn | head -10"
    ))


@mcp.tool
def listening_ports(server: str) -> str:
    """TCP/UDP ports the server listens on. Ports bound to 0.0.0.0 or [::] are
    open to every network the server is on."""
    return _run(server, "ss -tulnH | awk '{print $1, $5}' | sort -u")


if __name__ == "__main__":
    mcp.run()  # stdio transport: Claude Code starts this as a local process
