'use strict';
'require view';
'require rpc';
'require poll';
'require ui';

var callStatus = rpc.declare({
	object: 'nettraffic',
	method: 'status',
	expect: { '': {} }
});

var callReset = rpc.declare({
	object: 'nettraffic',
	method: 'reset',
	expect: { '': {} }
});

var THEME_KEY = 'nettraffic.theme';

var THEMES = [
	{ id: 'emerald', name: 'Emerald', rx: '#22c55e', tx: '#3b82f6', accent: '#10b981' },
	{ id: 'ocean', name: 'Ocean', rx: '#06b6d4', tx: '#6366f1', accent: '#0891b2' },
	{ id: 'sunset', name: 'Sunset', rx: '#f97316', tx: '#ec4899', accent: '#ea580c' },
	{ id: 'violet', name: 'Violet', rx: '#a855f7', tx: '#f43f5e', accent: '#8b5cf6' },
	{ id: 'neon', name: 'Neon', rx: '#84cc16', tx: '#14b8a6', accent: '#65a30d' }
];

var CSS = [
	'.nt-page { padding-bottom: 24px; --nt-rx: #22c55e; --nt-tx: #3b82f6; --nt-accent: #10b981; --nt-accent-soft: rgba(16, 185, 129, .15); }',
	'.nt-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin: 0 0 18px; }',
	'.nt-title { margin: 0; font-size: 1.55rem; line-height: 1.2; }',
	'.nt-sub { margin: 4px 0 0; color: var(--text-color-low, #777); font-size: .875rem; }',
	'.nt-actions { display: flex; align-items: center; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }',
	'.nt-btn { display: inline-flex; align-items: center; gap: 7px; padding: 7px 12px; border: 1px solid var(--border-color, #ddd); border-radius: 9px; background: var(--background-color-high, #fff); color: var(--text-color, #222); font-size: .8rem; font-weight: 600; line-height: 1.2; cursor: pointer; white-space: nowrap; }',
	'.nt-btn:hover { border-color: var(--nt-accent); }',
	'.nt-btn:disabled { opacity: .55; cursor: default; }',
	'.nt-btn-reset { color: #dc2626; }',
	'.nt-theme-dot { flex: 0 0 auto; width: 12px; height: 12px; border-radius: 50%; background: var(--nt-accent); box-shadow: 0 0 0 3px var(--nt-accent-soft); }',
	'.nt-live { display: inline-flex; align-items: center; gap: 8px; padding: 7px 12px; border: 1px solid var(--border-color, #ddd); border-radius: 999px; background: var(--background-color-high, #fff); color: var(--text-color-low, #777); font-size: .8rem; white-space: nowrap; }',
	'.nt-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--nt-accent); box-shadow: 0 0 0 4px var(--nt-accent-soft); }',
	'.nt-live.offline .nt-dot { background: #ef4444; box-shadow: 0 0 0 4px rgba(239, 68, 68, .14); }',
	'.nt-warning { display: flex; gap: 10px; align-items: flex-start; margin: 0 0 18px; padding: 12px 14px; border: 1px solid rgba(245, 158, 11, .45); border-radius: 10px; background: rgba(245, 158, 11, .10); color: var(--text-color, #222); font-size: .88rem; }',
	'.nt-warning[hidden] { display: none !important; }',
	'.nt-warning-icon { flex: 0 0 auto; font-weight: 700; color: #d97706; }',
	'.nt-grid-rate { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }',
	'.nt-grid-usage { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; margin-top: 16px; }',
	'.nt-card { position: relative; overflow: hidden; border: 1px solid var(--border-color, #ddd); border-radius: 14px; background: var(--background-color-high, #fff); color: var(--text-color, #222); box-shadow: 0 1px 2px rgba(0,0,0,.03); }',
	'.nt-rate { display: flex; gap: 16px; align-items: center; padding: 20px; }',
	'.nt-rate::before { content: ""; position: absolute; inset: 0 auto 0 0; width: 4px; background: currentColor; opacity: .85; }',
	'.nt-rate.down { color: var(--nt-rx); }',
	'.nt-rate.up { color: var(--nt-tx); }',
	'.nt-rate-icon { display: grid; place-items: center; flex: 0 0 auto; width: 52px; height: 52px; border-radius: 14px; background: currentColor; color: #fff; font-size: 1.7rem; font-weight: 700; line-height: 1; }',
	'.nt-rate-body { min-width: 0; }',
	'.nt-rate-label { color: var(--text-color-low, #777); font-size: .8rem; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; }',
	'.nt-rate-value { margin-top: 2px; color: var(--text-color, #222); font-size: clamp(1.65rem, 3.4vw, 2.35rem); font-weight: 700; font-variant-numeric: tabular-nums; line-height: 1.15; white-space: nowrap; }',
	'.nt-rate-foot { margin-top: 4px; color: var(--text-color-low, #777); font-size: .78rem; }',
	'.nt-usage { padding: 16px 18px; }',
	'.nt-usage-label { color: var(--text-color-low, #777); font-size: .78rem; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; }',
	'.nt-usage-value { margin-top: 4px; font-size: 1.45rem; font-weight: 700; font-variant-numeric: tabular-nums; }',
	'.nt-usage-split { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 8px; color: var(--text-color-low, #777); font-size: .8rem; }',
	'.nt-usage-split b { color: var(--text-color, #222); font-weight: 600; }',
	'.nt-usage-split .rx { color: var(--nt-rx); }',
	'.nt-usage-split .tx { color: var(--nt-tx); }',
	'.nt-section { margin-top: 24px; }',
	'.nt-section-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; margin-bottom: 10px; }',
	'.nt-section-head h3 { margin: 0; font-size: 1.05rem; }',
	'.nt-section-note { color: var(--text-color-low, #777); font-size: .78rem; }',
	'.nt-uplinks { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }',
	'.nt-uplink { padding: 14px 16px; border: 1px solid var(--border-color, #ddd); border-radius: 12px; background: var(--background-color-high, #fff); }',
	'.nt-uplink.active { border-color: var(--nt-accent); }',
	'.nt-uplink.down { opacity: .72; }',
	'.nt-uplink-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }',
	'.nt-uplink-name { font-family: monospace; font-size: 1.05rem; font-weight: 700; }',
	'.nt-uplink-badge { padding: 3px 8px; border-radius: 999px; background: rgba(148, 163, 184, .16); color: var(--text-color-low, #777); font-size: .64rem; font-weight: 700; letter-spacing: .06em; }',
	'.nt-uplink.active .nt-uplink-badge { background: var(--nt-accent-soft); color: var(--nt-accent); }',
	'.nt-uplink-state { display: flex; align-items: center; gap: 6px; margin-top: 6px; color: var(--text-color-low, #777); font-size: .76rem; }',
	'.nt-uplink-state .nt-led { position: static; flex: 0 0 auto; background: #9ca3af; box-shadow: none; }',
	'.nt-uplink.up .nt-uplink-state .nt-led { background: var(--nt-accent); box-shadow: 0 0 0 3px var(--nt-accent-soft); }',
	'.nt-uplink-rows { display: grid; gap: 3px; margin-top: 10px; font-size: .75rem; }',
	'.nt-uplink-rows div { display: flex; justify-content: space-between; gap: 10px; }',
	'.nt-uplink-rows span { color: var(--text-color-low, #777); }',
	'.nt-uplink-rows b { overflow: hidden; font-family: monospace; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }',
	'.nt-uplink-traffic { display: flex; gap: 14px; margin-top: 10px; padding-top: 9px; border-top: 1px dashed var(--border-color, #ddd); font-size: .85rem; }',
	'.nt-uplink-traffic .rx { color: var(--nt-rx); }',
	'.nt-uplink-traffic .tx { color: var(--nt-tx); }',
	'.nt-uplink-total { margin-top: 5px; color: var(--text-color-low, #777); font-size: .72rem; }',
	'.nt-sys { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 12px; }',
	'.nt-sys-item { padding: 12px 14px; border: 1px solid var(--border-color, #ddd); border-radius: 12px; background: var(--background-color-high, #fff); }',
	'.nt-sys-label { color: var(--text-color-low, #777); font-size: .68rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; }',
	'.nt-sys-value { margin-top: 3px; font-size: 1.2rem; font-weight: 700; font-variant-numeric: tabular-nums; }',
	'.nt-sys-sub { margin-top: 2px; overflow: hidden; color: var(--text-color-low, #777); font-size: .7rem; text-overflow: ellipsis; white-space: nowrap; }',
	'.nt-ifgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 12px; }',
	'.nt-ifcard { position: relative; min-width: 0; padding: 12px 13px 11px; border: 1px solid var(--border-color, #ddd); border-top: 3px solid var(--nt-accent); border-radius: 12px; background: var(--background-color-high, #fff); }',
	'.nt-ifcard.down { border-top-color: #9ca3af; opacity: .82; }',
	'.nt-ifcard.placeholder { border-style: dashed; border-top-color: #9ca3af; opacity: .78; }',
	'.nt-if-head { display: flex; align-items: center; gap: 7px; min-width: 0; }',
	'.nt-if-dot { flex: 0 0 auto; width: 8px; height: 8px; border-radius: 50%; background: #9ca3af; }',
	'.nt-ifcard:not(.down):not(.placeholder) .nt-if-dot { background: var(--nt-accent); box-shadow: 0 0 0 3px var(--nt-accent-soft); }',
	'.nt-if-name { font-weight: 700; font-size: .92rem; white-space: nowrap; }',
	'.nt-if-dev { overflow: hidden; color: var(--text-color-low, #777); font-family: monospace; font-size: .68rem; text-overflow: ellipsis; white-space: nowrap; }',
	'.nt-if-badges { display: flex; flex: 0 0 auto; gap: 4px; margin-left: auto; }',
	'.nt-badge { padding: 2px 6px; border-radius: 999px; background: var(--nt-accent-soft); color: var(--nt-accent); font-size: .6rem; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; }',
	'.nt-badge.wan { background: rgba(148, 163, 184, .18); color: var(--text-color-low, #777); }',
	'.nt-if-rates { display: flex; gap: 14px; margin-top: 8px; font-size: .8rem; font-variant-numeric: tabular-nums; }',
	'.nt-if-rates .rx { color: var(--nt-rx); }',
	'.nt-if-rates .tx { color: var(--nt-tx); }',
	'.nt-if-chartwrap { position: relative; margin-top: 6px; }',
	'.nt-if-chart { display: block; width: 100%; height: 82px; }',
	'.nt-if-nochart { position: absolute; inset: 0; display: grid; place-items: center; color: var(--text-color-low, #777); font-size: .68rem; pointer-events: none; }',
	'.nt-if-nochart[hidden] { display: none !important; }',
	'.nt-if-foot { display: flex; justify-content: space-between; gap: 8px; margin-top: 5px; color: var(--text-color-low, #777); font-size: .68rem; font-variant-numeric: tabular-nums; }',
	'.nt-if-foot b { color: var(--text-color, #222); font-weight: 600; }',
	'.nt-if-meta { margin-top: 3px; overflow: hidden; color: var(--text-color-low, #777); font-size: .66rem; text-overflow: ellipsis; white-space: nowrap; }',
	'.nt-ports { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }',
	'.nt-port { position: relative; display: flex; flex-direction: column; align-items: center; padding: 14px 10px 12px; border: 1px solid var(--border-color, #ddd); border-radius: 12px; background: var(--background-color-high, #fff); color: var(--text-color-low, #777); text-align: center; }',
	'.nt-port.up { border-color: var(--nt-accent); color: var(--text-color, #222); }',
	'.nt-port.down { opacity: .72; }',
	'.nt-led { position: absolute; top: 10px; right: 10px; width: 8px; height: 8px; border-radius: 50%; background: #9ca3af; }',
	'.nt-port.up .nt-led { background: var(--nt-accent); box-shadow: 0 0 0 3px var(--nt-accent-soft); }',
	'.nt-port-name { font-size: .72rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; }',
	'.nt-jack { display: block; margin: 6px 0 4px; color: #9ca3af; }',
	'.nt-port.up .nt-jack { color: var(--nt-accent); }',
	'.nt-port-speed { font-size: .82rem; font-weight: 700; }',
	'.nt-port-state { margin-top: 1px; color: var(--text-color-low, #777); font-size: .72rem; }',
	'.nt-port.up .nt-port-state { color: var(--nt-accent); }',
	'.nt-port-dev { max-width: 100%; margin-top: 4px; overflow: hidden; color: var(--text-color-low, #777); font-family: monospace; font-size: .68rem; text-overflow: ellipsis; white-space: nowrap; }',
	'.nt-chart-wrap { position: relative; padding: 10px 12px 6px; border: 1px solid var(--border-color, #ddd); border-radius: 12px; background: var(--background-color-high, #fff); }',
	'.nt-chart { display: block; width: 100%; height: 140px; }',
	'.nt-chart-empty { position: absolute; inset: 0; display: grid; place-items: center; color: var(--text-color-low, #777); font-size: .82rem; pointer-events: none; }',
	'.nt-chart-empty[hidden] { display: none !important; }',
	'.nt-chart-foot { display: flex; justify-content: space-between; gap: 12px; margin-top: 8px; color: var(--text-color-low, #777); font-size: .74rem; }',
	'.nt-legend { display: flex; gap: 12px; color: var(--text-color-low, #777); font-size: .74rem; }',
	'.nt-legend span::before { content: ""; display: inline-block; width: 8px; height: 8px; margin-right: 5px; border-radius: 50%; background: currentColor; vertical-align: 1px; }',
	'.nt-legend .rx { color: var(--nt-rx); }',
	'.nt-legend .tx { color: var(--nt-tx); }',
	'.nt-footer { margin-top: 24px; padding-top: 16px; border-top: 1px solid var(--border-color, #ddd); }',
	'.nt-footer-info { min-width: 0; color: var(--text-color-low, #777); font-size: .76rem; line-height: 1.5; }',
	'.nt-footer-info div { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }',
	'.nt-page.offline .nt-rate, .nt-page.offline .nt-usage { opacity: .6; }',
	'@media (max-width: 860px) { .nt-grid-usage { grid-template-columns: repeat(2, minmax(0, 1fr)); } .nt-grid-usage .nt-usage:last-child { grid-column: 1 / -1; } .nt-sys { grid-template-columns: repeat(3, minmax(0, 1fr)); } .nt-uplinks { grid-template-columns: repeat(2, minmax(0, 1fr)); } }',
	'@media (max-width: 640px) { .nt-head { align-items: stretch; flex-direction: column; } .nt-actions { justify-content: flex-start; } .nt-grid-rate { grid-template-columns: 1fr; } .nt-uplinks { grid-template-columns: 1fr; } .nt-ports { grid-template-columns: repeat(2, minmax(0, 1fr)); } .nt-sys { grid-template-columns: repeat(2, minmax(0, 1fr)); } .nt-rate { padding: 16px; } .nt-rate-icon { width: 44px; height: 44px; font-size: 1.4rem; } .nt-ifgrid { grid-template-columns: 1fr; } .nt-footer-info div { white-space: normal; } }'
].join('\n') + '\n' + [
	'.nt-range { display: flex; gap: 4px; flex-wrap: wrap; margin: 10px 0 8px; }',
	'.nt-range button { padding: 5px 12px; border-radius: 999px; border: 1px solid var(--border-color, #ddd); background: var(--background-color-high, #fff); color: var(--text-color, #333); font-size: .78rem; cursor: pointer; }',
	'.nt-range button.active { background: var(--nt-accent); border-color: var(--nt-accent); color: #fff; font-weight: 700; }',
	'.nt-clients { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 8px; }',
	'.nt-client { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 9px 12px; border: 1px solid var(--border-color, #ddd); border-radius: 10px; background: var(--background-color-high, #fff); min-width: 0; }',
	'.nt-client-name { font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }',
	'.nt-client-meta { color: var(--text-color-low, #777); font-size: .76rem; white-space: nowrap; }',
	'.nt-client-mac { color: var(--text-color-low, #777); font-family: monospace; font-size: .68rem; }',
	'.nt-page.noc-mode { position: fixed; inset: 0; z-index: 2000; overflow-y: auto; background: #0a0f16; color: #d7e3f0; padding: 20px 24px 44px; }',
	'.nt-page.noc-mode .nt-title { color: #eef4fb; }',
	'.nt-page.noc-mode .nt-sub, .nt-page.noc-mode .nt-section-note, .nt-page.noc-mode .nt-chart-foot, .nt-page.noc-mode .nt-legend, .nt-page.noc-mode .nt-client-meta, .nt-page.noc-mode .nt-client-mac { color: #8fa6bd; }',
	'.nt-page.noc-mode .nt-card, .nt-page.noc-mode .nt-chart-wrap, .nt-page.noc-mode .nt-client, .nt-page.noc-mode .nt-ifcard, .nt-page.noc-mode .nt-port, .nt-page.noc-mode .nt-uplink { background: #101826; border-color: #20314a; color: #d7e3f0; }',
	'.nt-page.noc-mode .nt-section h3, .nt-page.noc-mode .nt-rate-label, .nt-page.noc-mode .nt-client-name { color: #e6eef7; }',
	'.nt-page.noc-mode .nt-btn { background: #16233a; color: #d7e3f0; border-color: #2a3d5c; }',
	'.nt-page.noc-mode .nt-range button { background: #16233a; color: #d7e3f0; border-color: #2a3d5c; }',
	'.nt-page.noc-mode .nt-range button.active { background: var(--nt-accent); color: #fff; }',
	'.nt-page.noc-mode * { color: #e8f0f8 !important; background-color: transparent !important; border-color: #263b58 !important; }',
	'.nt-page.noc-mode .nt-card, .nt-page.noc-mode .nt-ifcard, .nt-page.noc-mode .nt-port, .nt-page.noc-mode .nt-uplink, .nt-page.noc-mode .nt-client, .nt-page.noc-mode .nt-sys-item { background-color: #111b2b !important; }',
	'.nt-page.noc-mode .nt-chart-wrap { background-color: #0c1421 !important; }',
	'.nt-page.noc-mode .nt-btn, .nt-page.noc-mode .nt-range button, .nt-page.noc-mode .nt-live { background-color: #182740 !important; }',
	'.nt-page.noc-mode .nt-badge, .nt-page.noc-mode .nt-uplink-badge, .nt-page.noc-mode .nt-jack { background-color: #1d2f4b !important; }',
	'.nt-page.noc-mode .nt-theme-dot, .nt-page.noc-mode .nt-dot, .nt-page.noc-mode .nt-led, .nt-page.noc-mode .nt-if-dot, .nt-page.noc-mode .nt-rate-icon { background-color: var(--nt-accent) !important; }',
	'.nt-page.noc-mode .nt-rate-icon { color: #fff !important; }',
	'.nt-page.noc-mode .nt-live.offline .nt-dot { background-color: #f87171 !important; }',
	'.nt-page.noc-mode .nt-range button.active { background-color: var(--nt-accent) !important; color: #fff !important; border-color: var(--nt-accent) !important; }',
	'.nt-page.noc-mode .nt-btn-reset { color: #ff9d9d !important; }',
	'.nt-page.noc-mode .nt-warning { background-color: rgba(245,158,11,.18) !important; border-color: rgba(245,158,11,.6) !important; }',
	'.nt-page.noc-mode .nt-warning-icon { color: #fbbf24 !important; }',
	'.nt-page.noc-mode .nt-sub, .nt-page.noc-mode .nt-section-note, .nt-page.noc-mode .nt-chart-foot, .nt-page.noc-mode .nt-legend, .nt-page.noc-mode .nt-chart-empty, .nt-page.noc-mode .nt-if-nochart, .nt-page.noc-mode .nt-client-meta, .nt-page.noc-mode .nt-client-mac, .nt-page.noc-mode .nt-port-dev, .nt-page.noc-mode .nt-port-state, .nt-page.noc-mode .nt-port-speed, .nt-page.noc-mode .nt-if-meta, .nt-page.noc-mode .nt-if-dev, .nt-page.noc-mode .nt-sys-label, .nt-page.noc-mode .nt-sys-sub, .nt-page.noc-mode .nt-rate-label, .nt-page.noc-mode .nt-rate-foot, .nt-page.noc-mode .nt-usage-label, .nt-page.noc-mode .nt-usage-split, .nt-page.noc-mode .nt-footer-info, .nt-page.noc-mode .nt-uplink-state { color: #b6cadd !important; }',
	'.nt-page.noc-mode .nt-title, .nt-page.noc-mode .nt-section h3, .nt-page.noc-mode .nt-rate-value, .nt-page.noc-mode .nt-usage-value, .nt-page.noc-mode .nt-sys-value, .nt-page.noc-mode .nt-if-name, .nt-page.noc-mode .nt-port-name, .nt-page.noc-mode .nt-uplink-name, .nt-page.noc-mode .nt-client-name { color: #f2f7fd !important; font-weight: 700 !important; }',
	'.nt-page.noc-mode .nt-legend .rx { color: var(--nt-rx) !important; }',
	'.nt-page.noc-mode .nt-legend .tx { color: var(--nt-tx) !important; }',
	'.nt-page.noc-mode .nt-port.up .nt-port-state { color: #4ade80 !important; }',
	'.nt-health { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }',
	'.nt-health-item { display: flex; align-items: center; gap: 9px; padding: 10px 12px; border: 1px solid var(--border-color, #ddd); border-radius: 10px; background: var(--background-color-high, #fff); min-width: 0; }',
	'.nt-health-dot { flex: 0 0 auto; width: 10px; height: 10px; border-radius: 50%; background: #9ca3af; }',
	'.nt-health-dot.up { background: #22c55e; }',
	'.nt-health-dot.down { background: #ef4444; }',
	'.nt-health-name { font-weight: 700; font-size: .84rem; }',
	'.nt-health-sub { color: var(--text-color-low, #777); font-size: .72rem; }',
	'.nt-alerts { display: flex; flex-direction: column; gap: 6px; margin-top: 10px; }',
	'.nt-alert { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; padding: 8px 11px; border: 1px solid var(--border-color, #ddd); border-radius: 9px; background: var(--background-color-high, #fff); font-size: .82rem; }',
	'.nt-alert-level { font-weight: 700; font-size: .7rem; text-transform: uppercase; letter-spacing: .04em; }',
	'.nt-alert.warn .nt-alert-level { color: #d97706; }',
	'.nt-alert.error .nt-alert-level { color: #dc2626; }',
	'.nt-alert.info .nt-alert-level { color: #2563eb; }',
	'.nt-alert-time { color: var(--text-color-low, #777); font-size: .74rem; white-space: nowrap; }',
	'.nt-client { flex-wrap: wrap; }',
	'.nt-page.noc-mode .nt-health-item, .nt-page.noc-mode .nt-alert { background-color: #111b2b !important; }',
	'.nt-page.noc-mode .nt-health-dot.up { background-color: #4ade80 !important; }',
	'.nt-page.noc-mode .nt-health-dot.down { background-color: #f87171 !important; }',
	'.nt-page.noc-mode .nt-alert.warn .nt-alert-level { color: #fbbf24 !important; }',
	'.nt-page.noc-mode .nt-alert.error .nt-alert-level { color: #f87171 !important; }',
	'.nt-page.noc-mode .nt-alert.info .nt-alert-level { color: #7dd3fc !important; }',
	'.nt-page.noc-mode .nt-client-traffic { color: #b6cadd !important; }',
	'.nt-page { overflow-x: hidden; }',
	'.nt-page, .nt-page * { box-sizing: border-box; min-width: 0; }',
	'.nt-uplink-rows b { white-space: normal; overflow-wrap: anywhere; }',
	'.nt-sys-sub { white-space: normal; overflow-wrap: anywhere; }',
	'.nt-if-name { white-space: normal; overflow-wrap: anywhere; }',
	'.nt-client-name { overflow-wrap: anywhere; }',
	'.nt-client-meta { white-space: normal; overflow-wrap: anywhere; }',
	'.nt-client-mac { overflow-wrap: anywhere; }',
	'.nt-health-sub { overflow-wrap: anywhere; }',
	'.nt-alert > span { overflow-wrap: anywhere; }',
	'.nt-if-foot { flex-wrap: wrap; }',
	'.nt-uplink-traffic { flex-wrap: wrap; }',
	'.nt-section-head { flex-wrap: wrap; }',
	'.nt-chart-foot { flex-wrap: wrap; }',
	'.nt-footer-info div { overflow-wrap: anywhere; }',
	'@media (max-width: 1100px) { .nt-sys { grid-template-columns: repeat(3, minmax(0, 1fr)); } }',
	'@media (max-width: 640px) { .nt-btn { white-space: normal; } .nt-live { white-space: normal; } .nt-title { font-size: 1.3rem; } .nt-page.noc-mode { padding: 12px 12px 32px; } .nt-chart { height: 110px; } }',
	'@media (max-width: 480px) { .nt-grid-usage { grid-template-columns: 1fr; } .nt-grid-usage .nt-usage:last-child { grid-column: auto; } .nt-clients { grid-template-columns: 1fr; } .nt-health { grid-template-columns: 1fr; } .nt-actions .nt-btn { flex: 1 1 auto; justify-content: center; } }',
	'@media (max-width: 360px) { .nt-sys { grid-template-columns: 1fr; } .nt-ports { grid-template-columns: 1fr; } .nt-rate { gap: 10px; padding: 14px; } .nt-rate-icon { width: 40px; height: 40px; } }'
].join('\n');

