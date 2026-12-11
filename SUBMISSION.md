# Superteam Earn submission draft — Long Tail: AI Agents with Coingecko Data

> Draft only. Nothing has been registered, published, or submitted.
> Deadline: 15 Dec 2026, 23:59 UTC. Do not invent repo/demo/video URLs —
> fill them in only once they really exist.

## Title

Preflight — Solana Pre-Trade Safety Agent (CoinGecko × on-chain cross-check)

## Short description (for the listing form)

Preflight is a pre-trade safety agent for Solana tokens. Give it a token
mint and your planned trade size, and it returns a GO / CAUTION / NO-GO
verdict from 11 evidence-labelled checks: price impact vs trade size,
liquidity depth and concentration, pool age, honeypot flag, GT Score,
holder concentration, buy/sell flow, and volume churn — with CoinGecko's
mint/freeze-authority claims cross-checked directly against the live Solana
mint account. A mismatch between aggregator and chain is an automatic
NO-GO. Watchlist mode re-checks saved mints on an interval and alerts when
a verdict changes or liquidity drops. Python 3 stdlib only: clone and run,
zero installs; works keyless, better with a CoinGecko API key.

## What was built (1–15 Dec 2026 build window)

- Web UI (one page) + CLI + JSON API, Python 3 standard library only.
- Verdict engine (`preflight/core.py`): pure, unit-tested logic; every
  check labelled READ (CoinGecko endpoint), EXECUTED (Solana RPC), or
  ASSUMED (estimate with formula). Missing data = explicit `unknown`,
  verdict capped at CAUTION; no fabricated numbers.
- Watchlist agent loop with verdict-change and liquidity-drop alerts.
- Offline demo mode with a clearly labelled DEMO DATA fixture.
- 24 offline unit tests, including regression tests from live payload
  inspection (see below).

## How Coingecko API is used

Core data source for 9 of 11 checks, network `solana`:

- `GET /onchain/networks/solana/tokens/{mint}?include=top_pools` — price,
  total token reserve, 24h volume, top pools (reserve, age, buys/sells).
- `GET /onchain/networks/solana/tokens/{mint}/info` — GT Score, honeypot
  flag, authority claims, holder distribution.
- `GET /onchain/networks/solana/tokens/{mint}/top_holders` — precise
  holder rows summed into top-1 / top-10 concentration (Analyst+ key,
  pro mode; verified live 12 Dec 2026). Without it, the holder check
  falls back to the `token/info` distribution with the reason stated —
  one check, never double-scored.

Supports the hackathon Analyst key (`COINGECKO_PLAN=pro`,
`x-cg-pro-api-key`), a Demo key, and a keyless GeckoTerminal fallback so
judges can run it instantly. "Data by CoinGecko" attribution in UI, CLI,
API responses, and README.

Real-payload findings baked into the code: `token/info` uses
`'yes'/'no'/'unknown'` strings (a truthy `'unknown'` honeypot flag must
not read as flagged), and `top_pools` can contain quote-side pools with
fake-priced base tokens and absurd reserves — Preflight only trusts
base-token pools as representative and caps impact estimates by total
token reserve.

## How Solana is used

Independent ground truth via read-only JSON-RPC (no wallet, no signing):
`getAccountInfo` on the mint (live mint/freeze authority, supply,
decimals) cross-checked against CoinGecko's claims, plus
`getTokenLargestAccounts` for largest-account concentration.

## Links

- Superteam Earn profile: https://superteam.fun/earn/t/ambitious-violet-89
  (Su Santo, Indonesia)
