/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
    './components/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      colors: {
        // ArthNex AI brand palette — dark financial terminal theme
        brand: {
          50: '#e8f4fd',
          100: '#c5e3fa',
          200: '#8ec8f5',
          300: '#57adf0',
          400: '#2196F3',
          500: '#1976D2',
          600: '#1565C0',
          700: '#0D47A1',
          800: '#0a3272',
          900: '#071e44',
        },
        surface: {
          0: '#0a0e17',    // Deepest background
          1: '#0f1523',    // Card/panel background
          2: '#151c2e',    // Elevated surface
          3: '#1a2236',    // Hover state
          4: '#1f293f',    // Active state
        },
        accent: {
          green: '#00C853',
          red: '#FF1744',
          amber: '#FFD600',
          cyan: '#00E5FF',
        },
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'Fira Code', 'monospace'],
      },
    },
  },
  plugins: [],
};
