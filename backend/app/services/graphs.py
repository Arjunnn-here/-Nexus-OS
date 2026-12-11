"""Architecture graph extraction (AST + SQL parsing, no external services)."""
from __future__ import annotations

import ast
import posixpath
import re
import sys
from typing import Any

from ..security import detect_language

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

EXPRESS_ROUTE = re.compile(
    r"""(?:app|router|server)\.(get|post|put|patch|delete|all)\(\s*['"]([^'"]+)['"]""", re.I
)
FRONTEND_CALL = re.compile(
    r"""(?:fetch|axios\.(?:get|post|put|patch|delete)|api\.(?:get|post|put|patch|delete))\(\s*[`'"]([^`'"]+)[`'"]"""
)
JS_IMPORT = re.compile(
    r"""(?:import\s+(?:[^'"]*?\s+from\s+)?|require\s*\(\s*|import\s*\(\s*)['"]([^'"]+)['"]"""
)

CREATE_TABLE = re.compile(
    r"""create\s+table\s+(?:if\s+not\s+exists\s+)?[`"\[]?(\w+)[`"\]]?\s*\(""", re.I
)
JS_SUFFIXES = ("", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", "/index.js", "/index.ts", "/index.tsx")


def _node(node_id: str, label: str, kind: str, **extra: Any) -> dict:
    return {"id": node_id, "label": label, "kind": kind, **extra}


def _edge(source: str, target: str, kind: str, label: str = "") -> dict:
    return {"id": f"{source}->{target}:{kind}", "source": source, "target": target, "kind": kind, "label": label}


def _resolve_python(module: str, level: int, source_path: str, files: dict[str, str]) -> str | None:
    if level:
        base = posixpath.dirname(source_path)
        for _ in range(level - 1):
            base = posixpath.dirname(base)
        parts = [part for part in module.split(".") if part]
        candidate = posixpath.normpath(posixpath.join(base, *parts)) if parts else base
    else:
        candidate = module.replace(".", "/")
    for path in (f"{candidate}.py", f"{candidate}/__init__.py"):
        if path in files:
            return path
    return None


def dependency_graph(files: dict[str, str]) -> dict:
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    for path, content in files.items():
        nodes[f"file:{path}"] = _node(
            f"file:{path}",
            posixpath.basename(path),
            "file",
            path=path,
            language=detect_language(path),
            lines=content.count("\n") + 1,
            directory=posixpath.dirname(path) or ".",
        )

    packages: set[str] = set()
    for path, content in files.items():
        source_id = f"file:{path}"
        language = detect_language(path)
        if language == "python":
            try:
                tree = ast.parse(content)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".")[0]
                        resolved = _resolve_python(alias.name, 0, path, files)
                        if resolved:
                            edges.append(_edge(source_id, f"file:{resolved}", "import", alias.name))
                        elif root not in sys.stdlib_module_names and root not in packages:
                            packages.add(root)
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    resolved = _resolve_python(module, node.level, path, files)
                    if resolved:
                        edges.append(_edge(source_id, f"file:{resolved}", "import", ("." * node.level) + module))
                    elif module:
                        root = module.split(".")[0]
                        if root not in sys.stdlib_module_names and root not in packages:
                            packages.add(root)
        elif language in {"javascript", "typescript"}:
            for match in JS_IMPORT.finditer(content):
                spec = match.group(1)
                if spec.startswith("."):
                    target = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
                    resolved = next((target + suffix for suffix in JS_SUFFIXES if target + suffix in files), None)
                    if resolved:
                        edges.append(_edge(source_id, f"file:{resolved}", "import", spec))
                elif not spec.startswith("node:"):
                    name = spec.split("/")[0]
                    if name not in packages:
                        packages.add(name)

    for name in sorted(packages):
        node_id = f"pkg:{name}"
        nodes[node_id] = _node(node_id, name, "package", path="", language="package", lines=0, directory="external")

    unique_edges = {edge["id"]: edge for edge in edges if edge["source"] in nodes and edge["target"] in nodes}
    return {
        "nodes": list(nodes.values()),
        "edges": list(unique_edges.values()),
        "summary": {
            "files": len([n for n in nodes.values() if n["kind"] == "file"]),
            "packages": len(packages),
            "imports": len(unique_edges),
        },
    }


