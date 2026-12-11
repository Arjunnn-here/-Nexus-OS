import { Link, Route, Routes } from "react-router-dom";
import { CommandPalette } from "./components/CommandPalette";
import { ProjectLayout } from "./components/ProjectLayout";
import { useGlobalHotkeys } from "./hooks/useGlobalHotkeys";
import { Agents } from "./pages/Agents";
import { Analytics } from "./pages/Analytics";
import { Architecture } from "./pages/Architecture";
import { CommandCenter } from "./pages/CommandCenter";
import { Debugger } from "./pages/Debugger";
import { Delivery } from "./pages/Delivery";
import { ProjectOverview } from "./pages/ProjectOverview";
import { Studio } from "./pages/Studio";

function NotFound() {
  return (
    <div className="grid h-screen place-items-center bg-canvas px-6">
      <div className="max-w-sm text-center">
        <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">404 · route not found</p>
        <h1 className="mt-2 text-[20px] font-medium">This workspace path does not exist.</h1>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted">
          The project may have been deleted, or the link is stale.
        </p>
        <Link className="btn btn-primary mt-4" to="/">
          Back to command center
        </Link>
      </div>
    </div>
  );
}

export default function App() {
  useGlobalHotkeys();
  return (
    <>
      <Routes>
        <Route path="/" element={<CommandCenter />} />
        <Route path="/p/:projectId" element={<ProjectLayout />}>
          <Route index element={<ProjectOverview />} />
          <Route path="studio" element={<Studio />} />
          <Route path="agents" element={<Agents />} />
          <Route path="debugger" element={<Debugger />} />
          <Route path="architecture" element={<Architecture />} />
          <Route path="delivery" element={<Delivery />} />
          <Route path="analytics" element={<Analytics />} />
        </Route>
        <Route path="*" element={<NotFound />} />
      </Routes>
      <CommandPalette />
    </>
  );
}
