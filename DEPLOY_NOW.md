# Deploy Rapid: Streamlit + Framer

## 1) Pune proiectul pe GitHub
1. Creeaza un repository nou (public sau privat).
2. In folderul proiectului ruleaza:
```powershell
git init
git add .
git commit -m "Initial tactical dashboard"
git branch -M main
git remote add origin <URL_REPO_GITHUB>
git push -u origin main
```

## 2) Deploy pe Streamlit Community Cloud
1. Intra pe `share.streamlit.io` si autentifica-te.
2. `Create app` / `New app`.
3. Selecteaza:
- Repository: repo-ul tau GitHub
- Branch: `main`
- Main file path: `app.py`
4. Apasa `Deploy`.
5. Dupa deploy primesti un URL public de tip:
- `https://<nume-app>.streamlit.app`

## 3) Test rapid
1. Deschide URL-ul in browser.
2. Verifica:
- harta se incarca
- sonar waterfall ruleaza
- timeline + playback speed functioneaza
- alert JSON apare in panoul de jos

## 4) Embed in Framer
1. In Framer, adauga un element `Embed`.
2. Pune URL-ul:
```text
https://<nume-app>.streamlit.app/?embed=true
```
3. Publica site-ul Framer.

## 5) Update-uri ulterioare
1. Modifici local codul.
2. Dai push in acelasi branch GitHub.
3. Streamlit Cloud redeploy automat.

