"""Narrow AST-based Pydantic v1 compatibility repair."""
import ast

def repair_pydantic(source: str) -> str:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    fields = set()
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "pydantic":
            fields.update(a.asname or a.name for a in node.names if a.name == "Field")
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "pydantic")
    if not fields and not modules:
        return source
    lines = source.splitlines(keepends=True)
    edits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if (isinstance(f, ast.Name) and f.id in fields) or (isinstance(f, ast.Attribute) and f.attr == "Field" and isinstance(f.value, ast.Name) and f.value.id in modules):
                for kw in node.keywords:
                    if kw.arg == "regex":
                        edits.append((kw.lineno-1, kw.col_offset, b"regex", b"pattern"))
        if isinstance(node, ast.ClassDef) and node.name == "Config":
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) and target.id == "orm_mode":
                            edits.append((target.lineno-1,target.col_offset,b"orm_mode",b"from_attributes"))
    for row,col,old,new in sorted(edits,reverse=True):
        b = lines[row].encode("utf-8")
        if b[col:col+len(old)] == old:
            lines[row] = (b[:col]+new+b[col+len(old):]).decode("utf-8")
    return "".join(lines)
