import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const { VITE_DEV_API_PROXY_TARGET } = loadEnv(mode, ".", "VITE_");
  const proxy = { "/api": VITE_DEV_API_PROXY_TARGET || "http://127.0.0.1:8000" };
  return { plugins: [react()], server: { proxy }, preview: { proxy } };
});

