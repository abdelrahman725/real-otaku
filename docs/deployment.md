# Deployment

How a local change reaches players. Same snapshot rule as every doc: overwrite outdated entries.

> Status: ✅ Agreed · 🟡 Proposed · ❓ Open · ⏸ Deferred · ❌ Rejected

**Current state:** live at [real-otaku.vercel.app](https://real-otaku.vercel.app/). Every push to `main` that passes CI goes live by itself.

```
push to main → GitHub Actions: lint, tests → pass: Vercel puts it live
             → Vercel: build                → fail: the old version stays live
```

| ID | Decision | Status |
|---|---|---|
| P1 | Public GitHub repo with one long-lived branch, `main`. | ✅ |
| P2 | CI ([`ci.yml`](../.github/workflows/ci.yml)): on every push, install the locked dependencies on a clean machine, then lint and test. Why: catches what works only on the developer's machine. The tests aren't reviewed yet, so a pass doesn't prove the app works. | ✅ |
| P4 | CD: Vercel builds every push to `main`, but puts it live only if the CI job `check` passes (Vercel project settings → Deployment Checks). Why: a broken commit never reaches players; tested with a commit that failed on purpose. Renaming the job in `ci.yml` means updating that setting. | ✅ |
| P5 | Host: Vercel, free Hobby plan (non-commercial use only). Why: wakes from idle in seconds, can't produce a bill, needs no Docker. Limits: the app runs on demand (serverless), and rollback goes back one version only. | ✅ |
| P7 | Region: Washington, D.C. (`iad1`, in [`vercel.json`](../vercel.json)). Why: a compromise for players worldwide, since the free plan allows one region. It affects only `/api`; `web/` is served by Vercel's CDN, near each player. | ✅ |
| P8 | App location: `[tool.vercel]` in [`pyproject.toml`](../pyproject.toml). Vercel also imports the app while building, to copy `web/` to the CDN, so `config.py` must find the project folder there too. | ✅ |
