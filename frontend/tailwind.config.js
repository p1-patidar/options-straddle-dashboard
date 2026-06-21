/** @type {import('tailwindcss').Config} */
export default {
    content: [
        "./index.html",
        "./src/**/*.{js,ts,jsx,tsx}",
    ],
    theme: {
        extend: {
            colors: {
                primary: '#3b82f6',
                success: '#10b981',
                danger: '#ef4444',
                dark: {
                    DEFAULT: '#0f172a',
                    lighter: '#1e293b',
                    card: '#1e293b',
                }
            }
        },
    },
    plugins: [],
}
