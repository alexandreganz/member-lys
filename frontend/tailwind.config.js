/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      colors: {
        bg: '#0a0a0a',
        card: '#1a1a1a',
        border: '#2a2a2a',
        accent: '#00d4ff',
        'accent-dim': '#0099bb',
        text: '#f5f5f5',
        muted: '#888888',
        green: '#00c85a',
        red: '#ff3b30',
        blue: '#4b9eff',
      },
      fontFamily: {
        mono: ['JetBrains Mono', 'Fira Code', 'Consolas', 'monospace'],
        sans: ['Inter', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