- GitHub: https://github.com/santohel
- Proposed repo name: `preflight-solana-agent`
  (expected URL once created: https://github.com/santohel/preflight-solana-agent)
- Live app/demo: _TODO — deploy, then paste URL_
- Demo video (≤3 min): recorded locally, no face, English narration —
  `docs/preflight-demo.mp4` (2:29, 1920×1080; narration script in
  `docs/video-script.txt`). _TODO — Susanto uploads to YouTube/Loom/X,
  then paste URL here._

## Checklist — remaining work that needs Susanto

Done already: Analyst API key in Secure Vault (no Tally form needed, key
never enters repo/files/chat); 3 README images in `docs/`
(live BONK CAUTION render, demo GO render, CLI demo render — honest
renders of real verdict output, see README Screenshots note); repo audit
clean (`.env` gitignored, no secrets, tests passing).

### 1. Publish the public GitHub repo

1. On GitHub (logged in as `santohel`), create a new **public** repo named
   `preflight-solana-agent`. Do NOT initialise it with a README,
   .gitignore, or licence — it must be completely empty.
2. In a terminal inside this project folder, run exactly:

```bash
git init -b main
git add .
git status          # eyeball the list: no .env, no __pycache__
git commit -m "Preflight: Solana pre-trade safety agent (CoinGecko x on-chain cross-check)"
git remote add origin https://github.com/santohel/preflight-solana-agent.git
git push -u origin main
```

3. Open the repo page and confirm README renders with the 3 images, then
   paste the repo URL into the submit form (and optionally replace
   `<this-repo>` in the README clone line, commit, push again).

### 2. Deploy the live demo

Any Python host works (Render/Railway/Fly/your own VPS). Settings:

- Start command: `python3 -m preflight serve --host 0.0.0.0 --port $PORT`
  (check `python3 -m preflight serve --help` if your host passes the port
  differently; no build step, no dependencies to install)
- Environment variables, **typed in by Susanto himself in the hosting
  dashboard, never committed**: `COINGECKO_API_KEY` = the Analyst key,
  `COINGECKO_PLAN=pro`. Optional: `SOLANA_RPC_URL` = own RPC for higher
  rate limits.
- After deploy, open the URL, run one live check (e.g. BONK $1,000) and
  one demo check (`?demo=1&autorun=1`) to confirm both work, then paste
  the demo URL into the submit form.

### 3. Upload the demo video (≤3 min)

Done locally: `docs/preflight-demo.mp4` (2:29, 1920×1080, no face,
English narration, script in `docs/video-script.txt`). Susanto uploads
it to YouTube/Loom/X (public or unlisted, viewable by anyone with the
link), then pastes the URL into the submit form.

### 4. Submit

- [ ] Final submit on Superteam Earn before 15 Dec 2026, 23:59 UTC —
      only after Susanto approves the exact content. Fields: title,
      short description, what was built, How Coingecko API is used, How
      Solana is used (all drafted above), live demo URL, public repo URL,
      demo video URL, profile link above.

## Demo video script (3 minutes)

- **0:00–0:30 — Problem.** "Most Solana token losses are checks nobody ran
  before the swap: thin liquidity, live mint authority, honeypot, fake
  pools. Preflight runs them in seconds and shows its evidence."
- **0:30–1:15 — Live check.** Run a real mint (e.g. BONK) at $1,000 in the
  web UI. Walk the verdict and 3–4 checks; point at the source label on
  each number (READ CoinGecko endpoint / EXECUTED Solana RPC / ASSUMED
  estimate with formula).
- **1:15–1:45 — The cross-check.** Show the mint/freeze authority check:
  CoinGecko's claim vs the live mint account. "If the aggregator and the
  chain disagree, that's an automatic NO-GO. Trust the chain."
  Optionally show USDC: authority live by design → CAUTION, with the
  explanation, not a false alarm.
- **1:45–2:15 — Trade-size sensitivity.** Same token, raise trade size to
  $500,000: impact check flips to fail, verdict NO-GO. "The verdict is
  about *your* trade, not just the token."
- **2:15–2:45 — Agent mode.** CLI watchlist: add a mint, run `watch`,
  show an alert line. "It keeps checking after you walk away."
- **2:45–3:00 — Close.** Stdlib-only, clone-and-run, keyless fallback,
  Data by CoinGecko, repo/demo links on screen.
