import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
// Fonts are bundled (no CDN): Latin subsets only; Indic scripts use the system's Noto/Sangam faces.
import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "./styles.css";
import { applyTheme } from "./state/theme";

applyTheme();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
