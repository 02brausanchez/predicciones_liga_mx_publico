/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Poppins", "ui-sans-serif", "system-ui", "sans-serif"],
        display: ["Montserrat", "Poppins", "ui-sans-serif", "sans-serif"],
      },
      colors: {
        ink: "var(--color-text)",
        canvas: "var(--color-bg)",
        card: "var(--color-card)",
        line: "var(--color-border)",
        muted: "var(--color-text-secondary)",
        accent: "var(--color-accent)",
        "accent-2": "var(--color-accent-secondary)",
        "accent-detail": "var(--color-accent-detail)",
        "on-accent": "var(--color-on-accent)",
        brand: {
          50: "#effcf8",
          100: "#d8f6ee",
          500: "#0f9f83",
          600: "#0f766e",
          700: "#115e59",
          900: "#123d3a",
        },
      },
      borderRadius: {
        card: "16px",
        control: "12px",
        badge: "9999px",
      },
      boxShadow: {
        card: "0 4px 12px rgba(0, 0, 0, 0.06)",
        elevation: "0 4px 12px rgba(0, 0, 0, 0.06)",
      },
      transitionDuration: {
        ui: "180ms",
      },
      transitionProperty: {
        ui: "transform, opacity",
      },
    },
  },
  plugins: [],
};
