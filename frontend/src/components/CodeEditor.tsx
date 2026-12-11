import Editor, { loader, type BeforeMount } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import editorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";
import cssWorker from "monaco-editor/esm/vs/language/css/css.worker?worker";
import htmlWorker from "monaco-editor/esm/vs/language/html/html.worker?worker";
import jsonWorker from "monaco-editor/esm/vs/language/json/json.worker?worker";
import tsWorker from "monaco-editor/esm/vs/language/typescript/ts.worker?worker";
import { useCallback, useEffect, useRef } from "react";
import { Spinner } from "./ui";

type Layoutable = { layout: (dimensions?: { width: number; height: number }) => void };

/**
 * Monaco is created before the flex pane has its final size, so its built-in
 * automaticLayout can leave the editor stuck at its 5x5 minimum. Drive layout from
 * the container instead, which is authoritative for every case we mount.
 */
function useEditorLayout() {
  const containerRef = useRef<HTMLDivElement>(null);
  const editorRef = useRef<Layoutable | null>(null);

  const applyLayout = useCallback(() => {
    const element = containerRef.current;
    if (!element || !editorRef.current) return;
    // Grid/flex parents can briefly report an unbounded size while mounting, and
    // Monaco turns that into a six-figure canvas, so clamp to plausible numbers.
    const width = Math.min(element.clientWidth, 8000);
    const height = Math.min(element.clientHeight, 4000);
    if (width > 0 && height > 0) editorRef.current.layout({ width, height });
  }, []);

  useEffect(() => {
    const element = containerRef.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => applyLayout());
    observer.observe(element);
    applyLayout();
    return () => observer.disconnect();
  }, [applyLayout]);

  const attach = useCallback(
    (editor: Layoutable) => {
      editorRef.current = editor;
      applyLayout();
    },
    [applyLayout],
  );

  return { containerRef, attach, applyLayout };
}

// Bundle Monaco locally instead of pulling it from a CDN at runtime.
(self as unknown as { MonacoEnvironment: unknown }).MonacoEnvironment = {
  getWorker(_workerId: string, label: string) {
    if (label === "json") return new jsonWorker();
    if (label === "css" || label === "scss" || label === "less") return new cssWorker();
    if (label === "html" || label === "handlebars" || label === "razor") return new htmlWorker();
    if (label === "typescript" || label === "javascript") return new tsWorker();
    return new editorWorker();
  },
};

loader.config({ monaco });

const LANGUAGE_MAP: Record<string, string> = {
  python: "python",
  javascript: "javascript",
  typescript: "typescript",
  html: "html",
  css: "css",
  json: "json",
  markdown: "markdown",
  sql: "sql",
  yaml: "yaml",
  shell: "shell",
  toml: "ini",
  plaintext: "plaintext",
  dotenv: "ini",
};

const beforeMount: BeforeMount = (monaco) => {
  monaco.editor.defineTheme("nexus-dark", {
    base: "vs-dark",
    inherit: true,
    rules: [
      { token: "comment", foreground: "5d6470", fontStyle: "italic" },
      { token: "keyword", foreground: "9aa7ff" },
      { token: "string", foreground: "c9e08a" },
      { token: "number", foreground: "f0b45a" },
      { token: "type", foreground: "6ee7c7" },
      { token: "function", foreground: "d7f45a" },
      { token: "variable", foreground: "e8eaf0" },
      { token: "delimiter", foreground: "8b93a2" },
    ],
    colors: {
      "editor.background": "#0b0d11",
      "editor.foreground": "#dfe3ea",
      "editorLineNumber.foreground": "#333a46",
      "editorLineNumber.activeForeground": "#8b93a2",
      "editor.selectionBackground": "#26303d",
      "editor.inactiveSelectionBackground": "#1b222c",
      "editor.lineHighlightBackground": "#10141a",
      "editorCursor.foreground": "#d7f45a",
      "editorIndentGuide.background1": "#171b22",
      "editorIndentGuide.activeBackground1": "#2a3140",
      "editorWidget.background": "#11141a",
      "editorWidget.border": "#22262f",
      "editorSuggestWidget.background": "#11141a",
      "editorSuggestWidget.selectedBackground": "#1c222c",
      "editorHoverWidget.background": "#11141a",
      "editorHoverWidget.border": "#22262f",
      "scrollbarSlider.background": "#22262f80",
      "scrollbarSlider.hoverBackground": "#333a46",
      "minimap.background": "#0b0d11",
      "diffEditor.insertedTextBackground": "#d7f45a18",
      "diffEditor.removedTextBackground": "#ff6a5f18",
      "diffEditor.insertedLineBackground": "#d7f45a0d",
      "diffEditor.removedLineBackground": "#ff6a5f0d",
    },
  });
};

