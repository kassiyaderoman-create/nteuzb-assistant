import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { initTelegram } from "./telegram";
import { isTelegramLaunchHash } from "./router";
import "./styles.css";

initTelegram();
// telegram-web-app.js has already read its launch parameters from the hash; replace them with the home route
// so the back button and reloads work with clean routes.
if (isTelegramLaunchHash(location.hash)) history.replaceState(null, "", location.pathname + location.search + "#/");
const root = document.getElementById("root");
if (root) createRoot(root).render(<StrictMode><App /></StrictMode>);