def _python_endpoints(path: str, content: str) -> list[dict]:
    endpoints: list[dict] = []
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return endpoints
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            attr = decorator.func.attr.lower()
            route: str | None = None
            methods: list[str] = []
            if attr in HTTP_METHODS and decorator.args:
                first = decorator.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    route = first.value
                    methods = [attr.upper()]
            elif attr == "route" and decorator.args:
                first = decorator.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    route = first.value
                for keyword in decorator.keywords:
                    if keyword.arg == "methods" and isinstance(keyword.value, (ast.List, ast.Tuple)):
                        methods = [
                            element.value.upper()
                            for element in keyword.value.elts
                            if isinstance(element, ast.Constant) and isinstance(element.value, str)
                        ]
            if route and route.startswith("/"):
                endpoints.append(
                    {
                        "method": (methods or ["GET"])[0],
                        "methods": methods or ["GET"],
                        "path": route,
                        "handler": node.name,
                        "file": path,
                        "line": node.lineno,
                    }
                )
    return endpoints


def api_graph(files: dict[str, str]) -> dict:
    endpoints: list[dict] = []
    consumers: list[dict] = []

    for path, content in files.items():
        language = detect_language(path)
        if language == "python":
            endpoints.extend(_python_endpoints(path, content))
        elif language in {"javascript", "typescript"}:
            for match in EXPRESS_ROUTE.finditer(content):
                endpoints.append(
                    {
                        "method": match.group(1).upper(),
                        "methods": [match.group(1).upper()],
                        "path": match.group(2),
                        "handler": "anonymous",
                        "file": path,
                        "line": content[: match.start()].count("\n") + 1,
                    }
                )
        if language in {"javascript", "typescript", "html"}:
            seen: set[str] = set()
            for match in FRONTEND_CALL.finditer(content):
                raw = match.group(1)
                if raw in seen:
                    continue
                seen.add(raw)
                parsed = re.sub(r"^https?://[^/]+", "", raw)
                parsed = parsed.split("?")[0].rstrip("/") or "/"
                consumers.append(
                    {
                        "file": path,
                        "url": raw,
                        "path": parsed,
                        "line": content[: match.start()].count("\n") + 1,
                    }
                )

    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    for endpoint in endpoints:
        node_id = f"api:{endpoint['method']}:{endpoint['path']}"
        nodes[node_id] = _node(
            node_id,
            f"{endpoint['method']} {endpoint['path']}",
            "endpoint",
            method=endpoint["method"],
            path=endpoint["path"],
            handler=endpoint["handler"],
            file=endpoint["file"],
            line=endpoint["line"],
        )
        file_id = f"handler:{endpoint['file']}"
        if file_id not in nodes:
            nodes[file_id] = _node(file_id, posixpath.basename(endpoint["file"]), "handler", path=endpoint["file"])
        edges.append(_edge(node_id, file_id, "handled-by", endpoint["handler"]))

    for consumer in consumers:
        consumer_id = f"consumer:{consumer['file']}"
        if consumer_id not in nodes:
            nodes[consumer_id] = _node(
                consumer_id, posixpath.basename(consumer["file"]), "consumer", path=consumer["file"]
            )
        for endpoint_id, endpoint in [(nid, n) for nid, n in nodes.items() if n["kind"] == "endpoint"]:
            pattern = re.sub(r"\{[^}]+\}|:[A-Za-z_]\w*", "[^/]+", endpoint["path"])
            if re.fullmatch(pattern, consumer["path"]) or consumer["path"] == endpoint["path"]:
                edges.append(
                    _edge(consumer_id, endpoint_id, "calls", f"{consumer['path']} · line {consumer['line']}")
                )
                break

    unique = {edge["id"]: edge for edge in edges}
    return {
        "nodes": list(nodes.values()),
        "edges": list(unique.values()),
        "summary": {
            "endpoints": len(endpoints),
            "consumers": len({consumer["file"] for consumer in consumers}),
            "connections": sum(1 for edge in unique.values() if edge["kind"] == "calls"),
        },
        "endpoints": endpoints,
        "unmatched": [
            consumer
            for consumer in consumers
            if not any(edge["kind"] == "calls" and edge["source"] == f"consumer:{consumer['file']}"
                       for edge in unique.values())
        ][:20],
    }


