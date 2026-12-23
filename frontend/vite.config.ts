import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// В разработке экран ходит в API сервера на :8000; в сборке сервер сам отдаёт экран
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:8000" } },
});
