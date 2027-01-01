# Muft public link: GitHub + Vercel + Turso

GitHub par code, Vercel par app, Turso par database. Link `naam.vercel.app` hota hai.

1. https://vercel.com/signup > **Hobby** > **Continue with GitHub** (`harrybrown0078` account se).
2. **Add New > Project** > `psx-portfolio` > **Import**. Build settings waise hi chhorein.
3. **Environment Variables:**

| Name | Value |
|---|---|
| `TURSO_DATABASE_URL` | Turso ka `libsql://...` address |
| `TURSO_AUTH_TOKEN` | Turso ka token (Read & Write, kabhi expire na ho) |
| `PSX_INVITE` | apna khufia code, kam az kam 12 characters |
| `PSX_ADMIN` | admin account ka naam (pehle account banayein, phir ye dalein) |

4. **Deploy**. Baad mein koi value badlein to Redeploy zaroori hai.

Token aur invite code GitHub par kabhi na daalein. Naye account band karne hon to `PSX_INVITE` hata kar Redeploy karein.

Admin **Users** button se har user ka portfolio dekh sakta hai (badal nahi sakta), naya user bana sakta hai, kisi ka password badal sakta hai aur user delete kar sakta hai. Admin sirf `PSX_ADMIN` se banta hai, app ke andar se nahi.

`vercel.json` mein `syd1` (Sydney) is liye hai ke Turso database bhi Sydney mein hai. Private repo mein commit ka author wahi GitHub account hona chahiye jo Vercel se jura hai, warna Vercel deploy nahi karta.
