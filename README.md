# PSX Portfolio

`start.bat` chalayein, app http://127.0.0.1:8766 par khulti hai (sirf isi computer par).

- `akd_pdf.py` AKD Trade Confirmation parhta hai. Har row aur PDF ka total match na ho to kuch save nahi hota.
- `portfolio.py` profit aur dividend ka hisaab. Sale hamesha sab se purani khareedari se minus hoti hai (FIFO).
- `market.py` sharespk.com ke pages se price, history aur company list. Site ka HTML badle to `parse_stock` / `parse_list` dekhein.
- `app.py` server, users, PIN, database. `web/` interface. `store.py` database (computer par SQLite, online Turso). 
- Sara record `data/portfolio.db` mein hai. Backup ke liye app band kar ke `data` folder copy karein.
- Tests: `python -m unittest discover tests`
- `build_site.py`, `web/browser.js`, `.github/workflows/site.yml`: GitHub Pages version (DEPLOY.md dekhein). `wsgi.py`: server wala version (docs/VERCEL.md), abhi istemal mein nahi.
