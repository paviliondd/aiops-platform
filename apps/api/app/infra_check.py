"""What Terraform code may contain before this service runs it with an AWS credential.

Writing code is free, running it is not: an ordinary Terraform file can read local files, start programs and send a credential to
another host. So the check is a list of what is allowed, taken from the designs this product writes, and it reads the code the way
Terraform does instead of searching for bad words. Whatever it does not understand is refused.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from .iac_bundle import BLOCKS, inspect

NAME = re.compile(r"[a-z0-9_]{1,60}\.tf")
IDENT, SPACE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*"), re.compile(r"\s+")
HEREDOC = re.compile(r"<<-?([A-Za-z_][A-Za-z0-9_]*)\r?\n")
TOP = {"terraform", "provider", "variable", "locals", "data", "resource", "output", "moved"}
MAX_FILES, MAX_BYTES = 40, 400_000


class CheckError(ValueError):
    def __init__(self, code, detail=""): self.code, self.detail = code, detail; super().__init__(code)


def tokens(text: str) -> list[tuple[str, str]]:
    """(kind, value): name, text, mark. The code inside "${...}" follows its string as ordinary tokens."""
    out, i, size = [], 0, len(text)
    stack: list = []  # what an open "${" returns to: a quoted string or a heredoc, with its nesting depth

    def literal(i, end):
        """Read a template until its end or the next interpolation."""
        start = i
        while i < size:
            if end == '"' and text[i] == "\\": i += 2; continue
            if text.startswith(("$${", "%%{"), i): i += 3; continue
            if text.startswith(("${", "%{"), i):
                out.append(("text", text[start:i])); stack.append([end, 0])
                return i + 2
            if end == '"':
                if text[i] == '"': out.append(("text", text[start:i])); return i + 1
                if text[i] == "\n": raise CheckError("code_unreadable")
            elif i == 0 or text[i - 1] == "\n":
                closing = re.compile(rf"[ \t]*{re.escape(end)}[ \t]*(?=\r?\n|$)").match(text, i)
                if closing: out.append(("text", text[start:i])); return closing.end()
            i += 1
        raise CheckError("code_unreadable")
    while i < size:
        if found := SPACE.match(text, i): i = found.end()
        elif text[i] == "#" or text.startswith("//", i): i = (text.find("\n", i) + 1) or size
        elif text.startswith("/*", i):
            i = text.find("*/", i) + 2
            if i == 1: raise CheckError("code_unreadable")
        elif found := HEREDOC.match(text, i): i = literal(found.end(), found[1])
        elif text[i] == '"': i = literal(i + 1, '"')
        elif found := IDENT.match(text, i): out.append(("name", found[0])); i = found.end()
        else:
            if stack and text[i] == "{": stack[-1][1] += 1
            elif stack and text[i] == "}":
                if stack[-1][1] == 0:
                    end = stack.pop()[0]; out.append(("mark", "~")); i = literal(i + 1, end); continue
                stack[-1][1] -= 1
            out.append(("mark", text[i])); i += 1
    if stack: raise CheckError("code_unreadable")
    return out


@lru_cache
def known_types() -> dict[str, frozenset]:
    """The kinds of resource that the designs of this product use. A few others can read local files into the cloud."""
    text = "\n".join(p.read_text(encoding="utf-8") for p in (BLOCKS / "aws").glob("*.tf"))
    return {word: frozenset(re.findall(rf'^{word} "(aws_[a-z0-9_]+)"', text, re.M)) for word in ("resource", "data")}


def _file(text: str) -> None:
    found, depth, head, path = tokens(text), 0, [], []
    for at, (kind, value) in enumerate(found):
        following = found[at + 1] if at + 1 < len(found) else ("mark", "")
        if kind == "name" and following == ("mark", "(") and (value.startswith(("file", "template")) or value in ("pathexpand", "abspath")): raise CheckError("reads_local_files", value)
        if kind == "mark" and value == ":" and following == ("mark", ":"): raise CheckError("provider_function")
        if kind == "name" and value in ("provisioner", "connection") and following[0] == "text": raise CheckError("runs_commands", value)
        if kind == "name" and value in ("provisioner", "connection") and following == ("mark", "{"): raise CheckError("runs_commands", value)
        if depth == 0:
            if (kind, value) != ("mark", "{"): head.append((kind, value)); continue
            words = [v for _, v in head]
            if not head or head[0][0] != "name" or words[0] not in TOP or any(k == "mark" for k, _ in head): raise CheckError("block_not_allowed", (words or [""])[0][:40])
            if words[0] == "provider" and words[1:] != ["aws"]: raise CheckError("provider_not_allowed", "".join(words[1:])[:40])
            if words[0] in ("resource", "data") and (len(words) != 3 or words[1] not in known_types()[words[0]]): raise CheckError("resource_not_allowed", (words[1:] or [""])[0][:60])
            path, head, depth = [words[0]], [], 1
            continue
        if kind == "mark" and value in "{[(": depth += 1; path.append(found[at - 1][1] if found[at - 1][0] != "mark" else found[at - 2][1] if at > 1 and found[at - 1][1] in "=:" else "")
        elif kind == "mark" and value in "}])":
            depth -= 1; path.pop()
            if depth < 0: raise CheckError("code_unreadable")
        elif kind == "name" and path[0] in ("provider", "terraform") and following[1] in ("=", "{") or kind == "text" and path[0] in ("provider", "terraform") and following[1] in ("=", "{", ":"):
            inside = "/".join(path[1:])
            if path[0] == "provider" and not inside and value not in ("region", "default_tags", "alias"): raise CheckError("provider_setting_not_allowed", value[:40])
            if path[0] == "terraform" and value not in {"": {"required_version", "required_providers"}, "required_providers": {"aws"}, "required_providers/aws": {"source", "version"}}.get(inside, ()): raise CheckError("terraform_setting_not_allowed", value[:40])
            if path[0] == "terraform" and value == "source" and found[at + 2] != ("text", "hashicorp/aws"): raise CheckError("provider_not_allowed")
    if depth or head: raise CheckError("code_unreadable")


def runnable(files: dict[str, str]) -> dict[str, str]:
    """The files that will run, after every check. The rest of a bundle (pipeline, remote state, README) has no part in it."""
    chosen = {n: t for n, t in files.items() if n.endswith((".tf", ".tf.json", ".tfvars", ".tfvars.json")) and "/" not in n and n != "backend.tf"}
    if not chosen or len(chosen) > MAX_FILES or sum(len(t.encode()) for t in chosen.values()) > MAX_BYTES: raise CheckError("too_much_code" if chosen else "no_terraform")
    scan = inspect(chosen)
    if not scan["passed"]: raise CheckError("scan_failed", scan["findings"][0]["code"])
    for name, text in chosen.items():
        if name == "terraform.tfvars.json":
            try: values = json.loads(text)
            except ValueError: raise CheckError("code_unreadable", name) from None
            if not isinstance(values, dict): raise CheckError("code_unreadable", name)
        elif not NAME.fullmatch(name): raise CheckError("file_not_allowed", name[:60])
        else: _file(text)
    return chosen