function num(v) {
	v = (typeof v === 'number') ? v : parseFloat(v);
	return isFinite(v) ? v : 0;
}

function fmtData(v) {
	v = num(v);
	var units = [ 'B', 'KB', 'MB', 'GB', 'TB' ];
	var i = 0;

	while (v >= 1024 && i < units.length - 1) {
		v /= 1024;
		i++;
	}

	var dec = (i === 0) ? 0 : (v >= 100 ? 0 : (v >= 10 ? 1 : 2));
	return v.toFixed(dec) + ' ' + units[i];
}

function fmtRate(v) {
	v = num(v) * 8;
	var units = [ 'bps', 'Kbps', 'Mbps', 'Gbps', 'Tbps' ];
	var i = 0;

	while (v >= 1000 && i < units.length - 1) {
		v /= 1000;
		i++;
	}

	var dec = (v >= 100 ? 0 : (v >= 10 ? 1 : 2));
	return v.toFixed(dec) + ' ' + units[i];
}

function fmtSpeed(mbps) {
	mbps = num(mbps);

	if (!mbps)
		return '—';

	if (mbps >= 1000)
		return (mbps / 1000).toFixed(mbps % 1000 ? 1 : 0) + ' Gbps';

	return mbps + ' Mbps';
}

function fmtTime(epoch) {
	var d = new Date(num(epoch) * 1000);

	if (!num(epoch) || isNaN(d.getTime()))
		return '—';

	function p(n) { return (n < 10 ? '0' : '') + n; }
	return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}

