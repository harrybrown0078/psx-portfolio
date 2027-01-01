# Muft public link: GitHub + Render + Turso

GitHub par code, Render par app, Turso par database. Link `naam.onrender.com` hota hai.

**Render > New > Web Service** mein:

| Field | Value |
|---|---|
| Language | Python 3 |
| Branch | `main` |
| Region | Singapore |
| Root Directory | khali |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `gunicorn wsgi:application --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 120` |
| Instance Type | Free |

**Environment Variables:**

| Name | Value |
|---|---|
| `TURSO_DATABASE_URL` | Turso ka `libsql://...` address |
| `TURSO_AUTH_TOKEN` | Turso ka token (Read & Write, kabhi expire na ho) |
| `PSX_INVITE` | apna khufia code, kam az kam 12 characters |

Token aur invite code GitHub par kabhi na daalein. Naye account band karne hon to `PSX_INVITE` hata dein.

Muft plan: 15 minute koi na khole to app so jati hai, agli dafa khulne mein taqreeban 1 minute lagta hai. Record Turso mein mehfooz rehta hai.
