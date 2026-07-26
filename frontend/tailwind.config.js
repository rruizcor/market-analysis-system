/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: { DEFAULT: '#1a1a1a', soft: '#5c5c5c', faint: '#8a8a8a' },
        sage: { 50: '#f4f7f4', 100: '#e6ede6', 500: '#5f7a5f', 600: '#4b634b', 700: '#3b4e3b' },
      },
    },
  },
  plugins: [],
}