function fmtUptime(sec) {
	sec = num(sec);

	if (!sec)
		return '—';

	var d = Math.floor(sec / 86400);
	var h = Math.floor((sec % 86400) / 3600);
	var m = Math.floor((sec % 3600) / 60);

	if (d > 0)
		return d + 'h ' + h + 'j';
	if (h > 0)
		return h + 'j ' + m + 'm';
	return m + 'm';
}

function hexToRgba(hex, alpha) {
	hex = String(hex || '').replace('#', '');
	if (hex.length === 3)
		hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];

	var r = parseInt(hex.slice(0, 2), 16);
	var g = parseInt(hex.slice(2, 4), 16);
	var b = parseInt(hex.slice(4, 6), 16);

	if (!isFinite(r) || !isFinite(g) || !isFinite(b))
		return 'rgba(34,197,94,' + alpha + ')';

	return 'rgba(' + r + ',' + g + ',' + b + ',' + alpha + ')';
}

function themeById(id) {
	for (var i = 0; i < THEMES.length; i++) {
		if (THEMES[i].id === id)
			return THEMES[i];
	}
	return THEMES[0];
}

function loadTheme() {
	try {
		return window.localStorage.getItem(THEME_KEY) || THEMES[0].id;
	}
	catch (e) {
		return THEMES[0].id;
	}
}

function saveTheme(id) {
	try {
		window.localStorage.setItem(THEME_KEY, id);
	}
	catch (e) {
		/* private mode: theme still works for this session */
	}
}

function fmtMs(v) {
	v = num(v);
	return v > 0 ? (Math.round(v * 10) / 10) + ' ms' : '—';
}

var RANGE_KEY = 'nettraffic.range';
var NOC_KEY = 'nettraffic.noc';

function loadRange() {
	try {
		var r = window.localStorage.getItem(RANGE_KEY);
		return (r === '1h' || r === '6h' || r === '24h') ? r : 'live';
	}
	catch (e) {
		return 'live';
	}
}

function saveRange(r) {
	try { window.localStorage.setItem(RANGE_KEY, r); } catch (e) {}
}

function loadNocMode() {
	try { return window.localStorage.getItem(NOC_KEY) === '1'; } catch (e) { return false; }
}

function saveNocMode(on) {
	try { window.localStorage.setItem(NOC_KEY, on ? '1' : '0'); } catch (e) {}
}

function el(tag, attrs, children) {
	var node = E(tag, attrs || {});

	if (children != null) {
		if (!Array.isArray(children))
			children = [ children ];

		children.forEach(function(child) {
			if (child == null)
				return;
			node.appendChild((typeof child === 'string' || typeof child === 'number')
				? document.createTextNode(String(child)) : child);
		});
	}

	return node;
}