const OPTIONS = {
  fontFamily: "'JetBrains Mono', 'Cascadia Mono', Consolas, monospace",
  fontSize: 12.5,
  lineHeight: 20,
  fontLigatures: true,
  minimap: { enabled: true, maxColumn: 70, renderCharacters: false },
  scrollBeyondLastLine: false,
  smoothScrolling: true,
  cursorBlinking: "smooth" as const,
  cursorSmoothCaretAnimation: "on" as const,
  renderLineHighlight: "line" as const,
  padding: { top: 12, bottom: 24 },
  automaticLayout: true,
  tabSize: 4,
  wordWrap: "off" as const,
  scrollbar: { verticalScrollbarSize: 9, horizontalScrollbarSize: 9, useShadows: false },
  overviewRulerBorder: false,
  hideCursorInOverviewRuler: true,
  guides: { indentation: true },
  bracketPairColorization: { enabled: true },
};

export function CodeEditor({
  value,
  language,
  onChange,
  readOnly = false,
}: {
  value: string;
  language: string;
  onChange: (value: string) => void;
  readOnly?: boolean;
}) {
  const { containerRef, attach } = useEditorLayout();

  const handleMount = useCallback(
    (editor: Parameters<NonNullable<React.ComponentProps<typeof Editor>["onMount"]>>[0]) => {
      editor.updateOptions({ readOnly });
      attach(editor);
    },
    [attach, readOnly],
  );

  return (
    <div ref={containerRef} className="h-full w-full">
      <Editor
        height="100%"
        theme="nexus-dark"
        language={LANGUAGE_MAP[language] ?? "plaintext"}
        value={value}
        beforeMount={beforeMount}
        onMount={handleMount}
        onChange={(next) => onChange(next ?? "")}
        options={{ ...OPTIONS, readOnly }}
        loading={
          <div className="grid h-full place-items-center bg-[#0b0d11]">
            <Spinner />
          </div>
        }
      />
    </div>
  );
}

type PatchRow = {
  kind: "add" | "del" | "ctx" | "hunk" | "meta";
  oldNo: string;
  newNo: string;
  text: string;
};

function parsePatch(patch: string): PatchRow[] {
  let oldLine = 0;
  let newLine = 0;
  return patch.split("\n").map((line) => {
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(line);
    if (hunk) {
      oldLine = Number(hunk[1]);
      newLine = Number(hunk[2]);
      return { kind: "hunk", oldNo: "", newNo: "", text: line };
    }
    if (line.startsWith("+")) return { kind: "add", oldNo: "", newNo: String(newLine++), text: line.slice(1) };
    if (line.startsWith("-")) return { kind: "del", oldNo: String(oldLine++), newNo: "", text: line.slice(1) };
    if (line.startsWith(" ")) {
      return { kind: "ctx", oldNo: String(oldLine++), newNo: String(newLine++), text: line.slice(1) };
    }
    return { kind: "meta", oldNo: "", newNo: "", text: line };
  });
}

const PATCH_TONE: Record<PatchRow["kind"], string> = {
  add: "bg-[#101a10] text-[#c9e08a]",
  del: "bg-[#1a1010] text-[#ff9a8f]",
  ctx: "text-[#a9b3c1]",
  hunk: "bg-[#11141a] text-[#7d8695]",
  meta: "text-[#5d6470]",
};

/** Unified patch view: no editor instance, no measurement, always legible. */
export function PatchView({ patch, emptyLabel = "No textual changes." }: { patch: string; emptyLabel?: string }) {
  const rows = parsePatch(patch || "");
  const meaningful = rows.some((row) => row.kind === "add" || row.kind === "del");

  return (
    <div className="h-full overflow-auto bg-[#080a0d] font-mono text-[11.5px] leading-[19px]">
      {!meaningful ? (
        <p className="p-3 text-[11px] text-faint">{emptyLabel}</p>
      ) : (
        <table className="w-full border-collapse">
          <tbody>
            {rows.map((row, index) => (
              <tr key={index} className={PATCH_TONE[row.kind]}>
                <td className="w-10 select-none border-r border-line-soft px-1.5 text-right align-top text-[9.5px] text-faint">
                  {row.oldNo}
                </td>
                <td className="w-10 select-none border-r border-line-soft px-1.5 text-right align-top text-[9.5px] text-faint">
                  {row.newNo}
                </td>
                <td className="w-4 select-none pl-1.5 align-top opacity-70">
                  {row.kind === "add" ? "+" : row.kind === "del" ? "-" : " "}
                </td>
                <td className="whitespace-pre-wrap break-words py-0 pr-3 align-top">{row.text || " "}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
