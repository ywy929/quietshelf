import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { FloorPage } from "./floor/FloorPage";
import "./style.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {window.location.pathname.startsWith("/floor") ? <FloorPage /> : <App />}
  </StrictMode>,
);
