#!/usr/bin/env node
/**
 * Runs the FastAPI backend and the Vite dev server together.
 * Zero dependencies: forwards output with a prefix and stops both on Ctrl+C.
 */
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const isWindows = process.platform === "win32";
const python = join(
  root,
  "backend",
  ".venv",
  isWindows ? "Scripts/python.exe" : "bin/python"
);

if (!existsSync(python)) {
  console.error(
    `[dev] Missing virtualenv at ${python}\n` +
      "      Create it first:\n" +
      "        python -m venv backend/.venv\n" +
      "        backend/.venv/Scripts/python -m pip install -r backend/requirements.txt"
  );
  process.exit(1);
}

const children = [];

function start(name, command, args, options) {
  const child = spawn(command, args, { cwd: root, ...options });
  children.push(child);
  const pipe = (stream, target) => {
    let buffer = "";
    stream.on("data", (chunk) => {
      buffer += chunk.toString();
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) target.write(`[${name}] ${line}\n`);
    });
  };
  pipe(child.stdout, process.stdout);
  pipe(child.stderr, process.stderr);
  child.on("exit", (code) => {
    if (code && code !== 0) console.error(`[dev] ${name} exited with code ${code}`);
    stop(code ?? 0);
  });
  return child;
}

let stopping = false;
function stop(code) {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    if (!child.killed) child.kill("SIGTERM");
  }
  setTimeout(() => process.exit(code), 300);
}

start(
  "api",
  python,
  ["-m", "uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000"],
  { cwd: join(root, "backend") }
);
start("web", isWindows ? "npm.cmd" : "npm", ["run", "dev"], {
  cwd: join(root, "frontend"),
});

process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));
