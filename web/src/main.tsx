import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import "./styles.css";
import "./app.css";
import { HealthProvider } from "./lib/health";
import { HandoffProvider } from "./lib/handoff";
import SearchPage from "./pages/SearchPage";
import ViewerPage from "./pages/ViewerPage";
import CreatePage from "./pages/CreatePage";
import LogoPage from "./pages/LogoPage";
import SettingsPage from "./pages/SettingsPage";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <HealthProvider>
      <HandoffProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={<SearchPage />} />
            <Route path="/viewer" element={<ViewerPage />} />
            <Route path="/create" element={<CreatePage />} />
            <Route path="/logo" element={<LogoPage />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Routes>
        </BrowserRouter>
      </HandoffProvider>
    </HealthProvider>
  </StrictMode>,
);
