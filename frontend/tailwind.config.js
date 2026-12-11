/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#08090b",
        surface: "#0c0e12",
        panel: "#101317",
        raised: "#151920",
        line: "#22262f",
        "line-soft": "#191d24",
        ink: "#e8eaf0",
        muted: "#8b93a2",
        faint: "#5d6470",
        accent: "#d7f45a",
        "accent-ink": "#12150a",
        violet: "#9aa7ff",
        danger: "#ff6a5f",
        warn: "#f0b45a",
        teal: "#6ee7c7",
      },
      fontFamily: {
        sans: ["Inter", "Segoe UI", "system-ui", "sans-serif"],
        mono: ["'JetBrains Mono'", "Cascadia Mono", "Consolas", "monospace"],
      },
      fontSize: {
        "2xs": ["10px", "14px"],
        "3xs": ["9px", "12px"],
      },
      borderRadius: {
        xs: "2px",
        sm: "3px",
        DEFAULT: "4px",
      },
      transitionTimingFunction: {
        out: "cubic-bezier(0.16, 1, 0.3, 1)",
      },
      keyframes: {
        "fade-up": {
          from: { opacity: "0", transform: "translateY(6px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        "sweep": {
          "0%": { transform: "translateX(-100%)" },
          "100%": { transform: "translateX(100%)" },
        },
        pulse2: {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.35" },
        },
      },
      animation: {
        "fade-up": "fade-up 260ms cubic-bezier(0.16, 1, 0.3, 1) both",
        sweep: "sweep 1.4s linear infinite",
        pulse2: "pulse2 1.8s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};
