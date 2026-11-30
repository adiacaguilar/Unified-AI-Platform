"""Tool-calling round trip against a local OpenAI-compatible server (e.g. LM Studio).

    LOCAL_MODEL=qwen3.6-35b-a3b-mlx uv run python examples/tool_calling_live.py

Needs a model server on 127.0.0.1:1234; not run in CI.
"""

import os

from unified_ai import ChatRequest, Message, OpenAICompatibleProvider, ToolSpec

WEATHER = {"gothenburg": "11C, light rain", "oslo": "4C, clear"}
tool = ToolSpec(
    name="get_weather",
    description="Current weather for a city.",
    parameters={"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
)
provider = OpenAICompatibleProvider("local", "http://127.0.0.1:1234/v1", timeout_s=300)
model = os.environ.get("LOCAL_MODEL", "qwen3.6-35b-a3b-mlx")

history = [Message(role="user", content="What's the weather in Gothenburg right now?")]
first = provider.complete(ChatRequest(model=model, messages=tuple(history), tools=(tool,)))
print("model requested:", [(c.name, c.arguments) for c in first.tool_calls])

history.append(Message(role="assistant", content=first.content, tool_calls=first.tool_calls))
for call in first.tool_calls:
    result = WEATHER.get(str(call.arguments.get("city", "")).lower(), "unknown city")
    history.append(Message(role="tool", content=result, tool_call_id=call.id))

final = provider.complete(ChatRequest(model=model, messages=tuple(history), tools=(tool,)))
print("final answer:", final.content.strip())
