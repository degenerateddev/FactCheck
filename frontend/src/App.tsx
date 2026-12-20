import { useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import Recorder from "./components/Recorder";
import { ProvidersProvider } from "./hooks";
import Home from "./pages/Home";
import JobPage from "./pages/Job";
import Settings from "./pages/Settings";

export default function App() {
  const [recorderOpen, setRecorderOpen] = useState(false);
  const link = ({ isActive }: { isActive: boolean }) =>
    `px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
      isActive ? "bg-raised text-ink" : "text-muted hover:bg-raised/60 hover:text-ink"
    }`;
  return (
    <ProvidersProvider>
      <header className="sticky top-0 z-20 border-b border-line bg-canvas">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3">
          <NavLink to="/" className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-canvas">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" className="h-4.5 w-4.5">
                <path d="M12 3 4 6v6c0 4.5 3.4 8.3 8 9 4.6-.7 8-4.5 8-9V6z" />
                <path d="m8.5 12 2.5 2.5 4.5-5" />
              </svg>
            </span>
            <span className="text-lg font-semibold tracking-tight">
              FactCheck
            </span>
          </NavLink>
          <nav className="flex gap-1">
            <button
              onClick={() => setRecorderOpen((o) => !o)}
              aria-expanded={recorderOpen}
              className={`cursor-pointer ${link({ isActive: recorderOpen })}`}
            >
              Record
            </button>
            <NavLink to="/" end className={link}>Checks</NavLink>
            <NavLink to="/settings" className={link}>Settings</NavLink>
          </nav>
        </div>
        <Recorder open={recorderOpen} onClose={() => setRecorderOpen(false)} />
      </header>
      <main className="mx-auto max-w-7xl px-4 py-8">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/jobs/:id" element={<JobPage />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
      </main>
    </ProvidersProvider>
  );
}
