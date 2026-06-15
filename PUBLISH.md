# Publish SunWatch to GitHub

Your account: [github.com/ckambalapally123](https://github.com/ckambalapally123)

Run these commands **once** from the `sunwatch` folder in Terminal.

## 1. Create ignore file (keeps secrets & venv out of GitHub)

Create `.gitignore` with this content:

```
venv/
__pycache__/
*.pyc
sunwatch.db
sunwatch.db-*
.idea/
.DS_Store
.env
```

## 2. Reset start.sh before sharing

Edit `start.sh` — use **placeholders**, not your real IP/serial:

```bash
export PVS_HOST="192.168.1.50"
export PVS_SERIAL_LAST5="A1234"
```

Keep your real values only on your own machine (or a local copy of `start.sh` you never commit).

## 3. Initialize git and push

```bash
cd /Users/kambalapally/chinna/sunwatch

git init
git add .gitignore LICENSE README.md PUBLISH.md app.py pvs_client.py diagnose.py requirements.txt start.sh static/
git status   # confirm venv/ and sunwatch.db are NOT listed

git commit -m "$(cat <<'EOF'
SunWatch: free local monitoring for SunPower / SunStrong PVS gateways.

Dashboard, panel details, auto API detection, and setup docs.
EOF
)"
```

## 4. Create repo on GitHub and push

**Option A — GitHub website**

1. Go to [github.com/new](https://github.com/new)
2. Repository name: `sunwatch`
3. Public, **do not** add README (you already have one)
4. Create repository
5. Run:

```bash
git branch -M main
git remote add origin https://github.com/ckambalapally123/sunwatch.git
git push -u origin main
```

**Option B — GitHub CLI** (if `gh` is installed and logged in)

```bash
gh repo create sunwatch --public --source=. --remote=origin --push
```

## 5. Share with your community

Post this link:

**https://github.com/ckambalapally123/sunwatch**

Copy-paste for Facebook / Nextdoor:

> Free **SunWatch** — monitor your SunPower solar locally, no subscription.  
> Live production, home load, grid, and all panels on your WiFi.  
> Setup: https://github.com/ckambalapally123/sunwatch — follow README (about 10 min).  
> Not affiliated with SunPower/SunStrong.

## 6. Optional — add a screenshot

1. Open http://localhost:5050 with SunWatch running
2. Take a screenshot
3. Save as `docs/screenshot.png` in the repo
4. Add to README: `![Dashboard](docs/screenshot.png)`
5. `git add docs/screenshot.png README.md && git commit -m "Add dashboard screenshot" && git push`

## Troubleshooting push

| Error | Fix |
|-------|-----|
| `Authentication failed` | Use GitHub personal access token as password, or `gh auth login` |
| `remote origin already exists` | `git remote set-url origin https://github.com/ckambalapally123/sunwatch.git` |
| `venv` in git status | Check `.gitignore` exists before `git add` |
