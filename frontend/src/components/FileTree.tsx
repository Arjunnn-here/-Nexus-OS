import { useMemo, useState } from "react";
import { cx, fileIcon, languageTone } from "../lib/format";
import type { FileRow } from "../lib/types";
import { Icon } from "./icons";

interface Node {
  name: string;
  path: string;
  children: Map<string, Node>;
  file?: FileRow;
}

function buildTree(files: FileRow[]): Node {
  const root: Node = { name: "", path: "", children: new Map() };
  for (const file of files) {
    const parts = file.path.split("/");
    let cursor = root;
    parts.forEach((part, index) => {
      const path = parts.slice(0, index + 1).join("/");
      if (!cursor.children.has(part)) {
        cursor.children.set(part, { name: part, path, children: new Map() });
      }
      cursor = cursor.children.get(part)!;
      if (index === parts.length - 1) cursor.file = file;
    });
  }
  return root;
}

function Branch({
  node,
  depth,
  activePath,
  onOpen,
  onDelete,
  onRename,
  expanded,
  toggle,
}: {
  node: Node;
  depth: number;
  activePath: string | null;
  onOpen: (file: FileRow) => void;
  onDelete: (file: FileRow) => void;
  onRename: (file: FileRow) => void;
  expanded: Set<string>;
  toggle: (path: string) => void;
}) {
  const entries = [...node.children.values()].sort((a, b) => {
    const aDir = a.children.size > 0;
    const bDir = b.children.size > 0;
    if (aDir !== bDir) return aDir ? -1 : 1;
    return a.name.localeCompare(b.name);
  });

  return (
    <>
      {entries.map((entry) => {
        const isDir = entry.children.size > 0;
        const open = expanded.has(entry.path);
        if (isDir) {
          return (
            <div key={entry.path}>
              <button
                onClick={() => toggle(entry.path)}
                className="group flex w-full items-center gap-1.5 px-2 py-[3px] text-left text-[11.5px] text-muted transition-colors hover:bg-[#141820] hover:text-ink"
                style={{ paddingLeft: 8 + depth * 11 }}
              >
                <Icon
                  name="chevron"
                  size={9}
                  className={cx("shrink-0 text-faint transition-transform", open && "rotate-90")}
                />
                <Icon name="folder" size={12} className="shrink-0 text-[#6a7383]" />
                <span className="truncate">{entry.name}</span>
              </button>
              {open && (
                <Branch
                  node={entry}
                  depth={depth + 1}
                  activePath={activePath}
                  onOpen={onOpen}
                  onDelete={onDelete}
                  onRename={onRename}
                  expanded={expanded}
                  toggle={toggle}
                />
              )}
            </div>
          );
        }
        const file = entry.file;
        if (!file) return null;
        const tone = languageTone[file.language] ?? "#5d6470";
        const active = activePath === file.path;
        return (
          <div
            key={entry.path}
            className={cx(
              "group flex items-center gap-1.5 pr-1.5 transition-colors",
              active ? "bg-[#171b22]" : "hover:bg-[#12161c]",
            )}
            style={{ paddingLeft: 8 + depth * 11 }}
          >
            <button
              onClick={() => onOpen(file)}
              className="flex min-w-0 flex-1 items-center gap-1.5 py-[3px] text-left"
              title={file.path}
            >
              <span
                className="w-4 shrink-0 text-center font-mono text-[8px] leading-none"
                style={{ color: active ? tone : "#5d6470" }}
              >
                {fileIcon(file.path)}
              </span>
              <span className={cx("truncate text-[11.5px]", active ? "text-ink" : "text-[#aeb6c4]")}>
                {entry.name}
              </span>
            </button>
            <span className="flex items-center gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
              <button
                onClick={() => onRename(file)}
                className="text-faint transition-colors hover:text-ink"
                title="Rename file"
                aria-label={`Rename ${file.path}`}
              >
                <Icon name="edit" size={9} />
              </button>
              <button
                onClick={() => onDelete(file)}
                className="text-faint transition-colors hover:text-danger"
                title="Delete file"
                aria-label={`Delete ${file.path}`}
              >
                <Icon name="x" size={10} />
              </button>
            </span>
          </div>
        );
      })}
    </>
  );
}

export function FileTree({
  files,
  activePath,
  onOpen,
  onCreate,
  onDelete,
  onRename,
}: {
  files: FileRow[];
  activePath: string | null;
  onOpen: (file: FileRow) => void;
  onCreate: () => void;
  onDelete: (file: FileRow) => void;
  onRename: (file: FileRow) => void;
}) {
  const [query, setQuery] = useState("");
  const tree = useMemo(() => buildTree(files), [files]);
  const [expanded, setExpanded] = useState<Set<string>>(() => {
    const paths = new Set<string>();
    for (const file of files) {
      const parts = file.path.split("/");
      for (let index = 1; index < parts.length; index += 1) {
        paths.add(parts.slice(0, index).join("/"));
      }
    }
    return paths;
  });

  const toggle = (path: string) =>
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });

  const visible = query.trim()
    ? files.filter((file) => file.path.toLowerCase().includes(query.trim().toLowerCase()))
    : null;

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#0a0c10]">
      <div className="flex items-center gap-1.5 border-b border-line px-2 py-1.5">
        <Icon name="folder" size={12} className="text-faint" />
        <span className="label">Explorer</span>
        <span className="ml-auto font-mono text-[9px] text-faint">{files.length}</span>
        <button className="ml-1 text-faint transition-colors hover:text-accent" onClick={onCreate} title="New file">
          <Icon name="plus" size={13} />
        </button>
      </div>
      <div className="border-b border-line-soft px-2 py-1.5">
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Filter files"
          className="w-full bg-transparent font-mono text-[10.5px] text-ink placeholder:text-faint focus:outline-none"
          aria-label="Filter project files"
        />
      </div>
      <div className="scroll-area flex-1 py-1">
        {visible ? (
          visible.map((file) => (
            <button
              key={file.id}
              onClick={() => onOpen(file)}
              className={cx(
                "flex w-full items-center gap-2 px-3 py-[3px] text-left text-[11.5px]",
                activePath === file.path ? "bg-[#171b22] text-ink" : "text-[#aeb6c4] hover:bg-[#12161c]",
              )}
            >
              <span className="font-mono text-[8px] text-faint">{fileIcon(file.path)}</span>
              <span className="truncate">{file.path}</span>
            </button>
          ))
        ) : (
          <Branch
            node={tree}
            depth={0}
            activePath={activePath}
            onOpen={onOpen}
            onDelete={onDelete}
            onRename={onRename}
            expanded={expanded}
            toggle={toggle}
          />
        )}
      </div>
      <div className="border-t border-line px-2 py-1.5 font-mono text-[9px] uppercase tracking-[0.08em] text-faint">
        SQLite-backed · paths validated
      </div>
    </div>
  );
}
