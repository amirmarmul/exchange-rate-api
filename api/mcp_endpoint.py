"""SPIKE ONLY — proves stateless streamable-HTTP MCP can run as its own
Vercel Function alongside the Django WSGI app, before T2.9-followup's real
4-tool hosted server gets built. Not the production MCP server (that's
mcp_server/server.py, stdio, unaffected by any of this).

stateless_http=True + json_response=True is the SDK's documented pattern
for serverless: each tool call is a single POST-in/JSON-out request, no
SSE stream or server-side session kept alive between invocations, since a
serverless function has no persistent process to hold that state in.

Deliberately NOT named mcp.py: a file with that exact name shadows the
installed `mcp` PyPI package on import (this module's own `from mcp.server
...` line resolves to itself instead of the package) since the function's
own directory ends up on sys.path. vercel.json's rewrite maps the public
/mcp path to this file under a different name, so the public URL is
unaffected by the rename.
"""
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

# DNS-rebinding protection is ON by default and rejects any Host header not
# in an explicit allowlist (421 Misdirected Request) — caught locally
# against Starlette's TestClient before ever reaching Vercel. Disabled here
# ONLY because this spike's preview URL is a Vercel-assigned dynamic
# hostname unknown until after deploy; the real hosted server MUST set
# `allowed_hosts` to the fixed production domain instead of disabling this.
mcp = FastMCP(
    'exchange-rate-api-spike', stateless_http=True, json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


@mcp.tool()
def ping() -> str:
    """Trivial tool that only proves the transport round-trips end to end."""
    return 'pong'


app = mcp.streamable_http_app()
