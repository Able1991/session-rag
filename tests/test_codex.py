import json

from session_rag.codex import convert
from session_rag.parse import parse_transcript


def test_codex_rollout_becomes_transcript(tmp_path):
    rows = [
        {"type": "session_meta", "payload": {"id": "s1", "cwd": "/work/shop"}},
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "developer",
                "content": [{"type": "input_text", "text": "system prompt text that is long enough"}],
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": "<environment_context>cwd and shell details here</environment_context>",
                    }
                ],
            },
        },
        {
            "type": "response_item",
            "timestamp": "2026-12-01T10:00:00Z",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "почему падает деплой магазина на проде"}],
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "function_call",
                "name": "exec_command",
                "arguments": json.dumps({"cmd": "kubectl -n shop get pods -o wide"}),
            },
        },
        {
            "type": "response_item",
            "payload": {"type": "function_call_output", "output": "shop-api-7f9 CrashLoopBackOff 12 restarts"},
        },
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Под shop-api падает из-за пустого DATABASE_URL."}],
            },
        },
    ]
    src = tmp_path / "rollout-1.jsonl"
    src.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    sid, cwd, text = convert(src)
    assert (sid, cwd) == ("s1", "/work/shop")
    out = tmp_path / "s1.jsonl"
    out.write_text(text)
    chunks, _ = parse_transcript(out)
    assert [c.role for c in chunks] == ["user", "tool", "result", "assistant"]
    assert "kubectl -n shop get pods" in chunks[1].text
    assert all(c.session == "s1" for c in chunks)
