/**
 * SMC Pro v2.1 — Market Terminal Logic
 */

// ─── Constants ───
const SYMBOLS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT'];
const TIMEFRAMES = {
  '15': '15m',
  '60': '1h',
  '240': '4h',
  'D': '1d'
};

// ─── State ───
let chart = null;
let candleSeries = null;
let volumeSeries = null;
let currentSymbol = 'BTCUSDT';
let currentInterval = '60';
let wsPrice = null;
let wsLogs = null;
let indicators = {
  obBull: [], obBear: [],
  fvgBull: [], fvgBear: [],
  bosLines: [], swingMarkers: []
};

// ─── Initialization ───
document.addEventListener('DOMContentLoaded', () => {
  initChart();
  initAssetList();
  connectWebSockets();
  loadMarketData();
  
  // TF Buttons
  document.querySelectorAll('.tf-btn').forEach(btn => {
    if (btn.dataset.tf === currentInterval) btn.classList.add('active');
    else btn.classList.remove('active');

    btn.addEventListener('click', (e) => {
      document.querySelectorAll('.tf-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      currentInterval = btn.dataset.tf;
      loadMarketData();
    });
  });
});

function initChart() {
  const chartElement = document.getElementById('chart');
  if (!chartElement) return;

  try {
    chart = LightweightCharts.createChart(chartElement, {
      layout: {
        background: { type: 'solid', color: '#03050a' },
        textColor: '#8892a4',
        fontSize: 11,
        fontFamily: "'Outfit', 'Inter', sans-serif",
      },
      grid: {
        vertLines: { color: 'rgba(255, 255, 255, 0.02)' },
        horzLines: { color: 'rgba(255, 255, 255, 0.02)' },
      },
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      rightPriceScale: { borderColor: 'rgba(255, 255, 255, 0.05)', scaleMargins: { top: 0.15, bottom: 0.15 } },
      timeScale: { borderColor: 'rgba(255, 255, 255, 0.05)', timeVisible: true, secondsVisible: false },
    });

    candleSeries = chart.addCandlestickSeries({
      upColor: '#089981', downColor: '#f23645',
      borderUpColor: '#089981', borderDownColor: '#f23645',
      wickUpColor: '#089981', wickDownColor: '#f23645',
    });

    volumeSeries = chart.addHistogramSeries({
      color: '#26a69a',
      priceFormat: { type: 'volume' },
      priceScaleId: '',
    });

    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });

    window.addEventListener('resize', () => {
      if (chart && chartElement) {
        chart.applyOptions({ width: chartElement.clientWidth, height: chartElement.clientHeight });
      }
    });
  } catch (err) {
    console.error("Chart Init Error:", err);
    addLogLine(`00:00:00 | ERROR | dashboard | Chart initialization failed: ${err.message}`);
  }
}

function initAssetList() {
  const list = document.getElementById('assetList');
  if (!list) return;

  list.innerHTML = SYMBOLS.map(sym => {
    const icon = sym.startsWith('BTC') ? '₿' : sym.startsWith('ETH') ? 'Ξ' : sym.startsWith('SOL') ? '◎' : '◈';
    return `
      <div class="asset-item ${sym === currentSymbol ? 'active' : ''}" data-symbol="${sym}" id="asset-${sym}">
        <div class="asset-meta-left">
          <span class="sym-name">${icon} ${sym.replace('USDT', '')}/USDT</span>
          <span class="sym-price" id="price-${sym}">0.00</span>
        </div>
        <div class="asset-meta-right">
          <span class="sym-change" id="change-${sym}">0.00%</span>
        </div>
      </div>
    `;
  }).join('');

  list.querySelectorAll('.asset-item').forEach(item => {
    item.addEventListener('click', () => {
      document.querySelectorAll('.asset-item').forEach(i => i.classList.remove('active'));
      item.classList.add('active');
      currentSymbol = item.dataset.symbol;
      const displayEl = document.getElementById('displaySymbol');
      if (displayEl) displayEl.innerText = currentSymbol;
      loadMarketData();
    });
  });
}

