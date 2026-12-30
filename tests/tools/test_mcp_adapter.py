"""Tests for the MCP tool adapter — round-trip through MCPServer + MCPClient."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from ultron.mcp.client import MCPClient
from ultron.mcp.protocol import MCPResponse
from ultron.mcp.server import MCPServer
from ultron.mcp.transport import InProcessTransport
from ultron.tools._stubs import ToolSpec
from ultron.tools.calculator import CalculatorTool
from ultron.tools.mcp_adapter import MCPToolAdapter, MCPToolProvider
from ultron.tools.think import ThinkTool


@pytest.fixture
def server():
    """Create an MCP server with calculator and think tools."""
    return MCPServer([CalculatorTool(), ThinkTool()])


@pytest.fixture
def client(server):
    """Create an MCP client connected to the server via in-process transport."""
    transport = InProcessTransport(server)
    c = MCPClient(transport)
    c.initialize()
    return c


class TestMCPToolAdapter:
    def test_adapter_spec(self, client):
        spec = ToolSpec(
            name="calculator",
            description="Evaluate a math expression",
            parameters={
                "type": "object",
                "properties": {"expression": {"type": "string"}},
            },
        )
        adapter = MCPToolAdapter(client, spec)
        assert adapter.spec.name == "calculator"
        assert adapter.spec.description == "Evaluate a math expression"

    def test_adapter_execute_success(self, client):
        spec = ToolSpec(
            name="calculator",
            description="Calculator",
            parameters={},
        )
        adapter = MCPToolAdapter(client, spec)
        result = adapter.execute(expression="2+2")
        assert result.success is True
        assert "4" in result.content
        assert result.tool_name == "calculator"

    def test_adapter_execute_think(self, client):
        spec = ToolSpec(
            name="think",
            description="Think tool",
            parameters={},
        )
        adapter = MCPToolAdapter(client, spec)
        result = adapter.execute(thought="Let me analyze this.")
        assert result.success is True
        assert "analyze" in result.content

    def test_adapter_execute_error(self, client):
        spec = ToolSpec(
            name="calculator",
            description="Calculator",
            parameters={},
        )
        adapter = MCPToolAdapter(client, spec)
        result = adapter.execute(expression="1/0")
        assert result.success is True
        assert result.content == "inf"

    def test_adapter_unknown_tool(self, client):
        spec = ToolSpec(
            name="nonexistent",
            description="Does not exist",
            parameters={},
        )
        adapter = MCPToolAdapter(client, spec)
        result = adapter.execute(x="y")
        assert result.success is False
        assert "error" in result.content.lower() or "MCP" in result.content

    def test_adapter_tool_id(self, client):
        spec = ToolSpec(name="calculator", description="Calc", parameters={})
        adapter = MCPToolAdapter(client, spec)
        assert adapter.tool_id == "mcp_adapter"


class TestMCPToolProvider:
    def test_discover_returns_adapters(self, client):
        provider = MCPToolProvider(client)
        tools = provider.discover()
        assert len(tools) == 2
        names = {t.spec.name for t in tools}
        assert "calculator" in names
        assert "think" in names

    def test_discovered_tools_are_base_tool(self, client):
        from ultron.tools._stubs import BaseTool

        provider = MCPToolProvider(client)
        tools = provider.discover()
        for tool in tools:
            assert isinstance(tool, BaseTool)

    def test_discovered_tool_execution(self, client):
        provider = MCPToolProvider(client)
        tools = provider.discover()
        calc = next(t for t in tools if t.spec.name == "calculator")
        result = calc.execute(expression="3*7")
        assert result.success is True
        assert "21" in result.content


class TestMCPAdapterRoundTrip:
    """End-to-end: Server → InProcessTransport → Client → Adapter → execute."""

    def test_full_round_trip(self):
        server = MCPServer([CalculatorTool(), ThinkTool()])
        transport = InProcessTransport(server)
        client = MCPClient(transport)
        client.initialize()
        provider = MCPToolProvider(client)
        tools = provider.discover()

        calc = next(t for t in tools if t.spec.name == "calculator")
        result = calc.execute(expression="10+20")
        assert result.success is True
        assert "30" in result.content

    def test_round_trip_error_handling(self):
        server = MCPServer([CalculatorTool()])
        transport = InProcessTransport(server)
        client = MCPClient(transport)
        client.initialize()
        provider = MCPToolProvider(client)
        tools = provider.discover()

        calc = tools[0]
        result = calc.execute(expression="1/0")
        assert result.success is True
        assert result.content == "inf"

    def test_empty_server_discover(self):
        server = MCPServer([])
        transport = InProcessTransport(server)
        client = MCPClient(transport)
        client.initialize()
        provider = MCPToolProvider(client)
        tools = provider.discover()
        assert tools == []

    def test_server_resources_and_prompts_are_agent_tools(self):
        class _ResourcePromptServer:
            def __init__(self):
                self.calls = []

            def send(self, request):
                self.calls.append(request)
                results = {
                    "initialize": {
                        "capabilities": {"tools": {}, "resources": {}, "prompts": {}}
                    },
                    "tools/list": {
                        "tools": [
                            {
                                "name": "lookup",
                                "description": "Look up a value",
                                "inputSchema": {"type": "object", "properties": {}},
                            }
                        ]
                    },
                    "resources/list": {
                        "resources": [{"uri": "memory://notes", "name": "notes"}]
                    },
                    "resources/templates/list": {"resourceTemplates": []},
                    "prompts/list": {"prompts": [{"name": "summarize"}]},
                    "resources/read": {
                        "contents": [{"uri": "memory://notes", "text": "remembered"}]
                    },
                    "prompts/get": {
                        "messages": [
                            {
                                "role": "user",
                                "content": {"type": "text", "text": "Brief"},
                            }
                        ]
                    },
                    "tools/call": {
                        "content": [{"type": "text", "text": "found"}],
                        "isError": False,
                    },
                }
                return MCPResponse(result=results[request.method], id=request.id)

            def send_notification(self, request):
                return None

            def close(self):
                return None

        transport = _ResourcePromptServer()
        client = MCPClient(transport)
        client.initialize()
        tools = MCPToolProvider(client).discover(server_name="notes")
        by_name = {tool.spec.name: tool for tool in tools}

        assert {"notes__lookup", "notes__read_resource", "notes__get_prompt"} <= set(
            by_name
        )
        assert by_name["notes__lookup"].execute().success
        assert transport.calls[-1].params["name"] == "lookup"
        resource_result = by_name["notes__read_resource"].execute(uri="memory://notes")
        assert resource_result.content == "remembered"
        assert by_name["notes__get_prompt"].execute(name="summarize").content == "Brief"

    def test_long_names_keep_a_hash_to_avoid_truncation_collisions(self):
        from ultron.tools.mcp_adapter import _public_name

        shared_prefix = "x" * 60
        first = _public_name("server", shared_prefix + "read")
        second = _public_name("server", shared_prefix + "delete")

        assert len(first) == len(second) == 64
        assert first != second
        assert first.rsplit("_", 1)[1] != second.rsplit("_", 1)[1]

    def test_resource_and_prompt_descriptions_are_bounded(self):
        from ultron.tools.mcp_adapter import MCPPromptAdapter, MCPResourceAdapter

        client = MagicMock()
        resources = [{"uri": f"file:///{index}"} for index in range(25)]
        prompts = [{"name": f"prompt-{index}"} for index in range(25)]

        resource_description = MCPResourceAdapter(
            client, "server", resources
        ).spec.description
        prompt_description = MCPPromptAdapter(
            client, "server", prompts
        ).spec.description

        assert "file:///19" in resource_description
        assert "file:///20" not in resource_description
        assert "and 5 more" in resource_description
        assert "prompt-19" in prompt_description
        assert "prompt-20" not in prompt_description
        assert "and 5 more" in prompt_description