def _balanced_body(content: str, start: int) -> str:
    depth = 0
    for index in range(start, len(content)):
        char = content[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return content[start + 1:index]
    return content[start + 1:]


def _parse_tables(content: str, source: str) -> list[dict]:
    tables: list[dict] = []
    for match in CREATE_TABLE.finditer(content):
        name = match.group(1)
        body = _balanced_body(content, match.end() - 1)
        columns: list[dict] = []
        foreign_keys: list[tuple[str, str]] = []
        depth = 0
        current = ""
        parts: list[str] = []
        for char in body:
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            if char == "," and depth == 0:
                parts.append(current)
                current = ""
            else:
                current += char
        if current.strip():
            parts.append(current)
        for part in parts:
            entry = " ".join(part.split())
            if not entry:
                continue
            lowered = entry.lower()
            if lowered.startswith(("constraint", "primary key", "unique", "check", "foreign key")):
                fk = re.search(r"foreign\s+key\s*\(\s*(\w+)\s*\)\s*references\s+(\w+)", entry, re.I)
                if fk:
                    foreign_keys.append((fk.group(1), fk.group(2)))
                continue
            column_match = re.match(r"[`\"\[]?(\w+)[`\"\]]?\s+([A-Za-z0-9_()\[\], ]+)", entry)
            if not column_match:
                continue
            column_name = column_match.group(1)
            column_type = column_match.group(2).split()[0]
            reference = re.search(r"references\s+(\w+)", entry, re.I)
            if reference:
                foreign_keys.append((column_name, reference.group(1)))
            columns.append(
                {
                    "name": column_name,
                    "type": column_type,
                    "primary_key": "primary key" in lowered,
                    "not_null": "not null" in lowered,
                    "references": reference.group(1) if reference else None,
                }
            )
        tables.append({"name": name, "columns": columns, "foreign_keys": foreign_keys, "source": source})
    return tables


def database_graph(files: dict[str, str]) -> dict:
    tables: dict[str, dict] = {}
    for path, content in files.items():
        language = detect_language(path)
        if language == "sql":
            sources = [content]
        elif language == "python":
            sources = re.findall(r'"""(.*?)"""', content, re.S)
        else:
            continue
        for source in sources:
            for table in _parse_tables(source, path):
                existing = tables.get(table["name"])
                if existing and len(existing["columns"]) >= len(table["columns"]):
                    continue
                tables[table["name"]] = table

    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    for name, table in tables.items():
        node_id = f"table:{name}"
        nodes[node_id] = _node(
            node_id,
            name,
            "table",
            columns=table["columns"],
            source=table["source"],
            column_count=len(table["columns"]),
        )
    for name, table in tables.items():
        for _, target in table["foreign_keys"]:
            if f"table:{target}" in nodes:
                edges.append(_edge(f"table:{name}", f"table:{target}", "foreign-key", f"references {target}"))

    unique = {edge["id"]: edge for edge in edges}
    return {
        "nodes": list(nodes.values()),
        "edges": list(unique.values()),
        "summary": {
            "tables": len(tables),
            "columns": sum(len(table["columns"]) for table in tables.values()),
            "relationships": len(unique),
        },
    }


def build_graphs(files: dict[str, str]) -> dict:
    return {
        "dependency": dependency_graph(files),
        "api": api_graph(files),
        "database": database_graph(files),
    }
