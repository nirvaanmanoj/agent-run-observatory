import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { start } from "./api";
import { App } from "./App";
import "./index.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing #root element");

// Outside React, which may run effects twice: a refresh token must be used only once.
void start();

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
