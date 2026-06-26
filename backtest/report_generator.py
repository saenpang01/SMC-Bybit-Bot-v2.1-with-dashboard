"""
Backtest Report Generator — HTML report with charts
"""

import json
from pathlib import Path
from datetime import datetime


def generate_html_report(result, output_path: str = "logs/backtest_report.html"):
    """สร้าง HTML Report จาก BacktestResult"""

    # Prepare equity curve data
    equity_data = [
        {"x": i, "y": round(v, 2)}
        for i, v in enumerate(result.equity_curve)
    ]

    # Trade distribution
    wins = result.wins
    losses = result.losses
    eos = len([t for t in result.trades if t.exit_reason == "EOD"])

    # Entry model breakdown
    model_counts = {}
    for t in result.trades:
        model_counts[t.entry_model] = model_counts.get(t.entry_model, 0) + 1

    html = f"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="UTF-8">
<title>Backtest Report — {result.symbol}</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: 'Inter', -apple-system, sans-serif;
    background: #0a0d14;
    color: #e8eaf0;
    padding: 24px;
    font-size: 13px;
  }}
  h1 {{ font-size: 24px; font-weight: 800; color: #6c63ff; margin-bottom: 4px; }}
  h2 {{ font-size: 14px; font-weight: 700; color: #8892a4; margin-bottom: 16px; }}
  .grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin: 20px 0; }}
  .card {{
    background: #141824;
    border: 1px solid rgba(255,255,255,0.07);
    border-radius: 10px;
    padding: 16px;
  }}
  .metric {{ font-size: 10px; color: #8892a4; margin-bottom: 4px; }}
  .value {{ font-size: 22px; font-weight: 800; font-family: monospace; }}
  .green {{ color: #00d4aa; }} .red {{ color: #ff4d6d; }}
  .gold {{ color: #ffd166; }} .purple {{ color: #6c63ff; }}
  .chart-card {{ background: #141824; border: 1px solid rgba(255,255,255,0.07); border-radius: 10px; padding: 20px; margin: 12px 0; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
  th {{ background: #0f1320; padding: 8px 10px; font-size: 11px; text-align: left; color: #8892a4; }}
  td {{ padding: 7px 10px; border-bottom: 1px solid rgba(255,255,255,0.04); font-size: 11px; }}
  tr:hover td {{ background: rgba(255,255,255,0.02); }}
  .win-row {{ background: rgba(0,212,170,0.04); }}
  .loss-row {{ background: rgba(255,77,109,0.04); }}
  .badge {{ padding: 2px 8px; border-radius: 4px; font-size: 10px; font-weight: 700; }}
  .badge-win {{ background: rgba(0,212,170,0.2); color: #00d4aa; }}
  .badge-loss {{ background: rgba(255,77,109,0.2); color: #ff4d6d; }}
  .badge-eo {{ background: rgba(255,255,255,0.1); color: #8892a4; }}
</style>
</head>
<body>
  <h1>📊 Backtest Report — {result.symbol}</h1>
  <h2>{result.timeframe} | {result.period}</h2>

  <div class="grid">
    <div class="card">
      <div class="metric">Total Trades</div>
      <div class="value purple">{result.total_trades}</div>
    </div>
    <div class="card">
      <div class="metric">Win Rate</div>
      <div class="value {'green' if result.win_rate >= 50 else 'gold'}">{result.win_rate:.1f}%</div>
    </div>
    <div class="card">
      <div class="metric">Total PnL</div>
      <div class="value {'green' if result.total_pnl >= 0 else 'red'}">${result.total_pnl:.2f}</div>
    </div>
    <div class="card">
      <div class="metric">Profit Factor</div>
      <div class="value {'green' if result.profit_factor >= 1.5 else 'gold'}">{result.profit_factor:.2f}</div>
    </div>
    <div class="card">
      <div class="metric">Max Drawdown</div>
      <div class="value {'red' if result.max_drawdown_pct > 20 else 'gold'}">{result.max_drawdown_pct:.1f}%</div>
    </div>
    <div class="card">
      <div class="metric">Sharpe Ratio</div>
      <div class="value {'green' if result.sharpe_ratio >= 1 else 'gold'}">{result.sharpe_ratio:.2f}</div>
    </div>
    <div class="card">
      <div class="metric">Initial Balance</div>
      <div class="value">${result.initial_balance:,.0f}</div>
    </div>
    <div class="card">
      <div class="metric">Final Balance</div>
      <div class="value {'green' if result.final_balance >= result.initial_balance else 'red'}">${result.final_balance:,.2f}</div>
    </div>
  </div>

  <div class="chart-card">
    <h2>💹 Equity Curve</h2>
    <canvas id="equityChart" height="80"></canvas>
  </div>

  <div class="chart-card">
    <h2>📋 Trade History ({len(result.trades)} trades)</h2>
    <table>
      <thead>
        <tr>
          <th>#</th><th>Symbol</th><th>Side</th><th>Entry</th>
          <th>Exit</th><th>PnL</th><th>RR</th><th>Model</th>
          <th>Bias</th><th>Duration</th><th>Result</th>
        </tr>
      </thead>
      <tbody>
        {"".join(
            f'''<tr class="{'win-row' if t.is_win else 'loss-row'}">
              <td>{i+1}</td>
              <td>{t.symbol}</td>
              <td>{'🟢' if t.side == 'Buy' else '🔴'} {t.side}</td>
              <td>{t.entry_price:.4f}</td>
              <td>{t.exit_price:.4f}</td>
              <td class="{'green' if t.pnl >= 0 else 'red'}">${t.pnl:.2f}</td>
              <td>{t.rr_actual:.2f}</td>
              <td>{t.entry_model}</td>
              <td>{t.htf_bias}</td>
              <td>{t.duration_candles}c</td>
              <td><span class="badge {'badge-win' if t.is_win else 'badge-loss' if t.exit_reason == 'SL' else 'badge-eo'}">{t.exit_reason}</span></td>
            </tr>'''
            for i, t in enumerate(result.trades[-50:])  # Show last 50
        )}
      </tbody>
    </table>
  </div>

  <script>
    const eq = {json.dumps(equity_data)};
    new Chart(document.getElementById('equityChart'), {{
      type: 'line',
      data: {{
        labels: eq.map(d => d.x),
        datasets: [{{
          label: 'Equity',
          data: eq.map(d => d.y),
          borderColor: '#6c63ff',
          backgroundColor: 'rgba(108,99,255,0.1)',
          borderWidth: 2,
          fill: true,
          tension: 0.3,
          pointRadius: 0,
        }}]
      }},
      options: {{
        responsive: true,
        plugins: {{ legend: {{ display: false }} }},
        scales: {{
          x: {{ display: false }},
          y: {{ grid: {{ color: 'rgba(255,255,255,0.04)' }}, ticks: {{ color: '#8892a4' }} }}
        }}
      }}
    }});
  </script>
</body>
</html>"""

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

    return output_path
