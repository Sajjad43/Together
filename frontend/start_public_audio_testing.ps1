# Run in a separate PowerShell process so these Vite settings do not persist.
$env:VITE_USE_MOCK_API = 'false'
$env:VITE_VOICE_ENROLLMENT_ENABLED = 'true'
$env:VITE_PUBLIC_AUDIO_TESTING = 'true'
$env:VITE_BACKEND_PROXY_TARGET = 'http://127.0.0.1:8011'
$env:VITE_API_BASE_URL = ''
npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort --bypass-lock
