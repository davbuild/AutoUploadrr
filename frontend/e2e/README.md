# Pruebas de extremo a extremo

Recorren el panel real en un navegador. Necesitan una instancia **desechable** (sin volumen, con un administrador conocido): nunca la tuya.

```bash
docker run -d --rm --name aur-e2e -p 3996:8000 \
  -e AUR_BOOTSTRAP_ADMIN_EMAIL=e2e@example.com -e AUR_BOOTSTRAP_ADMIN_PASSWORD=e2e-password-long-enough autouploadrr:latest
cd frontend && npm ci && npx playwright install chromium
E2E_URL=http://127.0.0.1:3996 E2E_EMAIL=e2e@example.com E2E_PASSWORD=e2e-password-long-enough npm run e2e
```
