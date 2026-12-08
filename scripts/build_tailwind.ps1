# Rebuild static/css/tailwind.css after changing Tailwind classes in templates/ or static/js/.
# Needs the Tailwind v3 standalone CLI (not committed):
#   https://github.com/tailwindlabs/tailwindcss/releases/tag/v3.4.17  (tailwindcss-windows-x64.exe)
# Usage: .\scripts\build_tailwind.ps1 -Cli C:\chemin\vers\tailwindcss.exe
param([Parameter(Mandatory = $true)][string]$Cli)
& $Cli -c tailwind.config.js -i static/css/tailwind.input.css -o static/css/tailwind.css --minify