function svg(tag, attrs, children) {
	var node = document.createElementNS('http://www.w3.org/2000/svg', tag);

	Object.keys(attrs || {}).forEach(function(k) { node.setAttribute(k, attrs[k]); });

	(children || []).forEach(function(child) { node.appendChild(child); });
	return node;
}

function makeJack() {
	return svg('svg', {
		'viewBox': '0 0 64 48',
		'width': '58',
		'height': '44',
		'class': 'nt-jack',
		'aria-hidden': 'true'
	}, [
		svg('rect', { x: '5', y: '9', width: '54', height: '34', rx: '5', fill: 'none', stroke: 'currentColor', 'stroke-width': '3' }),
		svg('path', { d: 'M14 9 V3 H36 V9', fill: 'none', stroke: 'currentColor', 'stroke-width': '3', 'stroke-linejoin': 'round' }),
		svg('rect', { x: '16', y: '20', width: '32', height: '9', rx: '2', fill: 'currentColor', opacity: '.24' }),
		svg('rect', { x: '12', y: '34', width: '6', height: '4', rx: '1', fill: 'currentColor', opacity: '.45' }),
		svg('rect', { x: '22', y: '34', width: '6', height: '4', rx: '1', fill: 'currentColor', opacity: '.45' }),
		svg('rect', { x: '36', y: '34', width: '6', height: '4', rx: '1', fill: 'currentColor', opacity: '.45' }),
		svg('rect', { x: '46', y: '34', width: '6', height: '4', rx: '1', fill: 'currentColor', opacity: '.45' })
	]);
}

function portCard(port) {
	var up = port && port.up === true;

	return el('div', { 'class': 'nt-port ' + (up ? 'up' : 'down') }, [
		el('span', { 'class': 'nt-led' }),
		el('div', { 'class': 'nt-port-name' }, (port && port.label) || 'LAN'),
		makeJack(),
		el('div', { 'class': 'nt-port-speed' }, up ? fmtSpeed(port.speed) : '—'),
		el('div', { 'class': 'nt-port-state' }, up ? 'Terhubung' : 'Tidak terhubung'),
		el('div', { 'class': 'nt-port-dev' }, (port && port.device) || '')
	]);
}

function uplinkCard(u) {
	u = u || {};

	var up = u.up === true;
	var active = u.active === true;
	var speed = num(u.speed);
	var addr = String(u.address || '').split('/')[0];
	var gw = String(u.gateway || '');
	var metric = num(u.metric);
	var badge = !up ? 'OFF' : (active ? 'AKTIF' : 'CADANGAN');
	var state = up
		? 'Terhubung' + (speed ? ' • ' + fmtSpeed(speed) : '')
		: 'Tidak terhubung';

	return el('div', { 'class': 'nt-uplink ' + (up ? 'up' : 'down') + (active ? ' active' : '') }, [
		el('div', { 'class': 'nt-uplink-head' }, [
			el('span', { 'class': 'nt-uplink-name' }, u.device || '—'),
			el('span', { 'class': 'nt-uplink-badge' }, badge)
		]),
		el('div', { 'class': 'nt-uplink-state' }, [
			el('span', { 'class': 'nt-led' }),
			el('span', {}, state)
		]),
		el('div', { 'class': 'nt-uplink-rows' }, [
			el('div', {}, [ el('span', {}, 'IP'), el('b', {}, addr || '—') ]),
			el('div', {}, [ el('span', {}, 'Gateway'), el('b', {}, gw || '—') ]),
			el('div', {}, [ el('span', {}, 'Metric'), el('b', {}, (metric > 0 && metric < 9999) ? String(metric) : '—') ])
		]),
		el('div', { 'class': 'nt-uplink-traffic' }, [
			el('span', {}, [ el('span', { 'class': 'rx' }, '↓ '), el('b', {}, fmtRate(u.rx_rate)) ]),
			el('span', {}, [ el('span', { 'class': 'tx' }, '↑ '), el('b', {}, fmtRate(u.tx_rate)) ])
		]),
		el('div', { 'class': 'nt-uplink-total' }, 'Total ↓ ' + fmtData(u.rx_total) + ' • ↑ ' + fmtData(u.tx_total))
	]);
}

function sysTile(label, value, sub) {
	return el('div', { 'class': 'nt-sys-item' }, [
		el('div', { 'class': 'nt-sys-label' }, label),
		el('div', { 'class': 'nt-sys-value' }, value),
		el('div', { 'class': 'nt-sys-sub' }, sub || '')
	]);
}

function usageCard(key, title) {
	return el('div', { 'class': 'nt-card nt-usage' }, [
		el('div', { 'class': 'nt-usage-label' }, title),
		el('div', { 'class': 'nt-usage-value', 'data-k': key + 'Total' }, '0 B'),
		el('div', { 'class': 'nt-usage-split' }, [
			el('span', {}, [ el('span', { 'class': 'rx' }, '↓ '), el('b', { 'data-k': key + 'Rx' }, '0 B') ]),
			el('span', {}, [ el('span', { 'class': 'tx' }, '↑ '), el('b', { 'data-k': key + 'Tx' }, '0 B') ])
		])
	]);
}

function ifaceRank(item) {
	var dev = String((item && item.device) || '');
	var m = /^lan([0-9]+)$/.exec(dev);

	if (m)
		return num(m[1]);
	if (dev === 'br-lan')
		return 50;
	if (dev === '__usb')
		return 65;
	if (item && item.kind === 'usb')
		return 60;
	if (dev === 'wan' || dev === 'pppoe-wan' || (item && item.kind === 'wan'))
		return 70;
	return 80;
}

function createIfaceCard() {
	var root = el('div', { 'class': 'nt-ifcard' }, [
		el('div', { 'class': 'nt-if-head' }, [
			el('span', { 'class': 'nt-if-dot' }),
			el('span', { 'class': 'nt-if-name', 'data-k': 'name' }, '—'),
			el('span', { 'class': 'nt-if-dev', 'data-k': 'dev' }, ''),
			el('span', { 'class': 'nt-if-badges' }, [
				el('span', { 'class': 'nt-badge', 'data-k': 'kind' }, 'LAN')
			])
		]),
		el('div', { 'class': 'nt-if-rates' }, [
			el('span', { 'class': 'rx' }, [ '↓ ', el('b', { 'data-k': 'rx' }, '0 bps') ]),
			el('span', { 'class': 'tx' }, [ '↑ ', el('b', { 'data-k': 'tx' }, '0 bps') ])
		]),
		el('div', { 'class': 'nt-if-chartwrap' }, [
			el('canvas', { 'class': 'nt-if-chart', 'data-k': 'chart' }),
			el('div', { 'class': 'nt-if-nochart', 'data-k': 'empty' }, 'Menunggu data…')
		]),
		el('div', { 'class': 'nt-if-foot' }, [
			el('span', {}, [ 'Total ↓ ', el('b', { 'data-k': 'rxTotal' }, '0 B') ]),
			el('span', {}, [ '↑ ', el('b', { 'data-k': 'txTotal' }, '0 B') ])
		]),
		el('div', { 'class': 'nt-if-meta', 'data-k': 'meta' }, '')
	]);

	return {
		root: root,
		name: root.querySelector('[data-k="name"]'),
		dev: root.querySelector('[data-k="dev"]'),
		kind: root.querySelector('[data-k="kind"]'),
		rx: root.querySelector('[data-k="rx"]'),
		tx: root.querySelector('[data-k="tx"]'),
		rxTotal: root.querySelector('[data-k="rxTotal"]'),
		txTotal: root.querySelector('[data-k="txTotal"]'),
		chart: root.querySelector('[data-k="chart"]'),
		empty: root.querySelector('[data-k="empty"]'),
		meta: root.querySelector('[data-k="meta"]'),
		history: [],
		placeholder: false
	};
}

