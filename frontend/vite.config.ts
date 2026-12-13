import path from "node:path"
import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "./src"),
    },
  },
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: "vendor-prosemirror", test: /node_modules\/(prosemirror|orderedmap|rope-sequence|w3c-keyname)/ },
            { name: "vendor-tiptap", test: /node_modules\/@tiptap/ },
            { name: "vendor-markdown", test: /node_modules\/(tiptap-markdown|markdown-it|entities|linkify-it|mdurl|uc\.micro)/ },
            { name: "vendor-motion", test: /node_modules\/(framer-motion|motion-dom|motion-utils)/ },
            { name: "vendor-ui", test: /node_modules\/(@base-ui|lucide-react|sonner|@dnd-kit)/ },
            { name: "vendor-chrono", test: /node_modules\/chrono-node/ },
            { name: "vendor-react", test: /node_modules\/(react|react-dom|scheduler|@tanstack|zustand)/ },
          ],
        },
      },
    },
  },
  server: {
    port: 5173,
  },
})
