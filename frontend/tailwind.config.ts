import type { Config } from "tailwindcss";

/**
 * "Broadcast Terminal" design tokens — a floodlit-night-match palette.
 * The amber `signal` is reserved exclusively for value/+EV and must mean something.
 */
const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        base: "#0B1410",
        surface: "#12211A",
        line: "#3A4A42",
        text: "#E8EFEA",
        muted: "#8A998F",
        signal: "#E8B23A",
        negative: "#C5524A",
      },
      fontFamily: {
        display: ["var(--font-display)", "system-ui", "sans-serif"],
        body: ["var(--font-body)", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
      },
      borderColor: {
        DEFAULT: "#3A4A42",
      },
    },
  },
  plugins: [],
};

export default config;
