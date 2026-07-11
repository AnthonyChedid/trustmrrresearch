import { NavLink, Route, Routes } from "react-router-dom";
import Compare from "./pages/Compare";
import Overview from "./pages/Overview";
import ResearchQueue from "./pages/ResearchQueue";
import Settings from "./pages/Settings";
import StartupDetailPage from "./pages/StartupDetail";
import Startups from "./pages/Startups";

const NAV = [
  { to: "/", label: "Overview" },
  { to: "/startups", label: "Startups" },
  { to: "/compare", label: "Compare" },
  { to: "/research", label: "Research" },
  { to: "/settings", label: "Settings" },
];

export default function App() {
  return (
    <div className="min-h-screen">
      <header
        className="sticky top-0 z-10 border-b px-6 py-3"
        style={{ background: "var(--surface-1)", borderColor: "var(--border-hairline)" }}
      >
        <div className="flex items-center gap-8">
          <h1 className="text-base font-bold">TrustMRR Deal Screener</h1>
          <nav className="flex gap-4 text-sm">
            {NAV.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.to === "/"}
                className={({ isActive }) =>
                  isActive ? "font-semibold" : "hover:underline"
                }
                style={({ isActive }) => ({
                  color: isActive ? "var(--series-1)" : "var(--text-secondary)",
                })}
              >
                {n.label}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-6 py-6">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/startups" element={<Startups />} />
          <Route path="/startups/:slug" element={<StartupDetailPage />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/research" element={<ResearchQueue />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
      </main>
    </div>
  );
}
