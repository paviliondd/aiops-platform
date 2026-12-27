#!/usr/bin/env python3
"""Where did the tokens of a Claude Code session go? Prints sizes and command descriptions, never content.

  scripts/dev/tokens.py                 the newest session of this machine
  scripts/dev/tokens.py SESSION.jsonl   one session
"""
import collections
import glob
import json
import os
import sys

IMAGE = 6000  # rough size of a picture, in characters
COUNTS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def read(path):
    requests, calls, results = {}, {}, {}
    for line in open(path, encoding="utf-8"):
        try: message = json.loads(line).get("message") or {}
        except (json.JSONDecodeError, AttributeError): continue
        if message.get("usage"): requests[message.get("id")] = message["usage"]
        for block in message.get("content") if isinstance(message.get("content"), list) else []:
            if block.get("type") == "tool_use":
                given = block.get("input") or {}
                calls[block["id"]] = (block["name"], str(given.get("description") or given.get("file_path") or "")[:80], len(json.dumps(given)))
            elif block.get("type") == "tool_result":
                body = block.get("content")
                size = sum(IMAGE if part.get("type") == "image" else len(json.dumps(part)) for part in body) if isinstance(body, list) else len(str(body or ""))
                results[block["tool_use_id"]] = size  # repeated lines after a compaction count once
    return list(requests.values()), calls, results


def with_limit(sizes, limit, after=45000):
    """Input tokens if the conversation had been compacted at `limit`."""
    total = held = sizes[0]
    for before, now in zip(sizes, sizes[1:]):
        held += max(0, now - before)
        if held > limit: total += held; held = after
        total += held
    return total


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else max(glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")), key=os.path.getmtime, default="")
    if not path: sys.exit("no session found")
    requests, calls, results = read(path)
    if not requests: sys.exit("this session has no requests yet")
    total = {k: sum(u.get(k) or 0 for u in requests) for k in COUNTS}
    sizes = [sum(u.get(k) or 0 for k in COUNTS[:3]) for u in requests]
    print(f"{len(requests)} requests, context {sum(sizes) // len(sizes):,} tokens on average, {max(sizes):,} at most")
    for key in COUNTS: print(f"  {key:<30}{total[key]:>14,}")
    for limit in (300_000, 200_000, 150_000): print(f"  input if compacted at {limit:>7,}  {with_limit(sizes, limit):>13,}")
    share = collections.Counter()
    for key, size in results.items(): share[calls.get(key, ("?", "", 0))[0]] += size
    everything = sum(results.values()) or 1
    print("results by tool:", ", ".join(f"{name} {100 * size // everything}%" for name, size in share.most_common(4)))
    print(f"results over 12,000 characters: {100 * sum(s for s in results.values() if s > 12000) // everything}% of all result text\nlargest:")
    for key, size in sorted(results.items(), key=lambda item: -item[1])[:8]: print(f"  {size:>7,}  {' '.join(calls.get(key, ('?', '', 0))[:2])}")


if __name__ == "__main__": main()
