"""eMuwarr's MCP server: tools that let an AI client (Claude, a local model in LM Studio or Open WebUI…) read the
library, the trackers' catalog, requests, uploads and logs. Over HTTP at `/mcp` with per-client tokens, or over
stdio with `emuwarr mcp`. Who may call it lives in `services/mcp_tokens.py`."""
