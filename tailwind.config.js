/** Tailwind v3 build config (replaces the inline config of the former Play CDN).
 * Build: scripts/build_tailwind.ps1 -> static/css/tailwind.css (committed). */
module.exports = {
  content: ['./templates/**/*.html', './static/js/**/*.js'],
  theme: {
    extend: {
      fontFamily: {
        pixel: ['Press Start 2P', 'cursive'],
      },
    },
  },
  plugins: [],
};
