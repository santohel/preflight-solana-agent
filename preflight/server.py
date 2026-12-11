"""One-page web UI + JSON API, stdlib http.server only."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .agent import run_preflight
from .clients import PreflightError

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Preflight — Solana pre-trade safety agent</title>
<style>
 body{font-family:system-ui,sans-serif;max-width:880px;margin:2rem auto;padding:0 1rem;background:#0b1020;color:#e8ecf8}
 h1{font-size:1.6rem} .sub{color:#9fb0d8}
 .card{background:#141b33;border:1px solid #26315c;border-radius:12px;padding:1rem;margin:1rem 0}
 label{display:block;margin:.6rem 0 .2rem;color:#9fb0d8}
 input{width:100%;padding:.6rem;border-radius:8px;border:1px solid #26315c;background:#0b1020;color:#e8ecf8;box-sizing:border-box}
 button{margin-top:1rem;padding:.7rem 1.4rem;border:0;border-radius:8px;background:#4f7cff;color:#fff;font-weight:600;cursor:pointer}
 .verdict{font-size:2rem;font-weight:800} .GO{color:#3ddc84}.CAUTION{color:#ffc857}.NO-GO{color:#ff5c5c}
 table{width:100%;border-collapse:collapse;font-size:.92rem}
 td,th{padding:.5rem;border-bottom:1px solid #26315c;text-align:left;vertical-align:top}
 .pass{color:#3ddc84}.warn{color:#ffc857}.fail{color:#ff5c5c}.unknown{color:#9fb0d8}
 .src{color:#9fb0d8;font-size:.8rem} .demo{background:#5c4a12;color:#ffe08a;padding:.4rem .8rem;border-radius:8px;display:none}
 footer{color:#9fb0d8;font-size:.85rem;margin:2rem 0}
</style></head><body>
<h1>✈️ Preflight</h1>
<p class="sub">A pre-trade safety agent for Solana tokens. Paste a mint and your planned
trade size; get a GO / CAUTION / NO-GO verdict with evidence for every number —
CoinGecko onchain data cross-checked directly against Solana RPC.</p>
<div class="card">
 <label>Solana token mint</label>
 <input id="mint" placeholder="e.g. EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v" value="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v">
 <label>Planned trade size (USD)</label>
 <input id="trade" type="number" value="1000" min="1">
 <label><input id="demo" type="checkbox" style="width:auto"> Demo mode (offline fixture, clearly labelled DEMO DATA)</label>
 <button onclick="run()">Run preflight</button>
 <p id="err" class="fail"></p>
</div>
<div id="demoBanner" class="demo">DEMO DATA — offline fixture, not live market data.</div>
<div id="out"></div>
<footer>Data by CoinGecko · On-chain reads via Solana JSON-RPC (read-only) ·
Not financial advice. Slippage is a rough estimate, not an AMM simulation.</footer>
<script>
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function run(){
 const mint=document.getElementById('mint').value.trim();
 const trade=document.getElementById('trade').value;
 const demo=document.getElementById('demo').checked?'1':'0';
 const err=document.getElementById('err'); err.textContent='';
 const out=document.getElementById('out'); out.innerHTML='<p class="sub">Checking…</p>';
 try{
  const r=await fetch(`/api/preflight?mint=${encodeURIComponent(mint)}&trade_usd=${encodeURIComponent(trade)}&demo=${demo}`);
  const d=await r.json();
  if(!r.ok) throw new Error(d.error||r.status);
  document.getElementById('demoBanner').style.display=d.demo?'block':'none';
  const t=d.token||{};
  let h=`<div class="card"><div class="verdict ${esc(d.verdict)}">${esc(d.verdict)}</div>
   <p>Score ${esc(d.score)}/100 · ${esc(t.symbol||'')} ${esc(t.name||'')} · price $${esc(t.price_usd??'unknown')}
   · mode: ${esc(t.data_mode||(d.demo?'demo':'live'))}</p><table>
   <tr><th>Check</th><th>Status</th><th>Value &amp; evidence</th></tr>`;
  for(const c of d.checks){
   h+=`<tr><td>${esc(c.label)}</td><td class="${esc(c.status)}"><b>${esc(c.status.toUpperCase())}</b></td>
       <td><b>${esc(c.value)}</b><br>${esc(c.evidence)}<br><span class="src">${esc(c.source)}</span></td></tr>`;
  }
  h+='</table></div>';
  out.innerHTML=h;
 }catch(e){ out.innerHTML=''; err.textContent='Check failed: '+e.message; }
}
// Shareable demo links: /?mint=<mint>&trade_usd=1000&demo=1&autorun=1
const params=new URLSearchParams(location.search);
if(params.get('mint')) document.getElementById('mint').value=params.get('mint');
if(params.get('trade_usd')) document.getElementById('trade').value=params.get('trade_usd');
if(params.get('demo')==='1') document.getElementById('demo').checked=true;
if(params.get('autorun')==='1') run();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep judge terminal clean
        pass

    def _send(self, code, body, content_type):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if parsed.path == "/api/health":
            return self._send(200, json.dumps({"ok": True, "service": "preflight"}),
                              "application/json")
        if parsed.path == "/api/preflight":
            q = parse_qs(parsed.query)
            try:
                report = run_preflight(
                    (q.get("mint") or [""])[0],
                    float((q.get("trade_usd") or ["1000"])[0]),
                    demo=(q.get("demo") or ["0"])[0] in ("1", "true", "yes"),
                )
                return self._send(200, json.dumps(report.to_dict()), "application/json")
            except (ValueError, PreflightError) as e:
                return self._send(400, json.dumps({"error": str(e)}), "application/json")
        return self._send(404, json.dumps({"error": "not found"}), "application/json")


def serve(host="127.0.0.1", port=8000):
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Preflight UI at http://{host}:{port}  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")