// ─── Data Loading ───
async function loadMarketData() {
  toggleLoader(true);
  try {
    // 1. Load Candles
    const resKlines = await fetch(`/api/klines/${currentSymbol}?interval=${currentInterval}`);
    const dataKlines = await resKlines.json();
    
    let activeTimes = new Set();

    if (dataKlines.data && candleSeries) {
      const formattedData = dataKlines.data.map(c => {
        activeTimes.add(c.time);
        return {
          time: c.time,
          open: c.open, high: c.high, low: c.low, close: c.close
        };
      });

      candleSeries.setData(formattedData);
      
      if (volumeSeries) {
        volumeSeries.setData(dataKlines.data.map(c => ({
          time: c.time,
          value: c.volume,
          color: c.close >= c.open ? 'rgba(8, 153, 129, 0.25)' : 'rgba(242, 54, 69, 0.25)'
        })));
      }
    }

    // 2. Load SMC Indicators
    const resSmc = await fetch(`/api/smc/${currentSymbol}?interval=${currentInterval}`);
    const dataSmc = await resSmc.json();

    if (dataSmc && candleSeries) {
      renderSMC(dataSmc, activeTimes);
      if (dataSmc.bias) updateBias(dataSmc.bias);
    }

    // 3. Update Portfolio Info
    await loadPortfolio();

  } catch (err) {
    console.error(err);
    addLogLine(`00:00:00 | ERROR | dashboard | Failed to load data for ${currentSymbol}`);
  }
  toggleLoader(false);
}

async function loadPortfolio() {
    try {
        const resBal = await fetch('/api/balance');
        const dataBal = await resBal.json();
        const balEl = document.getElementById('balanceText');
        if (balEl && dataBal && typeof dataBal.usdt !== 'undefined') {
          balEl.innerText = `$${formatNum(dataBal.usdt)}`;
        }

        const resPos = await fetch('/api/positions');
        const dataPos = await resPos.json();
        const posEl = document.getElementById('openPosCount');
        
        let activePosCount = 0;
        let totalPnl = 0;

        if (Array.isArray(dataPos)) {
          activePosCount = dataPos.length;
          dataPos.forEach(p => {
            totalPnl += parseFloat(p.unrealised_pnl || p.unrealisedPnl || 0);
          });
        }

        if (posEl) posEl.innerText = activePosCount;

        const pnlEl = document.getElementById('pnlText');
        if (pnlEl) {
          const prefix = totalPnl >= 0 ? '▲ +' : '▼ ';
          pnlEl.className = `pnl-badge ${totalPnl >= 0 ? 'pos' : 'neg'}`;
          pnlEl.innerHTML = `<span class="pnl-arrow">${totalPnl >= 0 ? '▲' : '▼'}</span> <span>$${totalPnl.toFixed(2)}</span>`;
        }
    } catch (err) {
      console.error("loadPortfolio error:", err);
    }
}

function renderSMC(smc, activeTimes) {
  if (!candleSeries) return;

  // Clear old SMC indicators from chart safely
  if (indicators.obBull) {
    indicators.obBull.forEach(l => {
      try { candleSeries.removePriceLine(l); } catch(e) {}
    });
    indicators.obBull = [];
  }
  if (indicators.obBear) {
    indicators.obBear.forEach(l => {
      try { candleSeries.removePriceLine(l); } catch(e) {}
    });
    indicators.obBear = [];
  }
  if (indicators.bosLines) {
    indicators.bosLines.forEach(l => {
      try { candleSeries.removePriceLine(l); } catch(e) {}
    });
    indicators.bosLines = [];
  }

  // 1. Draw Order Blocks (OBs) as horizontal boundaries
  if (smc.zones) {
    smc.zones.forEach(zone => {
      const isBull = zone.type === 'demand';
      const color = isBull ? 'rgba(8, 153, 129, 0.65)' : 'rgba(242, 54, 69, 0.65)';
      
      const lineTop = candleSeries.createPriceLine({
        price: zone.top,
        color: color,
        lineWidth: 1,
        lineStyle: LightweightCharts.LineStyle.Solid,
        axisLabelVisible: true,
        title: `${isBull ? 'Bullish OB' : 'Bearish OB'} (Score: ${zone.score}/5)`
      });

      const lineBottom = candleSeries.createPriceLine({
        price: zone.bottom,
        color: color,
        lineWidth: 1,
        lineStyle: LightweightCharts.LineStyle.Dashed,
        axisLabelVisible: true,
        title: ''
      });

      if (isBull) {
        indicators.obBull.push(lineTop, lineBottom);
      } else {
        indicators.obBear.push(lineTop, lineBottom);
      }
    });
  }

  // 2. Draw BOS / CHoCH lines
  if (smc.structures) {
    // Draw the 5 most recent structure breaks to prevent noise
    const recentStructs = smc.structures.slice(-5);
    recentStructs.forEach(s => {
      const isBull = s.direction === 'bull';
      const color = isBull ? 'rgba(41, 98, 255, 0.7)' : 'rgba(242, 54, 69, 0.7)';
      
      const line = candleSeries.createPriceLine({
        price: s.level,
        color: color,
        lineWidth: 1,
        lineStyle: s.type === 'CHoCH' ? LightweightCharts.LineStyle.Dotted : LightweightCharts.LineStyle.Solid,
        axisLabelVisible: true,
        title: `${s.type} ${isBull ? '▲' : '▼'}`
      });
      indicators.bosLines.push(line);
    });
  }

  // 3. Draw Swing High / Low Markers
  if (smc.swings && activeTimes) {
    const markers = smc.swings
      .filter(s => activeTimes.has(s.time))
      .map(s => ({
        time: s.time,
        position: s.type === 'high' ? 'aboveBar' : 'belowBar',
        color: s.type === 'high' ? '#f23645' : '#089981',
        shape: s.type === 'high' ? 'arrowDown' : 'arrowUp',
        text: s.type === 'high' ? 'SH' : 'SL',
        size: 1
      }));
    // Limit to latest 30 markers
    candleSeries.setMarkers(markers.slice(-30));
  }
}

