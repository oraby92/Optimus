"""MCP tool adapter — wraps external MCP server tools as native BaseTool instances."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import replace
from typing import Any, List

from ultron.core.types import ToolResult
from ultron.mcp.client import MCPClient
from ultron.tools._stubs import BaseTool, ToolSpec

logger = logging.getLogger(__name__)
_DESCRIPTION_ITEM_LIMIT = 20
_DESCRIPTION_ITEM_LENGTH = 160


def _public_name(server_name: str | None, name: str) -> str:
    if not server_name:
        return name
    full_name = f"{server_name}__{name}"
    qualified = re.sub(r"[^A-Za-z0-9_-]", "_", full_name)
    if len(qualified) <= 64:
        return qualified
    suffix = hashlib.sha256(full_name.encode("utf-8")).hexdigest()[:8]
    return f"{qualified[:55]}_{suffix}"


def _description_items(
    items: list[dict[str, Any]],
    *,
    key: str,
    fallback_key: str | None = None,
) -> str:
    """Render a bounded preview of server-provided names for an agent."""
    preview = []
    for item in items[:_DESCRIPTION_ITEM_LIMIT]:
        value = item.get(key)
        if value is None and fallback_key:
            value = item.get(fallback_key)
        preview.append(str(value or "")[:_DESCRIPTION_ITEM_LENGTH])
    if len(items) > _DESCRIPTION_ITEM_LIMIT:
        preview.append(f"and {len(items) - _DESCRIPTION_ITEM_LIMIT} more")
    return ", ".join(preview)


class MCPToolAdapter(BaseTool):
    """Wraps a single MCP-hosted tool as a native BaseTool.

    This adapter enables tools discovered from external MCP servers to
    be used seamlessly within Ultron agents via the ``ToolExecutor``.

    Parameters
    ----------
    client:
        The ``MCPClient`` connected to the external MCP server.
    tool_spec:
        The ``ToolSpec`` describing this tool (from ``MCPClient.list_tools()``).
    """

    tool_id = "mcp_adapter"

    def __init__(
        self,
        client: MCPClient,
        tool_spec: ToolSpec,
        *,
        server_name: str | None = None,
    ) -> None:
        self._client = client
        self.remote_name = tool_spec.name
        self._spec = (
            replace(tool_spec, name=_public_name(server_name, tool_spec.name))
            if server_name
            else tool_spec
        )

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    def execute(self, **params: Any) -> ToolResult:
        """Execute the remote MCP tool and return a ToolResult."""
        try:
            result = self._client.call_tool(self.remote_name, params)
            content_parts = result.get("content", [])
            text = "\n".join(
                p.get("text", "") for p in content_parts if isinstance(p, dict)
            )
            return ToolResult(
                tool_name=self._spec.name,
                content=text,
                success=not result.get("isError", False),
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self._spec.name,
                content=f"MCP tool error: {exc}",
                success=False,
            )


class MCPToolProvider:
    """Discovers tools from an MCP server and returns BaseTool adapters.

    Parameters
    ----------
    client:
        The ``MCPClient`` connected to the MCP server.
    """

    def __init__(self, client: MCPClient) -> None:
        self._client = client

    def discover(self, *, server_name: str | None = None) -> List[BaseTool]:
        """Discover tools and expose readable resources and prompts as tools."""
        specs = self._client.list_tools()
        tools: List[BaseTool] = [
            MCPToolAdapter(self._client, spec, server_name=server_name)
            for spec in specs
        ]
        if not server_name:
            return tools

        capabilities = getattr(self._client, "_capabilities", {})
        if "resources" in capabilities:
            resources: list[dict[str, Any]] = []
            try:
                resources.extend(self._client.list_resources())
                resources.extend(self._client.list_resource_templates())
            except Exception as exc:
                logger.warning(
                    "Failed to discover MCP resources from '%s': %s",
                    server_name,
                    exc,
                )
            if resources:
                tools.append(MCPResourceAdapter(self._client, server_name, resources))

        if "prompts" in capabilities:
            try:
                prompts = self._client.list_prompts()
            except Exception as exc:
                logger.warning(
                    "Failed to discover MCP prompts from '%s': %s",
                    server_name,
                    exc,
                )
            else:
                if prompts:
                    tools.append(MCPPromptAdapter(self._client, server_name, prompts))
        return tools


class MCPResourceAdapter(BaseTool):
    """Expose an MCP server's resources through a URI-based read tool."""

    tool_id = "mcp_adapter"

    def __init__(
        self,
        client: MCPClient,
        server_name: str,
        resources: list[dict[str, Any]],
    ) -> None:
        self._client = client
        self._spec = ToolSpec(
            name=_public_name(server_name, "read_resource"),
            description=(
                f"Read a resource from MCP server '{server_name}'. "
                "Available resources: "
                + _description_items(resources, key="uri", fallback_key="uriTemplate")
            ),
            parameters={
                "type": "object",
                "properties": {
                    "uri": {
                        "type": "string",
                        "description": "The resource URI or URI template to read.",
                    }
                },
                "required": ["uri"],
            },
            category="mcp",
            timeout_seconds=60.0,
            metadata={"server_name": server_name, "resources": resources},
        )

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    def execute(self, *, uri: str) -> ToolResult:
        try:
            result = self._client.read_resource(uri)
            contents = result.get("contents", [])
            rendered = [
                content.get("text", "[binary resource content]")
                for content in contents
                if isinstance(content, dict)
            ]
            return ToolResult(
                tool_name=self._spec.name,
                content="\n".join(str(part) for part in rendered)
                or json.dumps(result, ensure_ascii=False),
                success=True,
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self._spec.name,
                content=f"MCP resource error: {exc}",
                success=False,
            )


class MCPPromptAdapter(BaseTool):
    """Expose MCP prompt rendering through a server-scoped tool."""

    tool_id = "mcp_adapter"

    def __init__(
        self,
        client: MCPClient,
        server_name: str,
        prompts: list[dict[str, Any]],
    ) -> None:
        self._client = client
        self._spec = ToolSpec(
            name=_public_name(server_name, "get_prompt"),
            description=(
                f"Render a prompt from MCP server '{server_name}'. Available prompts: "
                + _description_items(prompts, key="name")
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Prompt name."},
                    "arguments": {
                        "type": "object",
                        "description": "Prompt arguments as string values.",
                        "additionalProperties": {"type": "string"},
                    },
                },
                "required": ["name"],
            },
            category="mcp",
            timeout_seconds=60.0,
            metadata={"server_name": server_name, "prompts": prompts},
        )

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    def execute(
        self,
        *,
        name: str,
        arguments: dict[str, str] | None = None,
    ) -> ToolResult:
        try:
            result = self._client.get_prompt(name, arguments)
            messages = result.get("messages", [])
            rendered = [
                message.get("content", {}).get("text", "")
                for message in messages
                if isinstance(message, dict)
                and isinstance(message.get("content"), dict)
            ]
            return ToolResult(
                tool_name=self._spec.name,
                content="\n".join(str(part) for part in rendered)
                or json.dumps(result, ensure_ascii=False),
                success=True,
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self._spec.name,
                content=f"MCP prompt error: {exc}",
                success=False,
            )


__all__ = [
    "MCPPromptAdapter",
    "MCPResourceAdapter",
    "MCPToolAdapter",
    "MCPToolProvider",
]
