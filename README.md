# server-health-mcp

Read-only server health checks over SSH, exposed as [MCP](https://modelcontextprotocol.io) tools, so an AI assistant (Claude Code, Claude Desktop or any MCP client) can check your servers **without being able to change them**.

I built it to triage incidents faster on a fleet of VPS and office servers: "why is this box slow?", "is someone brute-forcing SSH?", "which container keeps restarting?", answered in seconds from chat.

## Why it is safe

- **Fixed commands only.** Each tool runs one hard-coded, read-only command. There is no "run this shell command" tool.
- **Validated arguments.** Container and service names must match a strict pattern and are shell-quoted; numbers are clamped (`lines` ≤ 300, `hours` ≤ 168).
- **Allow-listed servers.** Only servers named in `servers.toml` are reachable.
- **Key auth only.** `BatchMode=yes` means SSH never prompts for a password.
- **Host keys pinned.** The first connection pins the host key in the project's own `known_hosts`; a changed key is refused.
- **Bounded output.** Commands time out after 25 s and output is cut at 20,000 characters.

## Tools

| Tool | What it returns |
| --- | --- |
| `list_servers` | The configured servers and a note on each |
| `health_overview` | Uptime, load, memory, swap, disk, top 5 processes by CPU and memory |
| `docker_containers` | All containers with status, plus live CPU and memory |
| `container_logs` | Last N lines of one container's logs |
| `service_status` | `systemctl status` and the last 30 journal lines of one unit |
| `ssh_login_activity` | Accepted logins, failed-attempt count, top attacking IPs |
| `listening_ports` | Open TCP/UDP ports (spot anything bound to 0.0.0.0) |

## Setup

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/badrallll/server-health-mcp.git
cd server-health-mcp
cp servers.example.toml servers.toml   # add your servers
uv sync
```

Add it to Claude Code:

```bash
claude mcp add server-health -- uv run --directory /path/to/server-health-mcp python server.py
```

Then ask: *"Run a health overview on web-1 and tell me if anything looks wrong."*

## Design notes

- Only `stdio` transport: the server runs as a local process of your AI client, never as a network service.
- Logs can hold customer data, so `container_logs` asks for the smallest number of lines that answers the question.
- Adding a tool means adding one more fixed command; the pattern keeps the attack surface easy to review.

## License

MIT
