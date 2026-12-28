#!/usr/bin/env python3
"""What an AI agent does with BloodKV as its memory: the calls of the Model Context Protocol, made by hand.

    build/bloodkv &
    python3 examples/agent.py

An agent finds these tools by itself once it knows the address: http://localhost:6379/mcp
"""
import json, os, time, urllib.request

AT, TOKEN = os.environ.get("BLOODKV", "http://localhost:6379") + "/mcp", os.environ.get("BLOODKV_TOKEN")
asked = 0


def mcp(method, **params):
    global asked
    asked += 1
    head = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if TOKEN: head["Authorization"] = "Bearer " + TOKEN
    body = {"jsonrpc": "2.0", "id": asked, "method": method, "params": params}
    answer = json.load(urllib.request.urlopen(urllib.request.Request(AT, json.dumps(body).encode(), head)))
    if "error" in answer: raise SystemExit(answer["error"]["message"])
    return answer["result"]


def use(tool, **arguments):
    print(f"\n→ {tool} {json.dumps(arguments, ensure_ascii=False)}")
    text = mcp("tools/call", name=tool, arguments=arguments)["content"][0]["text"]
    print("  " + text.strip().replace("\n", "\n  "))
    return text


hello = mcp("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "example", "version": "1"})
print("connected to", hello["serverInfo"]["name"], "with the tools", ", ".join(t["name"] for t in mcp("tools/list")["tools"]))

use("set", key="agent:notes:ann", value="Ann is allergic to nuts and likes window seats.")
time.sleep(2)
use("set", key="agent:notes:ann", value="Ann likes window seats.")  # an agent sums up, and forgets what mattered
use("key_history", key="agent:notes:ann")
use("undo", key="agent:notes:ann", when="-1s")
use("get", key="agent:notes:ann")
