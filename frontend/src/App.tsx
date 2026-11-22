import { NavLink, Route, Routes } from "react-router-dom";
import { ProvidersProvider } from "./hooks";
import Home from "./pages/Home";
import JobPage from "./pages/Job";
import Settings from "./pages/Settings";

export default function App() {
  const link = ({ isActive }: { isActive: boolean }) =>
    `px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
      isActive ? "bg-slate-900 text-white shadow-sm" : "text-slate-600 hover:bg-slate-900/5 hover:text-slate-900"
    }`;
  return (
    <ProvidersProvider>
      <header className="sticky top-0 z-20 border-b border-slate-200/70 bg-white/75 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
          <NavLink to="/" className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-emerald-500 to-sky-600 text-white shadow-md shadow-emerald-600/20">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" className="h-4.5 w-4.5">
                <path d="M12 3 4 6v6c0 4.5 3.4 8.3 8 9 4.6-.7 8-4.5 8-9V6z" />
                <path d="m8.5 12 2.5 2.5 4.5-5" />
              </svg>
            </span>
            <span className="text-lg font-semibold tracking-tight">
              Fact<span className="text-emerald-600">Check</span>
            </span>
          </NavLink>
          <nav className="flex gap-1">
            <NavLink to="/" end className={link}>Videos</NavLink>
            <NavLink to="/settings" className={link}>Settings</NavLink>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/jobs/:id" element={<JobPage />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
      </main>
    </ProvidersProvider>
  );
}
