import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: ["class", ".dark-theme"],
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        primary: {
          DEFAULT: "var(--primary)",
          hover: "var(--primary-hover)",
        },
        accent: "var(--accent)",
        ink: "var(--ink)",
        surface: "var(--surface)",
        card: "var(--card)",
        muted: {
          DEFAULT: "var(--ink-light)",
          foreground: "var(--ink-light)",
        },
        border: "var(--border-light)",
        background: "var(--surface)",
        foreground: "var(--ink)",
        brand: {
          50: "#ecfdf5",
          100: "#d1fae5",
          200: "#a7f3d0",
          500: "#10b981",
          600: "#059669",
          700: "#059669",
          800: "#047857",
        },
      },
      fontFamily: {
        sans: ["var(--font-outfit)", "Outfit", "system-ui", "-apple-system", "sans-serif"],
        display: ["var(--font-outfit)", "Outfit", "system-ui", "-apple-system", "sans-serif"],
        body: ["var(--font-outfit)", "Outfit", "system-ui", "-apple-system", "sans-serif"],
      },
      boxShadow: {
        card: "0 12px 42px -10px rgba(0, 0, 0, 0.05), 0 1px 3px rgba(0, 0, 0, 0.03)",
        "card-hover": "0 20px 50px -12px rgba(16, 185, 129, 0.08), 0 1px 3px rgba(16, 185, 129, 0.02)",
        modal: "0 24px 64px rgba(15, 23, 42, 0.15)",
      },
      animation: {
        "fade-up": "fadeUp 0.4s cubic-bezier(0.16, 1, 0.3, 1) both",
        "fade-in": "fadeIn 0.3s ease both",
        shimmer: "shimmer 1.5s infinite linear",
      },
      keyframes: {
        fadeUp: {
          from: { opacity: "0", transform: "translateY(10px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        fadeIn: {
          from: { opacity: "0" },
          to: { opacity: "1" },
        },
        shimmer: {
          "0%": { backgroundPosition: "-200% 0" },
          "100%": { backgroundPosition: "200% 0" },
        },
      },
    },
  },
  plugins: [],
};

export default config;
