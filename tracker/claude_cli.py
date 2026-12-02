"""Run Claude Code headless (`claude -p`) so classification and research use your Claude plan's usage."""
import json
import os
import re
import shutil
import subprocess

from . import LOGS


def claude_bin(cfg):
    return cfg.get("claude_bin") or shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")


def available(cfg):
    b = claude_bin(cfg)
    return bool(b) and os.path.exists(b) and cfg.get("use_claude", True)


def run(cfg, prompt, model="sonnet", tools=None, timeout=900):
    """Return the model's final text. tools: list like ["WebSearch", "WebFetch"] or None for no tools."""
    cmd = [claude_bin(cfg), "-p", "--model", model, "--output-format", "json"]
    if tools:
        cmd += ["--allowedTools", ",".join(tools)]
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None) if cfg.get("force_subscription", True) else None
    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, env=env,
                       cwd=str(LOGS))
    if p.returncode != 0:
        raise RuntimeError(f"claude exited {p.returncode}: {p.stderr[-800:] or p.stdout[-800:]}")
    try:
        wrapper = json.loads(p.stdout)
        if wrapper.get("is_error"):
            raise RuntimeError(f"claude error: {wrapper.get('result')}")
        return wrapper.get("result", "")
    except json.JSONDecodeError:
        return p.stdout


def extract_json(text):
    """Pull the first JSON array/object out of model text (handles ```json fences)."""
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    starts = [i for i in (text.find("["), text.find("{")) if i != -1]
    if not starts:
        raise ValueError("no JSON in model output")
    s = min(starts)
    closer = "]" if text[s] == "[" else "}"
    e = text.rfind(closer)
    return json.loads(text[s:e + 1])