function updateBias(bias) {
  const el = document.getElementById('htfBias');
  if (el) {
    el.innerText = bias.toUpperCase();
    el.className = `bias-${bias.toLowerCase()}`;
  }
}

// ─── WebSockets ───
function connectWebSockets() {
  const host = window.location.host;
  
  // Price WS
  try {
    wsPrice = new WebSocket(`ws://${host}/ws/price`);
    wsPrice.onmessage = (e) => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.type === 'prices') {
          // Update Watchlist item prices and 24h change indicators
          Object.entries(msg.data).forEach(([sym, data]) => {
            const priceEl = document.getElementById(`price-${sym}`);
            if (priceEl) priceEl.innerText = formatPrice(data.price);
            
            const changeEl = document.getElementById(`change-${sym}`);
            if (changeEl) {
              const isPos = data.change24h >= 0;
              changeEl.innerText = `${isPos ? '+' : ''}${data.change24h.toFixed(2)}%`;
              changeEl.className = `sym-change ${isPos ? 'pos' : 'neg'}`;
            }
          });

          // Update Top Header Horizontal Ticker Marquee
          const ticker = document.getElementById('priceTicker');
          if (ticker) {
            ticker.innerHTML = Object.entries(msg.data).map(([sym, data]) => {
              const isPos = data.change24h >= 0;
              const arrow = isPos ? '▲' : '▼';
              const cls = isPos ? 'pos' : 'neg';
              return `
                <div class="price-ticker-item">
                  <span class="ticker-item-name">${sym.replace('USDT', '')}</span>
                  <span class="ticker-item-price">${formatPrice(data.price)}</span>
                  <span class="ticker-item-change ${cls}">${arrow} ${data.change24h.toFixed(2)}%</span>
                </div>
              `;
            }).join('');
          }
        }
      } catch (err) {}
    };
  } catch (e) {
    console.error("Price WS initialization failed:", e);
  }

  // Log WS
  try {
    wsLogs = new WebSocket(`ws://${host}/ws/logs`);
    wsLogs.onmessage = (e) => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.type === 'log') addLogLine(msg.msg);
      } catch (err) {}
    };
  } catch (e) {
    console.error("Logs WS initialization failed:", e);
  }
}

function addLogLine(rawMsg) {
  const logContainer = document.getElementById('activityLog');
  if (!logContainer) return;

  const parts = rawMsg.split('|');
  let type = 'info';
  let msg = rawMsg;
  let time = '';

  if (parts.length >= 4) {
    time = parts[0].trim();
    type = parts[1].trim().toLowerCase();
    msg = parts.slice(3).join('|').trim();
  }

  // ─── Filter Status Logs (v2.1 UI) ───
  const lowerMsg = msg.toLowerCase();
  const statusKeywords = [
    'order', 'filled', 'closed', 'tp', 'sl', 
    'signal', 'setup', 'executing', 'placed', 
    'balance', 'summary', 'recap', 'position', 'cycle', 'rule', 'trigger'
  ];
  
  const isStatus = statusKeywords.some(kw => lowerMsg.includes(kw));
  if (!isStatus && type !== 'error' && type !== 'warning') return;

  // Enhance visual text for order triggers
  if (lowerMsg.includes('trigger') || lowerMsg.includes('execute') || lowerMsg.includes('placed')) {
    type = 'success';
  }

  const line = document.createElement('div');
  line.className = `log-line log-${type}`;
  line.innerHTML = `<span class="log-time">[${time}]</span> ${msg}`;
  logContainer.insertBefore(line, logContainer.firstChild);

  while (logContainer.children.length > 100) {
    logContainer.removeChild(logContainer.lastChild);
  }
}

// ─── Helpers ───
function formatPrice(p) {
  return parseFloat(p).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}

function formatNum(n) {
  return parseFloat(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function toggleLoader(show) {
  const loader = document.getElementById('chartLoading');
  if (loader) {
    loader.style.opacity = show ? '1' : '0';
    loader.style.pointerEvents = show ? 'auto' : 'none';
  }
}
