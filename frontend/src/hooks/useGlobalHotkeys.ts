import { useEffect, useRef } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useUi } from "../store/ui";

const ROUTES: Record<string, string> = {
  c: "",
  s: "/studio",
  a: "/agents",
  d: "/debugger",
  r: "/architecture",
  l: "/delivery",
  t: "/analytics",
};

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName.toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || target.isContentEditable;
}

export function useGlobalHotkeys() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  // Hotkeys live above the route tree, so read the project id from the URL.
  const projectId = pathname.match(/^\/p\/([^/]+)/)?.[1];
  const setPalette = useUi((state) => state.setPalette);
  const pending = useRef(false);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      const mod = event.metaKey || event.ctrlKey;
      if (mod && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette(true);
        return;
      }
      if (isTyping(event.target) || mod || event.altKey) return;

      if (pending.current) {
        const route = ROUTES[event.key.toLowerCase()];
        pending.current = false;
        if (route === undefined) return;
        event.preventDefault();
        navigate(route && projectId ? `/p/${projectId}${route}` : "/");
        return;
      }
      if (event.key.toLowerCase() === "g") {
        pending.current = true;
        window.setTimeout(() => {
          pending.current = false;
        }, 900);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [navigate, projectId, setPalette]);
}