return view.extend({
	load: function() {
		return L.resolveDefault(callStatus(), null);
	},

	render: function(status) {
		var self = this;

		this.history = [];
		this.lastPorts = null;
		this.lastUplinks = null;
		this.ifCards = {};
		this.nodes = {};
		this.theme = themeById(loadTheme());
		this.rangeMode = loadRange();
		this.nocMode = loadNocMode();
		this.liveHistory = [];
		this.longHistory = [];
		this.qualityHistory = [];
		this.lastClients = null;
		this.lastHealth = null;
		this.rangeButtons = [];

		var root = el('div', { 'class': 'nt-page' }, [
			el('style', {}, CSS),
			el('div', { 'class': 'nt-head' }, [
				el('div', {}, [
					el('h2', { 'class': 'nt-title' }, 'Traffic Monitor'),
					el('p', { 'class': 'nt-sub' }, 'Traffic real-time LAN 1–4, br-lan, USB, dan uplink internet. Grafik tersimpan permanen.')
				]),
				el('div', { 'class': 'nt-actions' }, [
					el('button', {
						'type': 'button',
						'class': 'nt-btn',
						'data-k': 'noc',
						'title': 'Mode NOC layar penuh untuk dipajang',
						'click': L.bind(this.onNoc, this)
					}, [
						el('span', { 'data-k': 'nocText' }, 'Mode NOC')
					]),
					el('button', {
						'type': 'button',
						'class': 'nt-btn nt-btn-theme',
						'data-k': 'theme',
						'title': 'Ganti tema tampilan',
						'click': L.bind(this.onTheme, this)
					}, [
						el('span', { 'class': 'nt-theme-dot' }),
						el('span', { 'data-k': 'themeText' }, this.theme.name)
					]),
					el('button', {
						'type': 'button',
						'class': 'nt-btn nt-btn-reset',
						'data-k': 'reset',
						'click': L.bind(this.onReset, this)
					}, 'Reset data'),
					el('div', { 'class': 'nt-live', 'data-k': 'live' }, [
						el('span', { 'class': 'nt-dot' }),
						el('span', { 'data-k': 'liveText' }, 'Memuat…')
					])
				])
			]),
			el('div', { 'class': 'nt-warning', 'data-k': 'warning', hidden: 'hidden' }, [
				el('span', { 'class': 'nt-warning-icon' }, '!'),
				el('span', { 'data-k': 'warningText' }, '')
			]),
			el('div', { 'class': 'nt-grid-rate' }, [
				el('div', { 'class': 'nt-card nt-rate down' }, [
					el('div', { 'class': 'nt-rate-icon' }, '↓'),
					el('div', { 'class': 'nt-rate-body' }, [
						el('div', { 'class': 'nt-rate-label' }, 'Download'),
						el('div', { 'class': 'nt-rate-value', 'data-k': 'rxRate' }, '0 bps'),
						el('div', { 'class': 'nt-rate-foot' }, [ 'Total ', el('span', { 'data-k': 'rxTotal' }, '0 B') ])
					])
				]),
				el('div', { 'class': 'nt-card nt-rate up' }, [
					el('div', { 'class': 'nt-rate-icon' }, '↑'),
					el('div', { 'class': 'nt-rate-body' }, [
						el('div', { 'class': 'nt-rate-label' }, 'Upload'),
						el('div', { 'class': 'nt-rate-value', 'data-k': 'txRate' }, '0 bps'),
						el('div', { 'class': 'nt-rate-foot' }, [ 'Total ', el('span', { 'data-k': 'txTotal' }, '0 B') ])
					])
				])
			]),
			el('div', { 'class': 'nt-grid-usage' }, [
				usageCard('day', 'Hari ini'),
				usageCard('month', 'Bulan ini'),
				usageCard('all', 'Total')
			]),
			el('div', { 'class': 'nt-section' }, [
				el('div', { 'class': 'nt-section-head' }, [
					el('h3', {}, 'Uplink Internet'),
					el('span', { 'class': 'nt-section-note', 'data-k': 'uplinkNote' }, '—')
				]),
				el('div', { 'class': 'nt-uplinks', 'data-k': 'uplinks' })
			]),
			el('div', { 'class': 'nt-section' }, [
				el('div', { 'class': 'nt-section-head' }, [
					el('h3', {}, 'Status Port LAN'),
					el('span', { 'class': 'nt-section-note', 'data-k': 'portNote' }, '—')
				]),
				el('div', { 'class': 'nt-ports', 'data-k': 'ports' })
			]),
			el('div', { 'class': 'nt-section' }, [
				el('div', { 'class': 'nt-section-head' }, [
					el('h3', {}, 'Traffic per Interface'),
					el('span', { 'class': 'nt-section-note', 'data-k': 'ifNote' }, '—')
				]),
				el('div', { 'class': 'nt-ifgrid', 'data-k': 'ifaces' })
			]),
			el('div', { 'class': 'nt-section' }, [
				el('div', { 'class': 'nt-section-head' }, [
					el('h3', {}, 'Traffic internet berjalan'),
					el('div', { 'class': 'nt-legend' }, [
						el('span', { 'class': 'rx' }, 'Download'),
						el('span', { 'class': 'tx' }, 'Upload')
					])
				]),
				el('div', { 'class': 'nt-range', 'data-k': 'rangeRow' }, [
					el('button', { 'type': 'button', 'data-range': 'live', 'click': L.bind(this.onRange, this) }, 'Live 2 mnt'),
					el('button', { 'type': 'button', 'data-range': '1h', 'click': L.bind(this.onRange, this) }, '1 jam'),
					el('button', { 'type': 'button', 'data-range': '6h', 'click': L.bind(this.onRange, this) }, '6 jam'),
					el('button', { 'type': 'button', 'data-range': '24h', 'click': L.bind(this.onRange, this) }, '24 jam')
				]),
				el('div', { 'class': 'nt-chart-wrap' }, [
					el('canvas', { 'class': 'nt-chart', 'data-k': 'chart' }),
					el('div', { 'class': 'nt-chart-empty', 'data-k': 'chartEmpty' }, 'Menunggu data…')
				]),
				el('div', { 'class': 'nt-chart-foot' }, [
					el('span', { 'data-k': 'chartFoot' }, '2 menit terakhir • tersimpan permanen'),
					el('span', { 'data-k': 'updated' }, '—')
				])
			]),
			el('div', { 'class': 'nt-section' }, [
				el('div', { 'class': 'nt-section-head' }, [
					el('h3', {}, 'Kualitas Koneksi (ping)'),
					el('span', { 'class': 'nt-section-note', 'data-k': 'qualityNote' }, '—')
				]),
				el('div', { 'class': 'nt-chart-wrap' }, [
					el('canvas', { 'class': 'nt-chart', 'data-k': 'qualityChart' }),
					el('div', { 'class': 'nt-chart-empty', 'data-k': 'qualityEmpty' }, 'Menunggu data ping…')
				]),
				el('div', { 'class': 'nt-chart-foot' }, [
					el('span', {}, 'Ping tiap 30 detik • gateway ONT vs internet'),
					el('span', { 'data-k': 'qualityText' }, '—')
				])
			]),
			el('div', { 'class': 'nt-section' }, [
				el('div', { 'class': 'nt-section-head' }, [
					el('h3', {}, 'Client Terhubung'),
					el('span', { 'class': 'nt-section-note', 'data-k': 'clientsNote' }, '—')
				]),
				el('div', { 'class': 'nt-clients', 'data-k': 'clients' })
			]),
			el('div', { 'class': 'nt-section' }, [
				el('div', { 'class': 'nt-section-head' }, [
					el('h3', {}, 'Kesehatan Service'),
					el('span', { 'class': 'nt-section-note', 'data-k': 'healthNote' }, '—')
				]),
				el('div', { 'class': 'nt-health', 'data-k': 'health' }),
				el('div', { 'class': 'nt-alerts', 'data-k': 'alerts' })
			]),
			el('div', { 'class': 'nt-section' }, [
				el('div', { 'class': 'nt-section-head' }, [
					el('h3', {}, 'Kondisi Router'),
					el('span', { 'class': 'nt-section-note' }, 'diperbarui tiap 10 detik')
				]),
				el('div', { 'class': 'nt-sys', 'data-k': 'sys' })
			]),
			el('div', { 'class': 'nt-footer' }, [
				el('div', { 'class': 'nt-footer-info' }, [
					el('div', { 'data-k': 'wanInfo' }, 'WAN: —'),
					el('div', { 'data-k': 'saveInfo' }, 'Data dan grafik disimpan otomatis ke flash.')
				])
			])
		]);

		this.root = root;
		this.nodes.live = root.querySelector('[data-k="live"]');
		this.nodes.liveText = root.querySelector('[data-k="liveText"]');
		this.nodes.warning = root.querySelector('[data-k="warning"]');
		this.nodes.warningText = root.querySelector('[data-k="warningText"]');
		this.nodes.rxRate = root.querySelector('[data-k="rxRate"]');
		this.nodes.txRate = root.querySelector('[data-k="txRate"]');
		this.nodes.rxTotal = root.querySelector('[data-k="rxTotal"]');
		this.nodes.txTotal = root.querySelector('[data-k="txTotal"]');
		this.nodes.dayTotal = root.querySelector('[data-k="dayTotal"]');
		this.nodes.dayRx = root.querySelector('[data-k="dayRx"]');
		this.nodes.dayTx = root.querySelector('[data-k="dayTx"]');
		this.nodes.monthTotal = root.querySelector('[data-k="monthTotal"]');
		this.nodes.monthRx = root.querySelector('[data-k="monthRx"]');
		this.nodes.monthTx = root.querySelector('[data-k="monthTx"]');
		this.nodes.allTotal = root.querySelector('[data-k="allTotal"]');
		this.nodes.allRx = root.querySelector('[data-k="allRx"]');
		this.nodes.allTx = root.querySelector('[data-k="allTx"]');
		this.nodes.ports = root.querySelector('[data-k="ports"]');
		this.nodes.portNote = root.querySelector('[data-k="portNote"]');
		this.nodes.uplinks = root.querySelector('[data-k="uplinks"]');
		this.nodes.uplinkNote = root.querySelector('[data-k="uplinkNote"]');
		this.nodes.ifaces = root.querySelector('[data-k="ifaces"]');
		this.nodes.ifNote = root.querySelector('[data-k="ifNote"]');
		this.nodes.sys = root.querySelector('[data-k="sys"]');
		this.nodes.chart = root.querySelector('[data-k="chart"]');
		this.nodes.chartEmpty = root.querySelector('[data-k="chartEmpty"]');
		this.nodes.updated = root.querySelector('[data-k="updated"]');
		this.nodes.wanInfo = root.querySelector('[data-k="wanInfo"]');
		this.nodes.saveInfo = root.querySelector('[data-k="saveInfo"]');
		this.nodes.reset = root.querySelector('[data-k="reset"]');
		this.nodes.theme = root.querySelector('[data-k="theme"]');
		this.nodes.themeText = root.querySelector('[data-k="themeText"]');
		this.nodes.noc = root.querySelector('[data-k="noc"]');
		this.nodes.nocText = root.querySelector('[data-k="nocText"]');
		this.nodes.chartFoot = root.querySelector('[data-k="chartFoot"]');
		this.nodes.qualityChart = root.querySelector('[data-k="qualityChart"]');
		this.nodes.qualityEmpty = root.querySelector('[data-k="qualityEmpty"]');
		this.nodes.qualityNote = root.querySelector('[data-k="qualityNote"]');
		this.nodes.qualityText = root.querySelector('[data-k="qualityText"]');
		this.nodes.clients = root.querySelector('[data-k="clients"]');
		this.nodes.clientsNote = root.querySelector('[data-k="clientsNote"]');
		this.nodes.health = root.querySelector('[data-k="health"]');
		this.nodes.healthNote = root.querySelector('[data-k="healthNote"]');
		this.nodes.alerts = root.querySelector('[data-k="alerts"]');
		this.rangeButtons = Array.prototype.slice.call(root.querySelectorAll('[data-range]'));

		this.setTheme(this.theme.id, false);
		this.applyNoc(this.nocMode, false);
		this.setRangeUI();

		this._onResize = function() { self.redrawAll(); };
		window.addEventListener('resize', this._onResize);

		if (status && status.ok !== false) {
			this.update(status);
			this.showWarning(status);
		}
		else {
			this.update(status || {});
			this.showOffline(status && status.error);
		}

		poll.add(L.bind(this.refresh, this), 2);

		this._mountTimer = window.setTimeout(function() {
			self.redrawAll();
		}, 0);

		return root;
	},

	refresh: function() {
		var self = this;

		return callStatus().then(function(status) {
			if (!status || status.ok === false) {
				self.showOffline(status && status.error);
				return;
			}

			self.update(status);
			self.showWarning(status);
		}).catch(function(err) {
			self.showOffline(err && err.message ? err.message : String(err));
		});
	},

	update: function(status) {
		var self = this;
		var s = status || {};
		var ports = Array.isArray(s.ports) ? s.ports : [];
		var dayRx = num(s.day_rx), dayTx = num(s.day_tx);
		var monthRx = num(s.month_rx), monthTx = num(s.month_tx);
		var allRx = num(s.rx_total), allTx = num(s.tx_total);

		this.nodes.rxRate.textContent = fmtRate(s.rx_rate);
		this.nodes.txRate.textContent = fmtRate(s.tx_rate);
		this.nodes.rxTotal.textContent = fmtData(allRx);
		this.nodes.txTotal.textContent = fmtData(allTx);

		this.nodes.dayTotal.textContent = fmtData(dayRx + dayTx);
		this.nodes.dayRx.textContent = fmtData(dayRx);
		this.nodes.dayTx.textContent = fmtData(dayTx);

		this.nodes.monthTotal.textContent = fmtData(monthRx + monthTx);
		this.nodes.monthRx.textContent = fmtData(monthRx);
		this.nodes.monthTx.textContent = fmtData(monthTx);

		this.nodes.allTotal.textContent = fmtData(allRx + allTx);
		this.nodes.allRx.textContent = fmtData(allRx);
		this.nodes.allTx.textContent = fmtData(allTx);

		var upCount = ports.filter(function(p) { return p && p.up === true; }).length;
		this.nodes.portNote.textContent = ports.length
			? upCount + '/' + ports.length + ' port terhubung'
			: 'Port LAN tidak terdeteksi';

		var sig = JSON.stringify(ports);
		if (sig !== this.lastPorts) {
			this.lastPorts = sig;
			while (this.nodes.ports.firstChild)
				this.nodes.ports.removeChild(this.nodes.ports.firstChild);
			if (ports.length) {
				ports.forEach(function(p) { self.nodes.ports.appendChild(portCard(p)); }, this);
			}
			else {
				this.nodes.ports.appendChild(el('div', { 'class': 'nt-section-note' }, 'Tidak ada port LAN yang bisa dibaca.'));
			}
		}

		var uplinks = Array.isArray(s.uplinks) ? s.uplinks : [];
		if (!uplinks.length && Array.isArray(s.interfaces)) {
			uplinks = s.interfaces.map(function(dev) {
				return { device: dev, up: true };
			});
		}

		var upSig = JSON.stringify(uplinks);
		if (upSig !== this.lastUplinks) {
			this.lastUplinks = upSig;
			while (this.nodes.uplinks.firstChild)
				this.nodes.uplinks.removeChild(this.nodes.uplinks.firstChild);
			if (uplinks.length) {
				uplinks.forEach(function(u) { self.nodes.uplinks.appendChild(uplinkCard(u)); });
			}
			else {
				this.nodes.uplinks.appendChild(el('div', { 'class': 'nt-section-note' }, 'Uplink internet tidak terdeteksi.'));
			}
		}

		var activeNames = uplinks.filter(function(u) {
			return u && u.active === true;
		}).map(function(u) {
			return u.device;
		});

		this.nodes.uplinkNote.textContent = uplinks.length
			? uplinks.length + ' uplink • aktif: ' + (activeNames.join(', ') || '—')
			: '—';

		this.updateIfaces(s);

		this.nodes.updated.textContent = num(s.time) ? 'Diperbarui ' + fmtTime(s.time) : '—';
		this.nodes.wanInfo.textContent = (Array.isArray(s.interfaces) && s.interfaces.length)
			? 'Uplink: ' + s.interfaces.join(', ')
			: 'Uplink: tidak terdeteksi';
		this.nodes.saveInfo.textContent = num(s.saved_at)
			? 'Tersimpan ' + fmtTime(s.saved_at) + ' • otomatis tiap ' + num(s.save_interval || 60) + ' detik.'
			: 'Data dan grafik disimpan otomatis tiap ' + num(s.save_interval || 60) + ' detik.';

		this.nodes.live.classList.remove('offline');
		this.nodes.liveText.textContent = 'Monitor aktif';
		this.root.classList.remove('offline');

		this.liveHistory = Array.isArray(s.history) ? s.history : [];
		this.longHistory = Array.isArray(s.long_history) ? s.long_history : [];
		this.history = this.liveHistory;
		this.drawGraph();

		var sys = s.system || {};
		var load = Array.isArray(sys.load) ? sys.load : [ 0, 0, 0 ];
		var memTotal = num(sys.mem_total_kb);
		var memUsed = num(sys.mem_used_kb);
		var flashTotal = num(sys.flash_total_kb);
		var flashUsed = num(sys.flash_used_kb);
		var temp = sys.temp_c;
		var wifiAvailable = sys.wifi_available === true;

		while (this.nodes.sys.firstChild)
			this.nodes.sys.removeChild(this.nodes.sys.firstChild);

		[
			sysTile('CPU load', num(load[0]).toFixed(2), '1 menit'),
			sysTile('RAM', memTotal ? num(sys.mem_percent) + '%' : '—',
				memTotal ? fmtData(memUsed * 1024) + ' / ' + fmtData(memTotal * 1024) : '—'),
			sysTile('Koneksi aktif', num(sys.conntrack_max) ? String(num(sys.conntrack)) : '—', num(sys.conntrack_max) ? ('dari maks ' + num(sys.conntrack_max)) : 'conntrack'),
			sysTile('Suhu', (temp == null) ? '—' : num(temp).toFixed(1) + ' °C', 'CPU'),
			sysTile('Flash', flashTotal ? num(sys.flash_percent) + '%' : '—',
				flashTotal ? fmtData(flashUsed * 1024) + ' / ' + fmtData(flashTotal * 1024) : '—'),
			sysTile('Client WiFi', wifiAvailable ? String(num(sys.wifi_clients)) : '—',
				wifiAvailable ? 'terhubung' : 'tidak tersedia'),
			sysTile('Uptime', fmtUptime(s.uptime), 'sejak boot')
		].forEach(function(tile) {
			self.nodes.sys.appendChild(tile);
		});

		this.updateQuality(s);
		this.updateClients(s);
		this.updateHealth(s);
	},

	updateIfaces: function(status) {
		var self = this;
		var ifaces = Array.isArray(status.ifaces) ? status.ifaces.slice() : null;

		if (!ifaces) {
			ifaces = [];
			var seen = {};

			(Array.isArray(status.ports) ? status.ports : []).forEach(function(p) {
				if (!p || !p.device || seen[p.device])
					return;
				seen[p.device] = true;
				ifaces.push({
					device: p.device, label: p.label, kind: 'lan', up: p.up === true,
					speed: p.speed, duplex: p.duplex,
					rx_rate: 0, tx_rate: 0, rx_total: 0, tx_total: 0, history: []
				});
			});

			(Array.isArray(status.uplinks) ? status.uplinks : []).forEach(function(u) {
				if (!u || !u.device || seen[u.device])
					return;
				seen[u.device] = true;
				ifaces.push({
					device: u.device, label: u.device, kind: 'wan', wan: true, up: u.up === true,
					speed: u.speed, duplex: u.duplex,
					rx_rate: u.rx_rate, tx_rate: u.tx_rate,
					rx_total: u.rx_total, tx_total: u.tx_total, history: []
				});
			});
		}

		ifaces = ifaces.filter(function(item) { return item && item.device; });

		var usbFound = status.usb_found === true || ifaces.some(function(i) {
			return i.kind === 'usb' || /^(usb|wwan|rndis)/.test(String(i.device || ''));
		});

		if (!usbFound) {
			ifaces.push({
				device: '__usb', label: 'USB', kind: 'usb', placeholder: true,
				up: false, rx_rate: 0, tx_rate: 0, rx_total: 0, tx_total: 0, history: []
			});
		}

		ifaces.sort(function(a, b) { return ifaceRank(a) - ifaceRank(b); });

		var keep = {};

		ifaces.forEach(function(item) {
			var key = item.device;
			keep[key] = true;

			var card = self.ifCards[key];
			if (!card) {
				card = createIfaceCard();
				self.ifCards[key] = card;
				self.nodes.ifaces.appendChild(card.root);
			}

			card.history = item.placeholder ? [] : (Array.isArray(item.history) ? item.history : []);
			card.placeholder = item.placeholder === true;
			self.updateIfaceCard(card, item);
		});

		Object.keys(this.ifCards).forEach(function(key) {
			if (keep[key])
				return;
			var card = self.ifCards[key];
			if (card.root.parentNode)
				card.root.parentNode.removeChild(card.root);
			delete self.ifCards[key];
		});

		ifaces.forEach(function(item) {
			var card = self.ifCards[item.device];
			if (card && self.nodes.ifaces.lastChild !== card.root)
				self.nodes.ifaces.appendChild(card.root);
		});

		var real = ifaces.filter(function(i) { return !i.placeholder; });
		var up = real.filter(function(i) { return i.up === true; }).length;

		this.nodes.ifNote.textContent = real.length
			? up + '/' + real.length + ' interface terhubung'
			: '—';
	},

	updateIfaceCard: function(card, item) {
		var up = item.up === true;
		var placeholder = item.placeholder === true;
		var kind = String(item.kind || 'lan').toUpperCase();

		card.root.classList.toggle('down', !up && !placeholder);
		card.root.classList.toggle('placeholder', placeholder);

		card.name.textContent = item.label || item.device || '—';
		card.dev.textContent = placeholder ? '' : (item.device || '');

		if (item.wan === true && kind !== 'WAN')
			kind += ' • WAN';
		card.kind.textContent = kind;
		card.kind.classList.toggle('wan', item.wan === true);

		card.rx.textContent = placeholder ? '—' : fmtRate(item.rx_rate);
		card.tx.textContent = placeholder ? '—' : fmtRate(item.tx_rate);
		card.rxTotal.textContent = placeholder ? '—' : fmtData(item.rx_total);
		card.txTotal.textContent = placeholder ? '—' : fmtData(item.tx_total);

		if (placeholder) {
			card.meta.textContent = 'Port USB tidak terdeteksi';
			card.empty.textContent = 'Belum ada perangkat USB';
			card.empty.hidden = false;
		}
		else {
			var parts = [];

			if (num(item.speed))
				parts.push(fmtSpeed(item.speed));
			if (item.duplex)
				parts.push(item.duplex);
			parts.push(up ? 'Terhubung' : 'Tidak terhubung');

			card.meta.textContent = parts.join(' • ');
			card.empty.textContent = 'Menunggu data…';
			card.empty.hidden = card.history.length >= 2;
		}

		this.drawSeries(card.chart, card.history, { height: 82, compact: true });
	},

	setTheme: function(id, redraw) {
		var theme = themeById(id);

		this.theme = theme;

		if (this.root) {
			this.root.style.setProperty('--nt-rx', theme.rx);
			this.root.style.setProperty('--nt-tx', theme.tx);
			this.root.style.setProperty('--nt-accent', theme.accent);
			this.root.style.setProperty('--nt-accent-soft', hexToRgba(theme.accent, .15));
		}

		if (this.nodes.themeText)
			this.nodes.themeText.textContent = theme.name;
		if (this.nodes.theme)
			this.nodes.theme.setAttribute('title', 'Tema: ' + theme.name + ' (klik untuk ganti)');

		if (redraw)
			this.redrawAll();
	},

	onTheme: function() {
		if (!this.theme)
			this.theme = THEMES[0];

		var idx = THEMES.indexOf(this.theme);
		if (idx < 0)
			idx = 0;

		var next = THEMES[(idx + 1) % THEMES.length];

		this.setTheme(next.id, true);
		saveTheme(next.id);
	},

	redrawAll: function() {
		var self = this;

		this.drawGraph();
		if (this.nodes.qualityChart)
			this.drawSeries(this.nodes.qualityChart, Array.isArray(this.qualityHistory) ? this.qualityHistory : [], { height: 110 });

		Object.keys(this.ifCards).forEach(function(key) {
			var card = self.ifCards[key];
			self.drawSeries(card.chart, card.history, { height: 82, compact: true });
		});
	},

	updateQuality: function(s) {
		if (!this.nodes.qualityChart)
			return;

		var q = (s && s.quality) || {};
		var hist = Array.isArray(q.history) ? q.history : [];

		this.qualityHistory = hist;
		this.drawSeries(this.nodes.qualityChart, hist, { height: 110 });

		if (this.nodes.qualityEmpty)
			this.nodes.qualityEmpty.hidden = hist.length >= 2;

		if (this.nodes.qualityNote)
			this.nodes.qualityNote.textContent = num(q.updated) ? ('diperbarui ' + fmtTime(q.updated)) : '—';

		if (this.nodes.qualityText) {
			var gwTxt = num(q.gw_loss) >= 100 ? 'timeout' : fmtMs(q.gw_avg);
			var inTxt = num(q.inet_loss) >= 100 ? 'timeout' : fmtMs(q.inet_avg);
			this.nodes.qualityText.textContent = 'ONT/gateway ' + gwTxt + ' • loss ' + num(q.gw_loss) + '%   |   Internet ' + inTxt + ' • loss ' + num(q.inet_loss) + '%';
		}
	},

	updateClients: function(s) {
		var self = this;

		if (!this.nodes.clients)
			return;

		var clients = (s && Array.isArray(s.clients)) ? s.clients : [];
		var sig = JSON.stringify(clients);

		if (sig === this.lastClients)
			return;

		this.lastClients = sig;

		while (this.nodes.clients.firstChild)
			this.nodes.clients.removeChild(this.nodes.clients.firstChild);

		var voucherCount = clients.filter(function(c) { return c && (c.zone === 'voucher' || /^10\.50\./.test(String(c.ip || ''))); }).length;

		if (this.nodes.clientsNote)
			this.nodes.clientsNote.textContent = clients.length ? (clients.length + ' client DHCP aktif' + (voucherCount ? ' • ' + voucherCount + ' voucher' : '')) : '—';

		if (!clients.length) {
			this.nodes.clients.appendChild(el('div', { 'class': 'nt-section-note' }, 'Tidak ada client DHCP aktif.'));
			return;
		}

		var sortedClients = clients.slice().sort(function(a, b) { return ((num(b.bytes_down) + num(b.bytes_up)) - (num(a.bytes_down) + num(a.bytes_up))); });

		sortedClients.slice(0, 16).forEach(function(c) {
			var name = (c && c.hostname && c.hostname !== '-') ? c.hostname : ((c && c.mac) || '—');
			var zoneRaw = (c && c.zone) ? String(c.zone) : (/^10\.50\./.test(String((c && c.ip) || '')) ? 'voucher' : 'lan');
			var zone = zoneRaw === 'voucher' ? 'Voucher' : 'LAN';
			var trafficTxt = '';
			if (c && (num(c.bytes_down) > 0 || num(c.bytes_up) > 0))
				trafficTxt = '▼ ' + fmtData(c.bytes_down) + ' • ▲ ' + fmtData(c.bytes_up);
			var sessionTxt = (c && num(c.session_sec) > 0) ? fmtUptime(c.session_sec) : '';

			self.nodes.clients.appendChild(el('div', { 'class': 'nt-client' }, [
				el('span', { 'class': 'nt-client-name' }, name),
				el('span', { 'class': 'nt-client-meta' }, ((c && c.ip) || '—') + ' • ' + zone + (trafficTxt ? ' • ' + trafficTxt : '') + (sessionTxt ? ' • ' + sessionTxt : '') + ((c && c.state) ? ' • ' + c.state : '')),
				el('span', { 'class': 'nt-client-mac' }, (c && c.mac) || '')
			]));
		});
	},

	onRange: function(ev) {
		var btn = (ev && ev.currentTarget) || (ev && ev.target);

		if (!btn || !btn.getAttribute)
			return;

		this.rangeMode = btn.getAttribute('data-range') || 'live';
		saveRange(this.rangeMode);
		this.setRangeUI();
		this.drawGraph();
	},

	setRangeUI: function() {
		if (!this.rangeButtons)
			return;

		for (var i = 0; i < this.rangeButtons.length; i++) {
			var b = this.rangeButtons[i];
			var active = (b.getAttribute('data-range') || 'live') === (this.rangeMode || 'live');
			if (b.classList)
				b.classList.toggle('active', active);
		}
	},

	applyNoc: function(on, redraw) {
		this.nocMode = !!on;

		if (this.root)
			this.root.classList.toggle('noc-mode', this.nocMode);

		if (this.nodes.nocText)
			this.nodes.nocText.textContent = this.nocMode ? 'Keluar NOC' : 'Mode NOC';

		if (this.nodes.noc)
			this.nodes.noc.setAttribute('title', this.nocMode ? 'Keluar mode NOC (layar penuh)' : 'Mode NOC layar penuh untuk dipajang');

		if (redraw !== false) {
			var self = this;
			window.setTimeout(function() { self.redrawAll(); }, 30);
		}
	},

	onNoc: function() {
		this.applyNoc(!this.nocMode, true);
		saveNocMode(this.nocMode);
	},

	updateHealth: function(s) {
		var self = this;

		if (!this.nodes.health || !this.nodes.alerts)
			return;

		var h = (s && s.health) || null;
		var alerts = (s && Array.isArray(s.alerts)) ? s.alerts : [];
		var sig = JSON.stringify({ h: h, a: alerts });

		if (sig === this.lastHealth)
			return;

		this.lastHealth = sig;

		while (this.nodes.health.firstChild)
			this.nodes.health.removeChild(this.nodes.health.firstChild);

		while (this.nodes.alerts.firstChild)
			this.nodes.alerts.removeChild(this.nodes.alerts.firstChild);

		if (this.nodes.healthNote)
			this.nodes.healthNote.textContent = h ? ('diperbarui ' + fmtTime(h.updated)) : '—';

		function svc(name, obj, sub) {
			return { name: name, up: obj ? (obj.running === true) : null, sub: sub || '' };
		}

		var items = [
			svc('SmartDNS', h && h.smartdns, (h && h.smartdns && h.smartdns.pid) ? ('pid ' + h.smartdns.pid) : ''),
			svc('DNS (dnsmasq)', h && h.dnsmasq, (h && h.dnsmasq && h.dnsmasq.pid) ? ('pid ' + h.dnsmasq.pid) : ''),
			svc('Probe DNS', h ? { running: h.dns_ok === true } : null, (h && h.dns_ok) ? 'responsif' : 'gagal'),
			svc('BotCuan', h && h.botcuan),
			svc('OpenAI Bot', h && h.openai_bot),
			svc('Voucher Bot', h && h.voucher_bot),
			svc('Voucher Web', h && h.voucher_web),
			svc('MWAN3 WAN1', h && h.mwan3_wan1, (h && h.mwan3_wan1 && h.mwan3_wan1.running) ? 'online' : 'offline')
		];

		items.forEach(function(it) {
			var dotCls = 'nt-health-dot' + (it.up === true ? ' up' : (it.up === false ? ' down' : ''));
			var subTxt = (it.up === true ? 'Aktif' : (it.up === false ? 'Down' : '—')) + (it.sub ? ' • ' + it.sub : '');

			self.nodes.health.appendChild(el('div', { 'class': 'nt-health-item' }, [
				el('span', { 'class': dotCls }),
				el('div', {}, [
					el('div', { 'class': 'nt-health-name' }, it.name),
					el('div', { 'class': 'nt-health-sub' }, subTxt)
				])
			]));
		});

		if (!alerts.length) {
			this.nodes.alerts.appendChild(el('div', { 'class': 'nt-section-note' }, 'Tidak ada insiden tercatat.'));
			return;
		}

		alerts.slice(-8).reverse().forEach(function(a) {
			var lvl = (a && (a.level === 'warn' || a.level === 'error' || a.level === 'info')) ? a.level : 'info';
			var txt = a ? ((a.source ? a.source + ': ' : '') + (a.message || '')) : '';

			self.nodes.alerts.appendChild(el('div', { 'class': 'nt-alert ' + lvl }, [
				el('span', { 'class': 'nt-alert-level' }, lvl),
				el('span', { 'class': 'nt-alert-time' }, a ? fmtTime(a.ts) : '—'),
				el('span', {}, txt)
			]));
		});
	},

	showWarning: function(status) {
		var msgs = [];

		if (status && status.wan_detected === false)
			msgs.push('Interface WAN belum terdeteksi. Pastikan internet aktif, atau isi option interfaces di /etc/config/nettraffic.');

		if (status && status.system) {
			var sys = status.system;

			if (num(sys.mem_percent) >= 90)
				msgs.push('RAM router kritis (' + num(sys.mem_percent) + '% terpakai).');

			if (num(sys.flash_percent) >= 90)
				msgs.push('Flash/overlay hampir penuh (' + num(sys.flash_percent) + '%).');

			if (num(sys.conntrack_max) > 0 && num(sys.conntrack) * 100 >= num(sys.conntrack_max) * 85)
				msgs.push('Koneksi aktif mendekati batas (' + num(sys.conntrack) + '/' + num(sys.conntrack_max) + ').');

			if (Array.isArray(sys.load) && num(sys.load[0]) >= 3)
				msgs.push('Load CPU tinggi (' + num(sys.load[0]).toFixed(2) + ').');
		}

		if (status && status.quality && num(status.quality.inet_loss) >= 50)
			msgs.push('Koneksi internet bermasalah: loss ' + num(status.quality.inet_loss) + '% ke ' + String(status.quality.target || '1.1.1.1') + '.');

		var msg = msgs.join(' ');

		this.nodes.warning.hidden = !msg;
		this.nodes.warningText.textContent = msg;
	},

	showOffline: function(error) {
		this.nodes.live.classList.add('offline');
		this.nodes.liveText.textContent = 'Monitor tidak aktif';
		this.root.classList.add('offline');
		this.nodes.warning.hidden = false;
		this.nodes.warningText.textContent = error
			? 'Monitor tidak aktif: ' + error
			: 'Monitor tidak aktif. Jalankan /etc/init.d/nettraffic start.';
	},

	drawGraph: function() {
		var canvas = this.nodes.chart;
		if (!canvas)
			return;

		var history = [];
		var foot = '';

		if (this.rangeMode && this.rangeMode !== 'live') {
			var secs = (this.rangeMode === '24h') ? 86400 : (this.rangeMode === '6h' ? 21600 : 3600);
			var cutoff = (Date.now() / 1000) - secs;
			var src = Array.isArray(this.longHistory) ? this.longHistory : [];
			var pts = [];

			for (var i = 0; i < src.length; i++) {
				var p = src[i];
				if (p && num(p[0]) >= cutoff)
					pts.push([ num(p[1]), num(p[2]) ]);
			}

			var step = Math.max(1, Math.ceil(pts.length / 600));

			for (var j = 0; j < pts.length; j += step)
				history.push(pts[j]);

			if (pts.length && (history.length < 1 || history[history.length - 1] !== pts[pts.length - 1]))
				history.push(pts[pts.length - 1]);

			foot = (this.rangeMode === '24h' ? '24 jam' : (this.rangeMode === '6h' ? '6 jam' : '1 jam')) + ' terakhir • sampel 60 detik';
		}
		else {
			history = (Array.isArray(this.liveHistory) && this.liveHistory.length) ? this.liveHistory : (Array.isArray(this.history) ? this.history : []);
			foot = '2 menit terakhir • tersimpan permanen';
		}

		this.drawSeries(canvas, history, { height: 140 });

		if (this.nodes.chartEmpty)
			this.nodes.chartEmpty.hidden = history.length >= 2;

		if (this.nodes.chartFoot)
			this.nodes.chartFoot.textContent = foot;
	},

	drawSeries: function(canvas, history, opts) {
		if (!canvas)
			return;

		opts = opts || {};
		history = Array.isArray(history) ? history : [];

		var theme = this.theme || THEMES[0];
		var cssW = canvas.clientWidth || (canvas.parentNode && canvas.parentNode.clientWidth) || opts.width || 240;
		var cssH = canvas.clientHeight || opts.height || 140;

		if (cssW < 2)
			cssW = opts.width || 240;
		if (cssH < 2)
			cssH = opts.height || 140;

		var dpr = window.devicePixelRatio || 1;

		canvas.width = Math.max(1, Math.round(cssW * dpr));
		canvas.height = Math.max(1, Math.round(cssH * dpr));

		var ctx = canvas.getContext('2d');
		if (!ctx)
			return;

		ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
		ctx.clearRect(0, 0, cssW, cssH);

		var padX = 8;
		var padTop = opts.compact ? 6 : 8;
		var padBottom = opts.compact ? 4 : 6;
		var w = Math.max(1, cssW - padX * 2);
		var h = Math.max(1, cssH - padTop - padBottom);

		if (history.length < 2) {
			ctx.strokeStyle = 'rgba(128,128,128,.28)';
			ctx.lineWidth = 1;
			ctx.beginPath();
			ctx.moveTo(padX, cssH - padBottom);
			ctx.lineTo(cssW - padX, cssH - padBottom);
			ctx.stroke();
			return;
		}

		var max = 1;
		history.forEach(function(pair) {
			max = Math.max(max, num(pair && pair[0]), num(pair && pair[1]));
		});

		ctx.strokeStyle = 'rgba(128,128,128,.16)';
		ctx.lineWidth = 1;
		for (var g = 0; g <= 4; g++) {
			var gy = padTop + (h * g / 4);
			ctx.beginPath();
			ctx.moveTo(padX, gy);
			ctx.lineTo(cssW - padX, gy);
			ctx.stroke();
		}

		function point(i, value) {
			var x = padX + (history.length === 1 ? 0 : (w * i / (history.length - 1)));
			var y = padTop + (h * (1 - value / max));
			return [ x, y ];
		}

		var grad = ctx.createLinearGradient(0, padTop, 0, padTop + h);
		grad.addColorStop(0, hexToRgba(theme.rx, .26));
		grad.addColorStop(1, hexToRgba(theme.rx, 0));
		ctx.beginPath();
		ctx.moveTo(padX, padTop + h);
		history.forEach(function(pair, i) {
			var pt = point(i, num(pair && pair[0]));
			ctx.lineTo(pt[0], pt[1]);
		});
		ctx.lineTo(padX + w, padTop + h);
		ctx.closePath();
		ctx.fillStyle = grad;
		ctx.fill();

		function line(index, color) {
			ctx.beginPath();
			history.forEach(function(pair, i) {
				var pt = point(i, num(pair && pair[index]));
				if (i === 0) ctx.moveTo(pt[0], pt[1]);
				else ctx.lineTo(pt[0], pt[1]);
			});
			ctx.strokeStyle = color;
			ctx.lineWidth = opts.compact ? 1.6 : 2;
			ctx.lineJoin = 'round';
			ctx.lineCap = 'round';
			ctx.stroke();
		}

		line(0, theme.rx);
		line(1, theme.tx);

		[ 0, 1 ].forEach(function(index) {
			var pt = point(history.length - 1, num(history[history.length - 1] && history[history.length - 1][index]));
			ctx.beginPath();
			ctx.arc(pt[0], pt[1], opts.compact ? 2 : 2.5, 0, Math.PI * 2);
			ctx.fillStyle = index === 0 ? theme.rx : theme.tx;
			ctx.fill();
		});

		if (!opts.compact) {
			ctx.fillStyle = this.nocMode ? 'rgba(190,210,230,.95)' : 'rgba(128,128,128,.9)';
			ctx.font = '11px sans-serif';
			ctx.textAlign = 'right';
			ctx.fillText(fmtRate(max), cssW - padX, 12);
		}
	},

	onReset: function() {
		var self = this;

		if (!window.confirm('Reset data pemakaian dan semua grafik interface? Tindakan ini tidak bisa dibatalkan.'))
			return;

		this.nodes.reset.disabled = true;

		return callReset().then(function(res) {
			if (!res || res.ok === false) {
				ui.addNotification(null, el('p', {}, (res && res.error) || 'Gagal mereset data.'), 'danger');
				return;
			}

			ui.addNotification(null, el('p', {}, 'Data pemakaian dan grafik berhasil direset.'), 'info');

			return new Promise(function(resolve) {
				window.setTimeout(resolve, 1200);
			}).then(function() {
				return self.refresh();
			});
		}).catch(function(err) {
			ui.addNotification(null, el('p', {}, 'Gagal mereset: ' + (err && err.message ? err.message : err)), 'danger');
		}).then(function() {
			self.nodes.reset.disabled = false;
		});
	},

	remove: function() {
		if (this._onResize)
			window.removeEventListener('resize', this._onResize);
		if (this._mountTimer)
			window.clearTimeout(this._mountTimer);
	},

	handleSaveApply: null,
	handleSave: null,
	handleReset: null
});
