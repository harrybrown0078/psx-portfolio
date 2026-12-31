# Muft public link: GitHub + Vercel + Turso

GitHub par code, Turso par database, Vercel par app. Domain ki zaroorat nahi, link `kuch-naam.vercel.app` hoga.

## 1. Database (Turso)
1. https://app.turso.tech par GitHub se sign up karein. Free plan kaafi hai.
2. Naya database banayein, naam `psx-portfolio`. Region mein Mumbai mile to wo chunein.
3. Do cheezein copy karein: database ka **URL** (`libsql://...`) aur us ka **auth token** (read & write).

Token password jaisa hai: kisi ko na bhejein, GitHub par na daalein.

## 2. App (Vercel)
1. https://vercel.com > Add New > Project > GitHub se `psx-portfolio` Import karein.
2. Environment Variables mein ye teen daalein:

| Name | Value |
|---|---|
| `TURSO_DATABASE_URL` | Turso ka URL |
| `TURSO_AUTH_TOKEN` | Turso ka token |
| `PSX_INVITE` | apna khufia code, kam az kam 12 characters |

3. Deploy dabayein. Baad mein koi value badlein to Redeploy zaroori hai.

Turso ka region Mumbai na ho to `vercel.json` mein `bom1` ki jagah us ke qareeb ka Vercel region likhein.

## 3. Istemal
"Naya account" se invite code ke saath account banayein aur AKD PDFs upload karein. Kisi aur ko account dena ho to usay invite code dein. Naye account band karne hon to `PSX_INVITE` hata kar Redeploy karein.

GitHub par naya code push hote hi Vercel khud update kar deta hai. Record Turso mein rehta hai, us par asar nahi hota.
