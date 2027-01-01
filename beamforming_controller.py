#!/usr/bin/env python3
"""
8-Channel Beamforming Controller – Responsive Architectural Studio & Energy Spectrum
- 60 fps fast-attack / smooth-release 8-ch peak-hold meters (+0/+12/+24 dB boost)
- Fullscreen mode + full multitouch support (pinch-zoom/pan + multi-finger XY/sliders)
- Z-up architectural venue + real-time SPL energy pattern spectrum
- Advanced focus modes (Standard, 1/r Near-Field Comp, Super-Focus, Constant Beamwidth)
- Selectable apodization windows (Hann, Hamming, Blackman, Uniform)
- Lock-free Rust JACK backend via PyO3
"""

import argparse
import json
import math
import os
import signal
import threading
import time
from flask import Flask, render_template_string
from flask_socketio import SocketIO, emit
from beamshaper_dsp import RustJackBeamformer

# ---------------------------- Configuration ----------------------------
class Config:
    LEVEL_SEND_INTERVAL = 0.03
    STATE_FILE = "beamshaper_state.json"
    SAVE_DEBOUNCE_SEC = 0.4


# ---------------------------- Responsive Architectural GUI ----------------------------
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <title>BeamShaper · Architectural Acoustic Control</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
    <style>
        :root {
            --bg-0: #070a0f;
            --bg-1: #0c1018;
            --bg-2: #121824;
            --bg-3: #192233;
            --hairline: rgba(148, 163, 184, 0.14);
            --hairline-hi: rgba(226, 232, 240, 0.28);
            --text: #e6edf7;
            --text-mid: #9fb0c8;
            --text-dim: #64748b;
            --accent: #38bdf8;
            --danger: #f43f5e;
            --ok: #22c55e;
            --mono: 'JetBrains Mono', monospace;
            --sans: 'Inter', system-ui, sans-serif;
            --sidebar-w: 340px;
        }

        * { margin: 0; padding: 0; box-sizing: border-box; -webkit-tap-highlight-color: transparent; }

        html, body {
            width: 100%;
            height: 100dvh;
            overflow: hidden;
            font-family: var(--sans);
            background: var(--bg-0);
            color: var(--text);
            user-select: none;
            -webkit-user-select: none;
            -webkit-font-smoothing: antialiased;
        }

        body {
            display: flex;
            flex-direction: column;
        }

        /* ---------------- Responsive Top Toolbar ---------------- */
        .topbar {
            background: var(--bg-1);
            border-bottom: 1px solid var(--hairline);
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            padding: 8px 12px;
            gap: 8px;
            z-index: 40;
            flex-shrink: 0;
        }

        .brand {
            display: flex;
            align-items: center;
            gap: 8px;
            flex-shrink: 0;
        }
        .brand-mark {
            width: 28px; height: 28px;
            border-radius: 6px;
            background: var(--bg-3);
            border: 1px solid var(--hairline-hi);
            display: grid;
            place-items: center;
            font-family: var(--mono);
            font-size: 0.72rem;
            font-weight: 700;
            color: var(--text);
        }
        .brand-text {
            display: flex;
            align-items: baseline;
            gap: 8px;
        }
        .brand-text h1 {
            font-size: 0.9rem;
            font-weight: 600;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            color: #f8fafc;
        }
        .brand-text span {
            font-family: var(--mono);
            font-size: 0.66rem;
            color: var(--text-dim);
        }

        .toolbar-group {
            display: flex;
            align-items: center;
            gap: 6px;
            flex-shrink: 0;
        }

        .layer-strip {
            display: flex;
            align-items: center;
            gap: 5px;
            overflow-x: auto;
            max-width: 100%;
            scrollbar-width: none;
        }
        .layer-strip::-webkit-scrollbar { display: none; }

        .seg {
            display: inline-flex;
            background: var(--bg-0);
            border: 1px solid var(--hairline);
            border-radius: 7px;
            padding: 2px;
            gap: 2px;
        }
        .seg button {
            background: transparent;
            border: none;
            color: var(--text-mid);
            font-family: var(--sans);
            font-size: 0.74rem;
            font-weight: 500;
            padding: 6px 10px;
            border-radius: 5px;
            cursor: pointer;
            white-space: nowrap;
            transition: all 0.14s ease;
        }
        .seg button.active {
            background: var(--bg-3);
            color: #fff;
            box-shadow: inset 0 0 0 1px var(--hairline-hi);
        }

        .tbtn {
            background: var(--bg-2);
            border: 1px solid var(--hairline);
            color: var(--text-mid);
            font-family: var(--sans);
            font-size: 0.74rem;
            font-weight: 500;
            padding: 6px 10px;
            border-radius: 6px;
            cursor: pointer;
            white-space: nowrap;
            transition: all 0.14s ease;
        }
        .tbtn:hover { border-color: var(--hairline-hi); color: #fff; }
        .tbtn.active {
            background: rgba(56, 189, 248, 0.15);
            border-color: rgba(56, 189, 248, 0.45);
            color: #e0f2fe;
        }
        .tbtn.muted {
            background: rgba(244, 63, 94, 0.2);
            border-color: rgba(244, 63, 94, 0.55);
            color: #fecdd3;
        }

        .status-chip {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 5px 9px;
            border-radius: 6px;
            background: var(--bg-0);
            border: 1px solid var(--hairline);
            font-family: var(--mono);
            font-size: 0.68rem;
            color: #86efac;
        }
        .status-chip.off { color: #fda4af; }
        .dot {
            width: 6px; height: 6px;
            border-radius: 50%;
            background: var(--ok);
            box-shadow: 0 0 6px var(--ok);
        }
        .status-chip.off .dot {
            background: var(--danger);
            box-shadow: 0 0 6px var(--danger);
        }

        /* ---------------- Workspace ---------------- */
        .workspace {
            flex: 1;
            display: flex;
            min-height: 0;
            position: relative;
            overflow: hidden;
        }

        /* ---------------- Left Technical Inspector ---------------- */
        .sidebar {
            width: var(--sidebar-w);
            background: var(--bg-1);
            border-right: 1px solid var(--hairline);
            overflow-y: auto;
            -webkit-overflow-scrolling: touch;
            display: flex;
            flex-direction: column;
            transition: transform 0.22s ease, margin-left 0.22s ease;
            z-index: 30;
            flex-shrink: 0;
            scrollbar-width: thin;
            scrollbar-color: #243044 transparent;
        }
        .sidebar.collapsed {
            margin-left: calc(-1 * var(--sidebar-w));
        }
        .sidebar::-webkit-scrollbar { width: 5px; }
        .sidebar::-webkit-scrollbar-thumb { background: #243044; border-radius: 4px; }

        .drawer-backdrop {
            display: none;
            position: absolute;
            inset: 0;
            background: rgba(3, 6, 12, 0.55);
            backdrop-filter: blur(2px);
            z-index: 25;
        }
        .drawer-backdrop.show { display: block; }

        .panel { border-bottom: 1px solid var(--hairline); }
        .panel-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 12px 14px;
            cursor: pointer;
        }
        .panel-title {
            font-size: 0.7rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: var(--text-mid);
        }
        .panel-meta { display: flex; align-items: center; gap: 8px; }
        .panel-summary { font-family: var(--mono); font-size: 0.72rem; color: var(--text); }
        .chev { font-size: 0.6rem; color: var(--text-dim); transition: transform 0.18s; }
        .panel.open .chev { transform: rotate(180deg); }
        .panel-body { display: none; padding: 2px 14px 14px; }
        .panel.open .panel-body { display: block; }

        /* Multitouch-safe Polar / XY Steering Pad */
        .xy-pad {
            position: relative;
            width: 100%;
            height: 146px;
            background: radial-gradient(circle at 50% 50%, rgba(56,189,248,0.08) 0%, rgba(7,10,15,0.95) 75%);
            border: 1px solid var(--hairline);
            border-radius: 8px;
            margin-bottom: 14px;
            cursor: crosshair;
            overflow: hidden;
            touch-action: none;
        }
        .xy-axis-h, .xy-axis-v { position: absolute; background: rgba(148,163,184,0.14); pointer-events: none; }
        .xy-axis-h { left: 0; right: 0; top: 50%; height: 1px; }
        .xy-axis-v { top: 0; bottom: 0; left: 50%; width: 1px; }
        .xy-ring {
            position: absolute; top: 50%; left: 50%;
            transform: translate(-50%, -50%);
            border: 1px dashed rgba(148,163,184,0.16);
            border-radius: 50%; pointer-events: none;
        }
        .xy-ring.r1 { width: 54px; height: 54px; }
        .xy-ring.r2 { width: 108px; height: 108px; }
        .xy-lbl {
            position: absolute; font-family: var(--mono);
            font-size: 0.62rem; color: var(--text-dim); pointer-events: none;
        }
        .xy-lbl.t { top: 4px; left: 50%; transform: translateX(-50%); }
        .xy-lbl.b { bottom: 4px; left: 50%; transform: translateX(-50%); }
        .xy-lbl.l { left: 6px; top: 50%; transform: translateY(-50%); }
        .xy-lbl.r { right: 6px; top: 50%; transform: translateY(-50%); }
        .xy-cursor {
            position: absolute;
            width: 18px; height: 18px;
            border-radius: 50%;
            background: #f8fafc;
            border: 2px solid var(--accent);
            box-shadow: 0 0 12px rgba(56,189,248,0.85);
            transform: translate(-50%, -50%);
            pointer-events: none;
            left: 50%; top: 50%;
        }

        /* Multitouch-friendly Precision Sliders */
        .ctrl { margin-bottom: 14px; }
        .ctrl:last-child { margin-bottom: 0; }
        .ctrl-row {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            margin-bottom: 7px;
            font-size: 0.78rem;
            color: var(--text-mid);
        }
        .ctrl-val {
            font-family: var(--mono);
            font-size: 0.78rem;
            font-weight: 600;
            color: #f8fafc;
            font-variant-numeric: tabular-nums;
        }
        input[type="range"] {
            -webkit-appearance: none;
            appearance: none;
            width: 100%;
            height: 6px;
            background: var(--bg-3);
            border-radius: 3px;
            outline: none;
            cursor: pointer;
            touch-action: none;
        }
        input[type="range"]::-webkit-slider-thumb {
            -webkit-appearance: none;
            width: 22px; height: 22px;
            border-radius: 50%;
            background: #f8fafc;
            border: 2px solid var(--accent);
            box-shadow: 0 1px 6px rgba(0,0,0,0.6);
        }

        .chips { display: flex; gap: 5px; margin-top: 8px; }
        .chip {
            flex: 1;
            background: var(--bg-0);
            border: 1px solid var(--hairline);
            color: var(--text-mid);
            font-family: var(--mono);
            font-size: 0.68rem;
            padding: 6px 0;
            border-radius: 5px;
            cursor: pointer;
        }
        .chip.active {
            background: var(--bg-3);
            border-color: rgba(56,189,248,0.5);
            color: #e0f2fe;
        }

        .metrics-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 6px;
            padding: 12px 14px 18px;
        }
        .metric-box {
            background: var(--bg-0);
            border: 1px solid var(--hairline);
            border-radius: 6px;
            padding: 7px 9px;
        }
        .metric-k {
            font-size: 0.62rem; text-transform: uppercase;
            letter-spacing: 0.06em; color: var(--text-dim); margin-bottom: 2px;
        }
        .metric-v {
            font-family: var(--mono); font-size: 0.78rem;
            font-weight: 600; color: var(--text); font-variant-numeric: tabular-nums;
        }

        /* ---------------- 3D Architectural Viewport ---------------- */
        #viewer {
            flex: 1;
            position: relative;
            background: radial-gradient(circle at 50% 42%, #101724 0%, #070a0f 100%);
            min-width: 0;
            min-height: 0;
            overflow: hidden;
        }
        #canvas-container {
            width: 100%;
            height: 100%;
            touch-action: none;
        }

        .hud-top {
            position: absolute;
            top: 10px; left: 10px;
            display: flex; gap: 5px;
            pointer-events: none;
            z-index: 10;
            flex-wrap: wrap;
            max-width: calc(100% - 90px);
        }
        .hud-tag {
            background: rgba(12, 16, 24, 0.82);
            backdrop-filter: blur(8px);
            border: 1px solid var(--hairline);
            border-radius: 6px;
            padding: 4px 8px;
            font-family: var(--mono);
            font-size: 0.69rem;
            color: var(--text-dim);
            font-variant-numeric: tabular-nums;
        }
        .hud-tag b { color: #f8fafc; font-weight: 600; }

        .spectrum-legend {
            position: absolute;
            top: 10px; right: 10px;
            background: rgba(12, 16, 24, 0.84);
            backdrop-filter: blur(8px);
            border: 1px solid var(--hairline);
            border-radius: 8px;
            padding: 8px 8px 6px;
            display: flex; flex-direction: column; align-items: center; gap: 5px;
            z-index: 10; pointer-events: none;
        }
        .legend-title {
            font-family: var(--mono); font-size: 0.6rem;
            letter-spacing: 0.05em; color: var(--text-mid); text-transform: uppercase;
        }
        .legend-body { display: flex; align-items: stretch; gap: 5px; }
        .legend-bar {
            width: 10px; height: 136px; border-radius: 3px;
            border: 1px solid rgba(255,255,255,0.14);
            background: linear-gradient(to top,
                #0a0f1f 0%, #1b2566 18%, #0284c7 38%,
                #10b981 58%, #f59e0b 78%, #ef4444 92%, #fffbeb 100%);
        }
        .legend-ticks {
            display: flex; flex-direction: column; justify-content: space-between;
            font-family: var(--mono); font-size: 0.58rem; color: var(--text-mid);
        }

        .meter-dock {
            position: absolute;
            bottom: 10px; left: 50%;
            transform: translateX(-50%);
            width: min(620px, calc(100% - 20px));
            background: rgba(12, 16, 24, 0.86);
            backdrop-filter: blur(10px);
            border: 1px solid var(--hairline);
            border-radius: 10px;
            padding: 7px 10px 5px;
            display: grid;
            grid-template-columns: repeat(8, 1fr);
            gap: 6px;
            z-index: 10;
        }
        .m-ch { display: flex; flex-direction: column; align-items: center; gap: 2px; }
        .m-track {
            width: 100%; height: 42px;
            background: #070a0f;
            border: 1px solid rgba(148,163,184,0.12);
            border-radius: 4px; position: relative; overflow: hidden;
        }
        .m-fill {
            position: absolute; inset: 0;
            background: linear-gradient(to top, #0284c7 0%, #10b981 65%, #f59e0b 88%, #ef4444 100%);
            clip-path: inset(100% 0 0 0);
            will-change: clip-path;
        }
        .m-peak { position: absolute; left: 0; right: 0; height: 2px; bottom: 0%; background: #f8fafc; will-change: bottom; }
        .m-db { font-family: var(--mono); font-size: 0.56rem; color: var(--text-dim); }
        .m-id { font-family: var(--mono); font-size: 0.6rem; font-weight: 600; color: var(--text-mid); }

        /* ---------------- Tablet & Mobile Breakpoints ---------------- */
        @media (max-width: 1180px) {
            .brand-text span { display: none; }
        }

        @media (max-width: 1024px) {
            .sidebar {
                position: absolute;
                top: 0; left: 0; bottom: 0;
                width: min(330px, 86vw);
                margin-left: 0 !important;
                transform: translateX(0);
                box-shadow: 12px 0 32px rgba(0,0,0,0.65);
            }
            .sidebar.collapsed {
                transform: translateX(-105%);
            }
            .topbar { padding: 6px 10px; gap: 6px; }
            .layer-strip {
                order: 10;
                width: 100%;
                padding-top: 4px;
                border-top: 1px solid var(--hairline);
            }
            .legend-bar { height: 104px; }
            .m-track { height: 34px; }
        }

        @media (max-width: 640px) {
            .brand-text h1 { font-size: 0.82rem; }
            #btn-reset-cam, #btn-reset-dsp { display: none; }
            .m-db { display: none; }
        }
    </style>
    <script src="https://cdn.socket.io/4.5.0/socket.io.min.js"></script>
    <script type="importmap">
        {
            "imports": {
                "three": "https://unpkg.com/three@0.128.0/build/three.module.js",
                "three/addons/": "https://unpkg.com/three@0.128.0/examples/jsm/"
            }
        }
    </script>
</head>
<body>

<header class="topbar">
    <div class="brand">
        <button class="tbtn" id="btn-sidebar" title="Toggle Controls">☰ Controls</button>
        <div class="brand-mark">BS</div>
        <div class="brand-text">
            <h1>BeamShaper</h1>
            <span>ACOUSTIC FIELD · 8-CH JACK RUST</span>
        </div>
    </div>

    <div class="toolbar-group">
        <div class="seg">
            <button id="cam-3d" class="active">3D</button>
            <button id="cam-top">Plan</button>
            <button id="cam-side">Elev</button>
        </div>
        <button class="tbtn" id="btn-reset-cam">Reset Cam</button>
    </div>

    <div class="layer-strip">
        <button class="tbtn active" id="lay-venue">Venue</button>
        <button class="tbtn active" id="lay-floor">Audience SPL</button>
        <button class="tbtn active" id="lay-slice">Axial Slice</button>
        <button class="tbtn active" id="lay-lobe">3D Lobe</button>
        <button class="tbtn active" id="lay-iso">Iso 6dB</button>
    </div>

    <div class="toolbar-group">
        <button class="tbtn" id="btn-meter-boost" title="Cycle Meter Sensitivity">Meter +0dB</button>
        <button class="tbtn" id="btn-mute">Mute</button>
        <button class="tbtn" id="btn-reset-dsp">Reset</button>
        <button class="tbtn" id="btn-fullscreen" title="Toggle Fullscreen">⛶</button>
        <div class="status-chip" id="status-chip">
            <div class="dot"></div>
            <span id="status-text">LIVE</span>
        </div>
    </div>
</header>

<div class="workspace">
    <div class="drawer-backdrop" id="drawer-backdrop"></div>

    <aside class="sidebar" id="sidebar">
        <!-- Steering -->
        <div class="panel open" id="p-steer">
            <div class="panel-head" onclick="togglePanel('p-steer')">
                <span class="panel-title">Beam Steering</span>
                <div class="panel-meta">
                    <span class="panel-summary" id="sum-steer">0° / 0°</span>
                    <span class="chev">▼</span>
                </div>
            </div>
            <div class="panel-body">
                <div class="xy-pad" id="xy-pad">
                    <div class="xy-axis-h"></div>
                    <div class="xy-axis-v"></div>
                    <div class="xy-ring r1"></div>
                    <div class="xy-ring r2"></div>
                    <span class="xy-lbl t">+60° EL</span>
                    <span class="xy-lbl b">-60° EL</span>
                    <span class="xy-lbl l">-90° AZ</span>
                    <span class="xy-lbl r">+90° AZ</span>
                    <div class="xy-cursor" id="xy-cursor"></div>
                </div>
                <div class="ctrl">
                    <div class="ctrl-row"><span>Azimuth</span><span class="ctrl-val"><span id="v-az">0</span>°</span></div>
                    <input type="range" id="s-az" min="-90" max="90" value="0" step="1" data-default="0">
                </div>
                <div class="ctrl">
                    <div class="ctrl-row"><span>Elevation</span><span class="ctrl-val"><span id="v-el">0</span>°</span></div>
                    <input type="range" id="s-el" min="-60" max="60" value="0" step="1" data-default="0">
                </div>
            </div>
        </div>

        <!-- Acoustic Energy Field & Focus -->
        <div class="panel open" id="p-field">
            <div class="panel-head" onclick="togglePanel('p-field')">
                <span class="panel-title">Energy Pattern & Focus</span>
                <div class="panel-meta">
                    <span class="panel-summary" id="sum-field">2.0 kHz · ∞</span>
                    <span class="chev">▼</span>
                </div>
            </div>
            <div class="panel-body">
                <div class="ctrl">
                    <div class="ctrl-row"><span>Analysis Spectrum</span><span class="ctrl-val" id="v-freq">2.0 kHz</span></div>
                    <input type="range" id="s-freq" min="250" max="8000" value="2000" step="50" data-default="2000">
                    <div class="chips" id="freq-chips">
                        <button class="chip" data-f="500">500Hz</button>
                        <button class="chip" data-f="1000">1kHz</button>
                        <button class="chip active" data-f="2000">2kHz</button>
                        <button class="chip" data-f="4000">4kHz</button>
                        <button class="chip" data-f="broadband">Broad</button>
                    </div>
                </div>
                <div class="ctrl">
                    <div class="ctrl-row"><span>Focus Distance</span><span class="ctrl-val" id="v-foc">∞</span></div>
                    <input type="range" id="s-foc" min="0.3" max="8.0" value="8.0" step="0.1" data-default="8.0">
                    <div class="chips">
                        <button class="chip" onclick="setFocus(0.8)">0.8m</button>
                        <button class="chip" onclick="setFocus(2.0)">2.0m</button>
                        <button class="chip" onclick="setFocus(4.0)">4.0m</button>
                        <button class="chip" onclick="setFocus(8.0)">∞ Far</button>
                    </div>
                </div>
                <div class="ctrl">
                    <div class="ctrl-row"><span title="Window taper blend: 0 = full window, 1 = uniform">Beamwidth Taper</span><span class="ctrl-val" id="v-bw">1.00</span></div>
                    <input type="range" id="s-bw" min="0.0" max="1.0" value="1.0" step="0.05" data-default="1.0">
                </div>
                <div class="ctrl">
                    <div class="ctrl-row"><span>Focus Algorithm</span></div>
                    <div class="chips" id="focus-mode-chips">
                        <button class="chip" data-fm="standard" onclick="setFocusMode('standard')">Std</button>
                        <button class="chip active" data-fm="near_comp" onclick="setFocusMode('near_comp')">1/r Comp</button>
                        <button class="chip" data-fm="super" onclick="setFocusMode('super')">Super</button>
                        <button class="chip" data-fm="const_bw" onclick="setFocusMode('const_bw')">Const BW</button>
                    </div>
                </div>
                <div class="ctrl">
                    <div class="ctrl-row"><span>Apodization Window</span></div>
                    <div class="chips" id="win-chips">
                        <button class="chip active" data-wt="hann" onclick="setWindowType('hann')">Hann</button>
                        <button class="chip" data-wt="hamming" onclick="setWindowType('hamming')">Hamm</button>
                        <button class="chip" data-wt="blackman" onclick="setWindowType('blackman')">Black</button>
                        <button class="chip" data-wt="uniform" onclick="setWindowType('uniform')">Unif</button>
                    </div>
                </div>
            </div>
        </div>

        <!-- Gain & Broadband Phase -->
        <div class="panel open" id="p-gain">
            <div class="panel-head" onclick="togglePanel('p-gain')">
                <span class="panel-title">Output & Hilbert Phase</span>
                <div class="panel-meta">
                    <span class="panel-summary" id="sum-gain">1.00 · 0°</span>
                    <span class="chev">▼</span>
                </div>
            </div>
            <div class="panel-body">
                <div class="ctrl">
                    <div class="ctrl-row"><span>Master Gain</span><span class="ctrl-val" id="v-gain">1.00</span></div>
                    <input type="range" id="s-gain" min="0.0" max="2.0" value="1.0" step="0.05" data-default="1.0">
                </div>
                <div class="ctrl">
                    <div class="ctrl-row"><span>Broadband Phase</span><span class="ctrl-val"><span id="v-ph">0</span>°</span></div>
                    <input type="range" id="s-ph" min="-180" max="180" value="0" step="1" data-default="0">
                    <div class="chips">
                        <button class="chip" onclick="setPhase(-90)">-90°</button>
                        <button class="chip" onclick="setPhase(0)">0°</button>
                        <button class="chip" onclick="setPhase(90)">+90°</button>
                        <button class="chip" onclick="setPhase(180)">180°</button>
                    </div>
                </div>
            </div>
        </div>

        <!-- Array Architecture -->
        <div class="panel open" id="p-arch">
            <div class="panel-head" onclick="togglePanel('p-arch')">
                <span class="panel-title">Array Architecture</span>
                <div class="panel-meta">
                    <span class="panel-summary" id="sum-arch">V · 0.28m</span>
                    <span class="chev">▼</span>
                </div>
            </div>
            <div class="panel-body">
                <div class="seg" style="width:100%; margin-bottom:12px;">
                    <button id="ori-v" class="active" style="flex:1" onclick="setOrientation('vertical')">Vertical (Z)</button>
                    <button id="ori-h" style="flex:1" onclick="setOrientation('horizontal')">Horizontal (Y)</button>
                </div>
                <div class="ctrl">
                    <div class="ctrl-row"><span>Array Span</span><span class="ctrl-val"><span id="v-span">0.28</span> m</span></div>
                    <input type="range" id="s-span" min="0.1" max="2.0" value="0.28" step="0.01" data-default="0.28">
                </div>
                <div class="ctrl">
                    <div class="ctrl-row"><span>Mount Height (Visual)</span><span class="ctrl-val"><span id="v-mh">2.00</span> m</span></div>
                    <input type="range" id="s-mh" min="0.6" max="3.2" value="2.0" step="0.05" data-default="2.0">
                </div>
            </div>
        </div>

        <div class="metrics-grid">
            <div class="metric-box"><div class="metric-k">Delay Spread</div><div class="metric-v" id="met-delay">0.00 ms</div></div>
            <div class="metric-box"><div class="metric-k">Wavelength λ</div><div class="metric-v" id="met-lambda">17.2 cm</div></div>
            <div class="metric-box"><div class="metric-k">Elem Spacing</div><div class="metric-v" id="met-pitch">4.0 cm</div></div>
            <div class="metric-box"><div class="metric-k">Aliasing f_max</div><div class="metric-v" id="met-alias">4.29 kHz</div></div>
        </div>
    </aside>

    <!-- 3D Architectural Viewport -->
    <main id="viewer">
        <div class="hud-top">
            <div class="hud-tag">AZ <b id="hud-az">0°</b></div>
            <div class="hud-tag">EL <b id="hud-el">0°</b></div>
            <div class="hud-tag">FOCUS <b id="hud-foc">∞</b></div>
            <div class="hud-tag">SPEC <b id="hud-freq">2.0 kHz</b></div>
        </div>

        <div class="spectrum-legend">
            <div class="legend-title">SPL (dB)</div>
            <div class="legend-body">
                <div class="legend-bar"></div>
                <div class="legend-ticks">
                    <span>0</span><span>-6</span><span>-12</span><span>-18</span><span>-24</span><span>-30</span><span>-36</span>
                </div>
            </div>
        </div>

        <div id="canvas-container"></div>
        <div class="meter-dock" id="meter-dock"></div>
    </main>
</div>

<script type="module">
    import * as THREE from 'three';
    import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
    import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';

    window.togglePanel = id => document.getElementById(id).classList.toggle('open');

    const SOUND_SPEED = 343.0;
    const NUM_SPK = 8;
    const HALL_LEN = 8.0, HALL_W = 7.2, HALL_H = 3.8, EAR_Z = 1.2;

    let currentOri = 'vertical';
    let focusMode = 'near_comp';
    let windowType = 'hann';
    let analysisFreq = 2000;
    let isBroadband = false;
    let showIso = true;
    let mountHeight = 2.0;
    let isMuted = false;
    let savedGain = 1.0;
    let fieldDirty = false;
    const scheduleFieldUpdate = () => { fieldDirty = true; };

    // Meter sensitivity boost (+0 dB default for headroom; tap to boost for quiet signals)
    const METER_BOOSTS = [0, 12, 24];
    let meterBoostIdx = 0;
    const btnMeterBoost = document.getElementById('btn-meter-boost');
    btnMeterBoost.addEventListener('click', () => {
        meterBoostIdx = (meterBoostIdx + 1) % METER_BOOSTS.length;
        const b = METER_BOOSTS[meterBoostIdx];
        btnMeterBoost.textContent = `Meter +${b}dB`;
        btnMeterBoost.classList.toggle('active', b > 0);
    });

    // ---------------- Local-edit tracking (mid-drag guard) ----------------
    const localEditUntil = Object.create(null);
    const EDIT_HOLD_MS = 300;
    function markLocalEdit(key) { localEditUntil[key] = performance.now() + EDIT_HOLD_MS; }
    function isLocallyEditing(key) { return (localEditUntil[key] || 0) > performance.now(); }

    // ---------------- Fullscreen API (Desktop + Tablet/Safari) ----------------
    const btnFs = document.getElementById('btn-fullscreen');
    function isFullscreen() {
        return !!(document.fullscreenElement || document.webkitFullscreenElement);
    }
    function updateFsButton() {
        const fs = isFullscreen();
        btnFs.classList.toggle('active', fs);
        btnFs.textContent = fs ? '✕ FS' : '⛶';
        setTimeout(handleResize, 120);
    }
    btnFs.addEventListener('click', () => {
        const docEl = document.documentElement;
        if (!isFullscreen()) {
            const req = docEl.requestFullscreen || docEl.webkitRequestFullscreen;
            if (req) req.call(docEl).catch(() => {});
        } else {
            const exit = document.exitFullscreen || document.webkitExitFullscreen;
            if (exit) exit.call(document).catch(() => {});
        }
    });
    document.addEventListener('fullscreenchange', updateFsButton);
    document.addEventListener('webkitfullscreenchange', updateFsButton);

    // ---------------- Responsive Sidebar Drawer ----------------
    const sidebar = document.getElementById('sidebar');
    const backdrop = document.getElementById('drawer-backdrop');
    const isTablet = () => window.innerWidth <= 1024;

    function setSidebarOpen(open) {
        sidebar.classList.toggle('collapsed', !open);
        backdrop.classList.toggle('show', open && isTablet());
    }
    setSidebarOpen(!isTablet());

    document.getElementById('btn-sidebar').addEventListener('click', () => {
        setSidebarOpen(sidebar.classList.contains('collapsed'));
    });
    backdrop.addEventListener('click', () => setSidebarOpen(false));

    // ---------------- 8-Channel Reactive Meter Bridge ----------------
    const meterDock = document.getElementById('meter-dock');
    const mFills = [], mPeaks = [], mDbs = [];
    const targetDb  = new Float32Array(NUM_SPK).fill(-80);
    const displayDb = new Float32Array(NUM_SPK).fill(-80);
    const peakDb    = new Float32Array(NUM_SPK).fill(-80);

    for (let i = 0; i < NUM_SPK; i++) {
        const el = document.createElement('div');
        el.className = 'm-ch';
        el.innerHTML = `
            <div class="m-track"><div class="m-fill" id="mf${i}"></div><div class="m-peak" id="mp${i}"></div></div>
            <span class="m-db" id="md${i}">-∞</span>
            <span class="m-id">${i + 1}</span>
        `;
        meterDock.appendChild(el);
        mFills.push(document.getElementById(`mf${i}`));
        mPeaks.push(document.getElementById(`mp${i}`));
        mDbs.push(document.getElementById(`md${i}`));
    }

    // ---------------- DOM Refs ----------------
    const sAz = document.getElementById('s-az'), vAz = document.getElementById('v-az');
    const sEl = document.getElementById('s-el'), vEl = document.getElementById('v-el');
    const sFreq = document.getElementById('s-freq'), vFreq = document.getElementById('v-freq');
    const sFoc = document.getElementById('s-foc'), vFoc = document.getElementById('v-foc');
    const sBw = document.getElementById('s-bw'), vBw = document.getElementById('v-bw');
    const sGain = document.getElementById('s-gain'), vGain = document.getElementById('v-gain');
    const sPh = document.getElementById('s-ph'), vPh = document.getElementById('v-ph');
    const sSpan = document.getElementById('s-span'), vSpan = document.getElementById('v-span');
    const sMh = document.getElementById('s-mh'), vMh = document.getElementById('v-mh');

    const xyPad = document.getElementById('xy-pad');
    const xyCursor = document.getElementById('xy-cursor');
    const statusChip = document.getElementById('status-chip');
    const statusText = document.getElementById('status-text');
    const btnMute = document.getElementById('btn-mute');

    const socket = io();
    const send = (k, v) => socket.emit('set_param', { key: k, value: v });

    // ---------------- Energy Spectrum Colormap ----------------
    const CMAP_STOPS = [
        [0.00,  10,  15,  31,   0],
        [0.14,  24,  34,  92, 120],
        [0.34,   2, 132, 199, 195],
        [0.56,  16, 185, 129, 225],
        [0.76, 245, 158,  11, 242],
        [0.91, 239,  68,  68, 250],
        [1.00, 255, 251, 235, 255],
    ];
    function sampleSpectrum(t) {
        t = Math.max(0, Math.min(1, t));
        for (let i = 0; i < CMAP_STOPS.length - 1; i++) {
            const a = CMAP_STOPS[i], b = CMAP_STOPS[i + 1];
            if (t >= a[0] && t <= b[0]) {
                const u = (t - a[0]) / (b[0] - a[0]);
                return [
                    (a[1] + (b[1] - a[1]) * u) | 0,
                    (a[2] + (b[2] - a[2]) * u) | 0,
                    (a[3] + (b[3] - a[3]) * u) | 0,
                    (a[4] + (b[4] - a[4]) * u) | 0,
                ];
            }
        }
        return [255, 251, 235, 255];
    }

    // ---------------- Three.js Z-Up Architectural Scene ----------------
    const container = document.getElementById('canvas-container');
    const scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2(0x070a0f, 0.032);

    const perspCam = new THREE.PerspectiveCamera(42, 1, 0.05, 50);
    perspCam.up.set(0, 0, 1);
    perspCam.position.set(-2.6, -5.8, 4.2);

    const orthoCam = new THREE.OrthographicCamera(-5, 5, 5, -5, 0.05, 50);
    orthoCam.up.set(0, 0, 1);

    let activeCam = perspCam, camMode = '3d';

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    container.appendChild(renderer.domElement);

    const labelRenderer = new CSS2DRenderer();
    labelRenderer.domElement.style.cssText = 'position:absolute;top:0;left:0;pointer-events:none;';
    container.appendChild(labelRenderer.domElement);

    const controls = new OrbitControls(perspCam, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.06;
    controls.target.set(3.2, 0, 1.3);
    controls.touches = {
        ONE: THREE.TOUCH.ROTATE,
        TWO: THREE.TOUCH.DOLLY_PAN
    };

    scene.add(new THREE.AmbientLight(0x94a3b8, 0.75));
    const keyLight = new THREE.DirectionalLight(0xf8fafc, 1.0);
    keyLight.position.set(-2, -4, 7);
    scene.add(keyLight);
    const rimLight = new THREE.DirectionalLight(0x38bdf8, 0.35);
    rimLight.position.set(8, 4, 3);
    scene.add(rimLight);

    // ---------------- Architectural Venue Shell ----------------
    const venueGroup = new THREE.Group();
    scene.add(venueGroup);

    const floorMesh = new THREE.Mesh(
        new THREE.PlaneGeometry(HALL_LEN + 1.0, HALL_W),
        new THREE.MeshStandardMaterial({ color: 0x0c111a, roughness: 0.9, metalness: 0.1 })
    );
    floorMesh.position.set(HALL_LEN / 2 - 0.5, 0, 0);
    venueGroup.add(floorMesh);

    const gridPts = [];
    for (let x = 0; x <= HALL_LEN; x += 0.5) gridPts.push(new THREE.Vector3(x, -HALL_W / 2, 0.005), new THREE.Vector3(x, HALL_W / 2, 0.005));
    for (let y = -3.5; y <= 3.5; y += 0.5) gridPts.push(new THREE.Vector3(0, y, 0.005), new THREE.Vector3(HALL_LEN, y, 0.005));
    venueGroup.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(gridPts), new THREE.LineBasicMaterial({ color: 0x1e293b, transparent: true, opacity: 0.65 })));

    const bayPts = [];
    for (let x = 0; x <= HALL_LEN; x += 2.0) {
        bayPts.push(
            new THREE.Vector3(x, -HALL_W / 2, 0), new THREE.Vector3(x, -HALL_W / 2, HALL_H),
            new THREE.Vector3(x, -HALL_W / 2, HALL_H), new THREE.Vector3(x, HALL_W / 2, HALL_H),
            new THREE.Vector3(x, HALL_W / 2, HALL_H), new THREE.Vector3(x, HALL_W / 2, 0)
        );
    }
    [-HALL_W / 2, HALL_W / 2].forEach(y => {
        bayPts.push(
            new THREE.Vector3(0, y, HALL_H), new THREE.Vector3(HALL_LEN, y, HALL_H),
            new THREE.Vector3(0, y, 0.01), new THREE.Vector3(HALL_LEN, y, 0.01),
            new THREE.Vector3(0, y, EAR_Z), new THREE.Vector3(HALL_LEN, y, EAR_Z)
        );
    });
    venueGroup.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(bayPts), new THREE.LineBasicMaterial({ color: 0x334155, transparent: true, opacity: 0.7 })));

    const stageWall = new THREE.Mesh(
        new THREE.PlaneGeometry(HALL_W, HALL_H),
        new THREE.MeshBasicMaterial({ color: 0x1e293b, transparent: true, opacity: 0.08, side: THREE.DoubleSide, depthWrite: false })
    );
    stageWall.rotation.set(Math.PI / 2, Math.PI / 2, 0);
    stageWall.position.set(0, 0, HALL_H / 2);
    venueGroup.add(stageWall);

    [1, 2, 4, 6, 8].forEach(d => {
        const div = document.createElement('div');
        div.textContent = `${d}m`;
        div.style.cssText = 'color:#64748b;font-family:JetBrains Mono,monospace;font-size:10px;';
        const lbl = new CSS2DObject(div);
        lbl.position.set(d, -HALL_W / 2 - 0.25, 0.02);
        venueGroup.add(lbl);
    });

    // ---------------- 8-Channel Line Array Hardware ----------------
    const arrayGroup = new THREE.Group();
    scene.add(arrayGroup);
    let driverMats = [];

    function rebuildArrayHardware(ori, span, mh) {
        while (arrayGroup.children.length) {
            const child = arrayGroup.children[0];
            if (child.geometry) child.geometry.dispose();
            if (child.material) {
                if (Array.isArray(child.material)) child.material.forEach(m => m.dispose());
                else child.material.dispose();
            }
            arrayGroup.remove(child);
        }
        driverMats = [];
        const pad = 0.06;
        const cabW = ori === 'horizontal' ? span + pad * 2 : 0.11;
        const cabH = ori === 'vertical'   ? span + pad * 2 : 0.11;
        const cabD = 0.09;

        const cabMesh = new THREE.Mesh(
            new THREE.BoxGeometry(cabD, cabW, cabH),
            new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.45, metalness: 0.65 })
        );
        cabMesh.position.set(-cabD / 2, 0, mh);
        arrayGroup.add(cabMesh);

        const bezel = new THREE.LineSegments(new THREE.EdgesGeometry(cabMesh.geometry), new THREE.LineBasicMaterial({ color: 0x64748b }));
        bezel.position.copy(cabMesh.position);
        arrayGroup.add(bezel);

        const step = span / (NUM_SPK - 1);
        for (let i = 0; i < NUM_SPK; i++) {
            const c = i * step - span / 2;
            const py = ori === 'horizontal' ? c : 0;
            const pz = ori === 'vertical'   ? mh + c : mh;
            const mat = new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.3, metalness: 0.2, emissive: new THREE.Color(0x071a2b) });
            const driver = new THREE.Mesh(new THREE.CylinderGeometry(0.016, 0.012, 0.014, 20), mat);
            driver.rotation.z = Math.PI / 2;
            driver.position.set(0.004, py, pz);
            arrayGroup.add(driver);
            driverMats.push(mat);
        }
    }

    // ---------------- Energy Pattern Surfaces ----------------
    const FL_W = 112, FL_H = 96;
    const floorCanvas = document.createElement('canvas');
    floorCanvas.width = FL_W; floorCanvas.height = FL_H;
    const floorCtx = floorCanvas.getContext('2d');
    const floorImg = floorCtx.createImageData(FL_W, FL_H);
    const floorTex = new THREE.CanvasTexture(floorCanvas);
    floorTex.minFilter = THREE.LinearFilter; floorTex.magFilter = THREE.LinearFilter;

    const audiencePlane = new THREE.Mesh(
        new THREE.PlaneGeometry(HALL_LEN, HALL_W),
        new THREE.MeshBasicMaterial({ map: floorTex, transparent: true, opacity: 0.92, side: THREE.DoubleSide, depthWrite: false })
    );
    audiencePlane.position.set(HALL_LEN / 2, 0, EAR_Z);
    scene.add(audiencePlane);

    const SL_W = 112, SL_H = 56;
    const sliceCanvas = document.createElement('canvas');
    sliceCanvas.width = SL_W; sliceCanvas.height = SL_H;
    const sliceCtx = sliceCanvas.getContext('2d');
    const sliceImg = sliceCtx.createImageData(SL_W, SL_H);
    const sliceTex = new THREE.CanvasTexture(sliceCanvas);
    sliceTex.minFilter = THREE.LinearFilter; sliceTex.magFilter = THREE.LinearFilter;

    const sliceGeo = new THREE.PlaneGeometry(HALL_LEN, HALL_H);
    sliceGeo.translate(HALL_LEN / 2, 0, 0);
    const axialSlice = new THREE.Mesh(
        sliceGeo,
        new THREE.MeshBasicMaterial({ map: sliceTex, transparent: true, opacity: 0.85, side: THREE.DoubleSide, depthWrite: false })
    );
    axialSlice.rotation.x = Math.PI / 2;
    axialSlice.position.set(0, 0, HALL_H / 2);
    scene.add(axialSlice);

    const lobeGeo = new THREE.SphereGeometry(1, 36, 24);
    const lobePosAttr = lobeGeo.attributes.position;
    const lobeBaseDirs = new Float32Array(lobePosAttr.count * 3);
    for (let i = 0; i < lobePosAttr.count; i++) {
        const vx = lobePosAttr.getX(i), vy = lobePosAttr.getY(i), vz = lobePosAttr.getZ(i);
        const len = Math.hypot(vx, vy, vz) || 1;
        lobeBaseDirs[i * 3] = vx / len; lobeBaseDirs[i * 3 + 1] = vy / len; lobeBaseDirs[i * 3 + 2] = vz / len;
    }
    lobeGeo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(lobePosAttr.count * 3), 3));

    const lobeGroup = new THREE.Group();
    lobeGroup.add(
        new THREE.Mesh(lobeGeo, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.34, side: THREE.DoubleSide, depthWrite: false })),
        new THREE.Mesh(lobeGeo, new THREE.MeshBasicMaterial({ vertexColors: true, wireframe: true, transparent: true, opacity: 0.25, depthWrite: false }))
    );
    scene.add(lobeGroup);

    let lastBeamDir = new THREE.Vector3(0, 0, 1);

    const focusMarker = new THREE.Mesh(new THREE.SphereGeometry(0.065, 20, 20), new THREE.MeshBasicMaterial({ color: 0xfef08a }));
    const focusRing = new THREE.Mesh(new THREE.RingGeometry(0.11, 0.135, 32), new THREE.MeshBasicMaterial({ color: 0xf59e0b, side: THREE.DoubleSide, transparent: true, opacity: 0.85 }));
    focusMarker.add(focusRing);
    focusMarker.visible = false;
    scene.add(focusMarker);

    const rayLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(1, 0, 0)]),
        new THREE.LineDashedMaterial({ color: 0x94a3b8, dashSize: 0.14, gapSize: 0.08, transparent: true, opacity: 0.65 })
    );
    scene.add(rayLine);

    // ---------------- Physics Engine ----------------
    function computeArrayParams() {
        const span = parseFloat(sSpan.value);
        const az = parseFloat(sAz.value) * Math.PI / 180;
        const el = parseFloat(sEl.value) * Math.PI / 180;
        const fv = parseFloat(sFoc.value), far = fv >= 8.0;
        const bw = parseFloat(sBw.value), mh = mountHeight;
        const dx = Math.cos(el) * Math.cos(az), dy = Math.cos(el) * Math.sin(az), dz = Math.sin(el);

        const step = span / (NUM_SPK - 1);
        const sx = new Float32Array(NUM_SPK), sy = new Float32Array(NUM_SPK), sz = new Float32Array(NUM_SPK);
        const tau = new Float32Array(NUM_SPK), w = new Float32Array(NUM_SPK);
        let minTau = Infinity, maxTau = -Infinity, wSum = 0;

        for (let i = 0; i < NUM_SPK; i++) {
            const c = i * step - span / 2;
            const py = currentOri === 'horizontal' ? c : 0;
            const pz = currentOri === 'vertical'   ? c : 0;
            sx[i] = 0; sy[i] = py; sz[i] = mh + pz;

            let t, distComp = 1.0;
            if (far) {
                t = (py * dy + pz * dz) / SOUND_SPEED;
            } else {
                const r = Math.hypot(-dx * fv, py - dy * fv, pz - dz * fv);
                t = -(r - fv) / SOUND_SPEED;
                distComp = Math.max(0.5, Math.min(2.5, r / fv));
            }
            tau[i] = t;
            if (t < minTau) minTau = t;
            if (t > maxTau) maxTau = t;

            const u = i / (NUM_SPK - 1);
            let win = 1.0;
            if (windowType === 'hann') win = 0.5 - 0.5 * Math.cos(2 * Math.PI * u);
            else if (windowType === 'hamming') win = 0.54 - 0.46 * Math.cos(2 * Math.PI * u);
            else if (windowType === 'blackman') win = 0.42 - 0.5 * Math.cos(2 * Math.PI * u) + 0.08 * Math.cos(4 * Math.PI * u);

            const baseW = bw >= 1.0 ? 1.0 : bw + (1.0 - bw) * win;
            const normPos = 2.0 * u - 1.0;

            if (focusMode === 'standard') {
                w[i] = baseW;
            } else if (focusMode === 'near_comp') {
                w[i] = baseW * distComp;
            } else if (focusMode === 'super') {
                w[i] = baseW * distComp * (0.65 + 0.85 * normPos * normPos);
            } else if (focusMode === 'const_bw') {
                const fRef = isBroadband ? 2000 : analysisFreq;
                const hfMix = Math.min(1.0, Math.max(0.0, (fRef - 900) / 1800));
                const hfTaper = Math.exp(-3.2 * normPos * normPos);
                w[i] = baseW * distComp * ((1.0 - hfMix) + hfMix * hfTaper);
            }
            wSum += w[i];
        }
        for (let i = 0; i < NUM_SPK; i++) { tau[i] -= minTau; w[i] /= (wSum || 1.0); }

        const pitch = span / (NUM_SPK - 1);
        const fRef = isBroadband ? 2000 : analysisFreq;
        document.getElementById('met-delay').textContent = `${((maxTau - minTau) * 1000).toFixed(2)} ms`;
        document.getElementById('met-lambda').textContent = `${(SOUND_SPEED / fRef * 100).toFixed(1)} cm`;
        document.getElementById('met-pitch').textContent = `${(pitch * 100).toFixed(1)} cm`;
        document.getElementById('met-alias').textContent = `${(SOUND_SPEED / (2 * pitch) / 1000).toFixed(2)} kHz`;
        return { sx, sy, sz, tau, w, dx, dy, dz, fv, far, mh, span };
    }

    function evalPressureDb(px, py, pz, ap, ks) {
        let energy = 0;
        for (let f = 0; f < ks.length; f++) {
            const k = ks[f];
            let re = 0, im = 0;
            for (let i = 0; i < NUM_SPK; i++) {
                const r = Math.hypot(px - ap.sx[i], py - ap.sy[i], pz - ap.sz[i]) + 0.05;
                const phi = -k * (r + SOUND_SPEED * ap.tau[i]);
                const att = ap.w[i] / (Math.pow(r, 0.55) + 0.35);
                re += att * Math.cos(phi);
                im += att * Math.sin(phi);
            }
            energy += re * re + im * im;
        }
        return 20 * Math.log10(Math.sqrt(energy / ks.length) * 1.45 + 1e-6);
    }

    function writeSpectrumPixel(data, idx, db) {
        const t = (db + 36.0) / 36.0;
        let [r, g, b, a] = sampleSpectrum(t);
        if (showIso && db > -33 && db < -1) {
            const m = Math.abs(((db % 6) + 6) % 6);
            if (m < 0.32 || m > 5.68) {
                r = Math.min(255, r + 55); g = Math.min(255, g + 55);
                b = Math.min(255, b + 55); a = Math.min(255, a + 40);
            }
        }
        data[idx] = r; data[idx + 1] = g; data[idx + 2] = b; data[idx + 3] = a;
    }

    function updateEnergyField() {
        const ap = computeArrayParams();
        const freqs = isBroadband ? [800, 1600, 3200] : [analysisFreq];
        const ks = freqs.map(f => 2 * Math.PI * f / SOUND_SPEED);

        if (audiencePlane.visible) {
            const d = floorImg.data;
            for (let j = 0; j < FL_H; j++) {
                const py = (0.5 - j / (FL_H - 1)) * HALL_W;
                for (let i = 0; i < FL_W; i++) {
                    const px = 0.05 + (i / (FL_W - 1)) * (HALL_LEN - 0.05);
                    writeSpectrumPixel(d, (j * FL_W + i) * 4, evalPressureDb(px, py, EAR_Z, ap, ks));
                }
            }
            floorCtx.putImageData(floorImg, 0, 0);
            floorTex.needsUpdate = true;
        }

        const azRad = parseFloat(sAz.value) * Math.PI / 180;
        axialSlice.rotation.set(Math.PI / 2, 0, azRad, 'ZYX');
        if (axialSlice.visible) {
            const cosA = Math.cos(azRad), sinA = Math.sin(azRad);
            const d = sliceImg.data;
            for (let j = 0; j < SL_H; j++) {
                const pz = (1.0 - j / (SL_H - 1)) * HALL_H;
                for (let i = 0; i < SL_W; i++) {
                    const dist = 0.05 + (i / (SL_W - 1)) * (HALL_LEN - 0.05);
                    writeSpectrumPixel(d, (j * SL_W + i) * 4, evalPressureDb(dist * cosA, dist * sinA, pz, ap, ks));
                }
            }
            sliceCtx.putImageData(sliceImg, 0, 0);
            sliceTex.needsUpdate = true;
        }

        lobeGroup.position.set(0, 0, ap.mh);
        if (lobeGroup.visible) {
            const pos = lobeGeo.attributes.position, col = lobeGeo.attributes.color;
            const R_MAX = ap.far ? 2.4 : Math.min(ap.fv, 3.0);
            const evalR = ap.far ? 6.0 : ap.fv;
            for (let v = 0; v < pos.count; v++) {
                const ux = lobeBaseDirs[v * 3], uy = lobeBaseDirs[v * 3 + 1], uz = lobeBaseDirs[v * 3 + 2];
                const ex = ux * evalR, ey = uy * evalR, ez = ap.mh + uz * evalR;
                let energy = 0;
                for (let f = 0; f < ks.length; f++) {
                    const k = ks[f];
                    let re = 0, im = 0;
                    for (let i = 0; i < NUM_SPK; i++) {
                        const r = Math.hypot(ex - ap.sx[i], ey - ap.sy[i], ez - ap.sz[i]);
                        const phi = -k * (r + SOUND_SPEED * ap.tau[i]);
                        re += ap.w[i] * Math.cos(phi); im += ap.w[i] * Math.sin(phi);
                    }
                    energy += re * re + im * im;
                }
                const db = 20 * Math.log10(Math.sqrt(energy / ks.length) + 1e-5);
                const norm = Math.max(0, Math.min(1, (db + 36) / 36));
                const radius = 0.08 + Math.pow(norm, 1.55) * R_MAX;
                const frontMask = ux >= 0 ? 1.0 : Math.max(0.18, 1.0 + ux * 0.9);
                pos.setXYZ(v, ux * radius * frontMask, uy * radius * frontMask, uz * radius * frontMask);
                const [cr, cg, cb] = sampleSpectrum(norm);
                col.setXYZ(v, cr / 255, cg / 255, cb / 255);
            }
            pos.needsUpdate = true; col.needsUpdate = true;
        }

        const rayLen = ap.far ? 6.5 : ap.fv;
        const endPt = new THREE.Vector3(ap.dx * rayLen, ap.dy * rayLen, ap.mh + ap.dz * rayLen);
        rayLine.geometry.setFromPoints([new THREE.Vector3(0, 0, ap.mh), endPt]);
        rayLine.computeLineDistances();

        lastBeamDir.set(ap.dx, ap.dy, ap.dz);
        focusMarker.visible = !ap.far;
        if (!ap.far) { focusMarker.position.copy(endPt); }
    }

    // ---------------- UI Sync & Multitouch Events ----------------
    function updateSummaries() {
        const fv = parseFloat(sFoc.value);
        const fStr = fv >= 8 ? '∞' : `${fv.toFixed(1)}m`;
        const freqStr = isBroadband ? 'Broadband' : (analysisFreq >= 1000 ? `${(analysisFreq / 1000).toFixed(1)} kHz` : `${analysisFreq} Hz`);
        vFreq.textContent = freqStr;
        document.getElementById('sum-steer').textContent = `${sAz.value}° / ${sEl.value}°`;
        document.getElementById('sum-field').textContent = `${freqStr} · ${fStr}`;
        document.getElementById('sum-gain').textContent = `${parseFloat(sGain.value).toFixed(2)} · ${sPh.value}°`;
        document.getElementById('sum-arch').textContent = `${currentOri === 'vertical' ? 'V' : 'H'} · ${parseFloat(sSpan.value).toFixed(2)}m`;
        document.getElementById('hud-az').textContent = `${sAz.value}°`;
        document.getElementById('hud-el').textContent = `${sEl.value}°`;
        document.getElementById('hud-foc').textContent = fStr;
        document.getElementById('hud-freq').textContent = freqStr;
        xyCursor.style.left = `${((parseFloat(sAz.value) + 90) / 180) * 100}%`;
        xyCursor.style.top  = `${((60 - parseFloat(sEl.value)) / 120) * 100}%`;
    }

    let _lastOri = currentOri;
    let _lastSpan = parseFloat(sSpan.value);
    let _lastMh = mountHeight;

    window.setOrientation = (ori) => {
        markLocalEdit('orientation');
        currentOri = ori; _lastOri = ori;
        document.getElementById('ori-v').classList.toggle('active', ori === 'vertical');
        document.getElementById('ori-h').classList.toggle('active', ori === 'horizontal');
        send('orientation', ori);
        rebuildArrayHardware(currentOri, parseFloat(sSpan.value), mountHeight);
        updateSummaries(); scheduleFieldUpdate();
    };
    window.setFocus = (v) => {
        markLocalEdit('focus_dist');
        sFoc.value = v; vFoc.textContent = v >= 8 ? '∞' : `${v.toFixed(1)}m`;
        send('focus_dist', v >= 8 ? 'inf' : v);
        updateSummaries(); scheduleFieldUpdate();
    };
    window.setFocusMode = (fm) => {
        markLocalEdit('focus_mode');
        focusMode = fm;
        document.querySelectorAll('#focus-mode-chips .chip').forEach(b => b.classList.toggle('active', b.dataset.fm === fm));
        send('focus_mode', fm);
        scheduleFieldUpdate();
    };
    window.setWindowType = (wt) => {
        markLocalEdit('window_type');
        windowType = wt;
        document.querySelectorAll('#win-chips .chip').forEach(b => b.classList.toggle('active', b.dataset.wt === wt));
        send('window_type', wt);
        scheduleFieldUpdate();
    };
    window.setPhase = (deg) => {
        markLocalEdit('phase');
        sPh.value = deg; vPh.textContent = deg; send('phase', deg); updateSummaries();
    };

    document.querySelectorAll('#freq-chips .chip').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('#freq-chips .chip').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            isBroadband = btn.dataset.f === 'broadband';
            if (!isBroadband) { analysisFreq = parseInt(btn.dataset.f, 10); sFreq.value = analysisFreq; }
            updateSummaries(); scheduleFieldUpdate();
        });
    });
    sFreq.addEventListener('input', () => {
        isBroadband = false; analysisFreq = parseInt(sFreq.value, 10);
        document.querySelectorAll('#freq-chips .chip').forEach(b => b.classList.remove('active'));
        updateSummaries(); scheduleFieldUpdate();
    });
    sAz.addEventListener('input', () => { markLocalEdit('azimuth'); vAz.textContent = sAz.value; send('azimuth', sAz.value); updateSummaries(); scheduleFieldUpdate(); });
    sEl.addEventListener('input', () => { markLocalEdit('elevation'); vEl.textContent = sEl.value; send('elevation', sEl.value); updateSummaries(); scheduleFieldUpdate(); });
    sFoc.addEventListener('input', () => {
        markLocalEdit('focus_dist');
        const v = parseFloat(sFoc.value); vFoc.textContent = v >= 8 ? '∞' : `${v.toFixed(1)}m`;
        send('focus_dist', v >= 8 ? 'inf' : v); updateSummaries(); scheduleFieldUpdate();
    });
    sBw.addEventListener('input', () => { markLocalEdit('beamwidth'); vBw.textContent = parseFloat(sBw.value).toFixed(2); send('beamwidth', sBw.value); updateSummaries(); scheduleFieldUpdate(); });
    sGain.addEventListener('input', () => {
        markLocalEdit('gain');
        const g = parseFloat(sGain.value); vGain.textContent = g.toFixed(2);
        if (g > 0 && isMuted) { isMuted = false; btnMute.classList.remove('muted'); btnMute.textContent = 'Mute'; }
        send('gain', g); updateSummaries();
    });
    sPh.addEventListener('input', () => { markLocalEdit('phase'); vPh.textContent = sPh.value; send('phase', sPh.value); updateSummaries(); });
    sSpan.addEventListener('input', () => {
        markLocalEdit('array_span');
        const sp = parseFloat(sSpan.value);
        vSpan.textContent = sp.toFixed(2); send('array_span', sp);
        rebuildArrayHardware(currentOri, sp, mountHeight);
        _lastSpan = sp;
        updateSummaries(); scheduleFieldUpdate();
    });
    sMh.addEventListener('input', () => {
        markLocalEdit('mount_height');
        mountHeight = parseFloat(sMh.value); vMh.textContent = mountHeight.toFixed(2);
        send('mount_height', mountHeight);
        rebuildArrayHardware(currentOri, parseFloat(sSpan.value), mountHeight);
        _lastMh = mountHeight;
        scheduleFieldUpdate();
    });

    // Multitouch-safe XY Pad
    let xyPointerId = null;
    function handleXY(e) {
        const r = xyPad.getBoundingClientRect();
        const nx = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
        const ny = Math.max(0, Math.min(1, (e.clientY - r.top) / r.height));
        const az = Math.round(nx * 180 - 90), el = Math.round(60 - ny * 120);
        markLocalEdit('azimuth'); markLocalEdit('elevation');
        sAz.value = az; vAz.textContent = az; sEl.value = el; vEl.textContent = el;
        send('azimuth', az); send('elevation', el);
        updateSummaries(); scheduleFieldUpdate();
    }
    xyPad.addEventListener('pointerdown', e => {
        if (xyPointerId !== null) return;
        xyPointerId = e.pointerId;
        xyPad.setPointerCapture(e.pointerId);
        handleXY(e);
    });
    xyPad.addEventListener('pointermove', e => {
        if (e.pointerId === xyPointerId) handleXY(e);
    });
    const releaseXY = e => {
        if (e.pointerId === xyPointerId) {
            xyPointerId = null;
            if (xyPad.hasPointerCapture(e.pointerId)) xyPad.releasePointerCapture(e.pointerId);
        }
    };
    xyPad.addEventListener('pointerup', releaseXY);
    xyPad.addEventListener('pointercancel', releaseXY);

    function setCamMode(mode) {
        camMode = mode;
        ['cam-3d', 'cam-top', 'cam-side'].forEach(id => document.getElementById(id).classList.remove('active'));
        document.getElementById(`cam-${mode}`).classList.add('active');
        const w = container.clientWidth || 1, h = container.clientHeight || 1;
        const aspect = w / h;
        if (mode === '3d') {
            activeCam = perspCam;
        } else if (mode === 'top') {
            const halfH = 4.6, halfW = halfH * aspect;
            orthoCam.left = -halfW; orthoCam.right = halfW; orthoCam.top = halfH; orthoCam.bottom = -halfH;
            orthoCam.up.set(0, 1, 0); orthoCam.position.set(HALL_LEN / 2, 0, 14); orthoCam.lookAt(HALL_LEN / 2, 0, 0);
            orthoCam.updateProjectionMatrix(); activeCam = orthoCam;
        } else if (mode === 'side') {
            const halfH = 2.6, halfW = halfH * aspect;
            orthoCam.left = -halfW; orthoCam.right = halfW; orthoCam.top = halfH; orthoCam.bottom = -halfH;
            orthoCam.up.set(0, 0, 1); orthoCam.position.set(HALL_LEN / 2, -12, HALL_H / 2); orthoCam.lookAt(HALL_LEN / 2, 0, HALL_H / 2);
            orthoCam.updateProjectionMatrix(); activeCam = orthoCam;
        }
    }
    document.getElementById('cam-3d').addEventListener('click', () => setCamMode('3d'));
    document.getElementById('cam-top').addEventListener('click', () => setCamMode('top'));
    document.getElementById('cam-side').addEventListener('click', () => setCamMode('side'));
    document.getElementById('btn-reset-cam').addEventListener('click', () => {
        setCamMode('3d'); perspCam.position.set(-2.6, -5.8, 4.2); controls.target.set(3.2, 0, 1.3);
    });

    function bindLayer(btnId, onToggle) {
        const btn = document.getElementById(btnId);
        btn.addEventListener('click', () => { btn.classList.toggle('active'); onToggle(btn.classList.contains('active')); scheduleFieldUpdate(); });
    }
    bindLayer('lay-venue', v => { venueGroup.visible = v; });
    bindLayer('lay-floor', v => { audiencePlane.visible = v; });
    bindLayer('lay-slice', v => { axialSlice.visible = v; });
    bindLayer('lay-lobe',  v => { lobeGroup.visible = v; });
    bindLayer('lay-iso',   v => { showIso = v; });

    btnMute.addEventListener('click', () => {
        if (!isMuted) {
            savedGain = parseFloat(sGain.value) || 1.0;
            isMuted = true; btnMute.classList.add('muted'); btnMute.textContent = 'Muted';
            sGain.value = 0; vGain.textContent = '0.00'; send('gain', 0.0);
        } else {
            isMuted = false; btnMute.classList.remove('muted'); btnMute.textContent = 'Mute';
            sGain.value = savedGain; vGain.textContent = savedGain.toFixed(2); send('gain', savedGain);
        }
        updateSummaries();
    });
    document.getElementById('btn-reset-dsp').addEventListener('click', () => {
        Object.keys(localEditUntil).forEach(k => delete localEditUntil[k]);
        socket.emit('reset_params');
    });

    socket.on('connect', () => { statusChip.classList.remove('off'); statusText.textContent = 'LIVE'; });
    socket.on('disconnect', () => { statusChip.classList.add('off'); statusText.textContent = 'OFFLINE'; });

    socket.on('params_update', p => {
        const oriChanged  = p.orientation !== _lastOri;
        const spanChanged = Math.abs(p.array_span - _lastSpan) > 1e-6;
        const mhChanged   = (p.mount_height !== undefined) && Math.abs(p.mount_height - _lastMh) > 1e-6;

        currentOri = p.orientation;
        _lastOri = p.orientation;
        _lastSpan = p.array_span;
        if (p.mount_height !== undefined) {
            mountHeight = p.mount_height;
            _lastMh = p.mount_height;
        }

        document.getElementById('ori-v').classList.toggle('active', p.orientation === 'vertical');
        document.getElementById('ori-h').classList.toggle('active', p.orientation === 'horizontal');

        if (!isLocallyEditing('array_span')) { sSpan.value = p.array_span; vSpan.textContent = p.array_span.toFixed(2); }
        if (!isLocallyEditing('azimuth'))    { sAz.value = p.azimuth;      vAz.textContent = Math.round(p.azimuth); }
        if (!isLocallyEditing('elevation'))  { sEl.value = p.elevation;    vEl.textContent = Math.round(p.elevation); }
        if (!isLocallyEditing('focus_dist')) {
            const fv = p.focus_dist === 'inf' ? 8.0 : p.focus_dist;
            sFoc.value = fv; vFoc.textContent = p.focus_dist === 'inf' ? '∞' : `${p.focus_dist.toFixed(1)}m`;
        }
        if (!isLocallyEditing('beamwidth'))  { sBw.value   = p.beamwidth;  vBw.textContent   = p.beamwidth.toFixed(2); }
        if (!isLocallyEditing('gain'))       { sGain.value = p.gain;       vGain.textContent = p.gain.toFixed(2); }
        if (!isLocallyEditing('phase'))      { sPh.value   = p.phase;      vPh.textContent   = Math.round(p.phase); }
        if (p.mount_height !== undefined && !isLocallyEditing('mount_height')) {
            sMh.value = p.mount_height; vMh.textContent = p.mount_height.toFixed(2);
        }
        if (p.focus_mode && !isLocallyEditing('focus_mode')) {
            focusMode = p.focus_mode;
            document.querySelectorAll('#focus-mode-chips .chip').forEach(b => b.classList.toggle('active', b.dataset.fm === focusMode));
        }
        if (p.window_type && !isLocallyEditing('window_type')) {
            windowType = p.window_type;
            document.querySelectorAll('#win-chips .chip').forEach(b => b.classList.toggle('active', b.dataset.wt === windowType));
        }

        if (oriChanged || spanChanged || mhChanged) {
            rebuildArrayHardware(currentOri, p.array_span, mountHeight);
        }
        updateSummaries(); scheduleFieldUpdate();
    });

    socket.on('level_update', levels => {
        for (let i = 0; i < NUM_SPK; i++) {
            targetDb[i] = 20 * Math.log10(Math.max(levels[i], 1e-5));
        }
    });

    function updateMeters(dt) {
        const boostDb = METER_BOOSTS[meterBoostIdx];
        const floorDb = -54.0;
        const releaseRate = 38.0 * dt;
        const peakFallRate = 12.0 * dt;

        for (let i = 0; i < NUM_SPK; i++) {
            const incoming = targetDb[i];
            if (incoming >= displayDb[i]) {
                displayDb[i] = incoming;
            } else {
                displayDb[i] = Math.max(incoming, displayDb[i] - releaseRate);
            }

            if (displayDb[i] >= peakDb[i]) {
                peakDb[i] = displayDb[i];
            } else {
                peakDb[i] = Math.max(displayDb[i], peakDb[i] - peakFallRate);
            }

            const pct = Math.max(0, Math.min(1, (displayDb[i] + boostDb - floorDb) / -floorDb));
            const peakPct = Math.max(0, Math.min(1, (peakDb[i] + boostDb - floorDb) / -floorDb));

            mFills[i].style.clipPath = `inset(${(1 - pct) * 100}% 0 0 0)`;
            mPeaks[i].style.bottom = `${peakPct * 100}%`;
            mDbs[i].textContent = displayDb[i] <= floorDb + 0.5 ? '-∞' : `${displayDb[i].toFixed(0)}dB`;

            if (i < driverMats.length) {
                driverMats[i].emissive.setHex(0x38bdf8).multiplyScalar(Math.min(1.0, 0.1 + pct * 1.2));
            }
        }
    }

    function handleResize() {
        const w = container.clientWidth, h = container.clientHeight;
        if (!w || !h) return;
        renderer.setSize(w, h);
        labelRenderer.setSize(w, h);
        perspCam.aspect = w / h;
        perspCam.updateProjectionMatrix();
        if (camMode !== '3d') setCamMode(camMode);
    }
    new ResizeObserver(handleResize).observe(container);
    handleResize();

    rebuildArrayHardware(currentOri, parseFloat(sSpan.value), mountHeight);
    updateSummaries();
    updateEnergyField();

    let lastFrameTime = performance.now();
    function animate(now) {
        requestAnimationFrame(animate);
        const dt = Math.min(0.05, (now - lastFrameTime) / 1000);
        lastFrameTime = now;
        if (fieldDirty) {
            fieldDirty = false;
            updateEnergyField();
        }
        updateMeters(dt);
        controls.update();
        if (focusMarker.visible) {
            const fp = focusMarker.position;
            focusRing.lookAt(fp.x + lastBeamDir.x, fp.y + lastBeamDir.y, fp.z + lastBeamDir.z);
        }
        renderer.render(scene, activeCam);
        labelRenderer.render(scene, activeCam);
    }
    requestAnimationFrame(animate);
</script>
</body>
</html>
"""

# ---------------------------- Shared State ----------------------------
default_params = {
    'azimuth': 0.0,
    'elevation': 0.0,
    'gain': 1.0,
    'phase': 0.0,
    'beamwidth': 1.0,
    'focus_dist': float('inf'),
    'orientation': 'vertical',
    'array_span': 0.28,
    'mount_height': 2.0,
    'focus_mode': 'near_comp',
    'window_type': 'hann',
}

PARAM_BOUNDS = {
    'azimuth':      (-90.0,  90.0),
    'elevation':    (-60.0,  60.0),
    'gain':         (  0.0,   4.0),
    'phase':        (-180.0, 180.0),
    'beamwidth':    (  0.0,   1.0),
    'focus_dist':   (  0.1,   float('inf')),
    'array_span':   ( 0.05,   2.0),
    'mount_height': (  0.5,   4.0),
}
VALID_ORIENTATIONS = {'vertical', 'horizontal'}
VALID_FOCUS_MODES = {'standard', 'near_comp', 'super', 'const_bw'}
VALID_WINDOWS = {'hann', 'hamming', 'blackman', 'uniform'}

# ---------------------------- Debounced Atomic Persistence ----------------------------
state_file_lock = threading.Lock()
_save_timer = None


def load_state():
    if os.path.exists(Config.STATE_FILE):
        try:
            with open(Config.STATE_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if 'focus_dist' in data and data['focus_dist'] == 'inf':
                data['focus_dist'] = float('inf')
            merged = default_params.copy()
            merged.update({k: v for k, v in data.items() if k in default_params})
            return merged
        except Exception:
            pass
    return None


def _write_state_now(snapshot):
    tmp_path = f"{Config.STATE_FILE}.tmp"
    with state_file_lock:
        save_params = snapshot.copy()
        if math.isinf(save_params['focus_dist']):
            save_params['focus_dist'] = 'inf'
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(save_params, f, indent=2)
        os.replace(tmp_path, Config.STATE_FILE)


def schedule_save(params):
    global _save_timer
    snapshot = params.copy()
    with state_file_lock:
        if _save_timer is not None:
            _save_timer.cancel()
        _save_timer = threading.Timer(Config.SAVE_DEBOUNCE_SEC, _write_state_now, args=(snapshot,))
        _save_timer.daemon = True
        _save_timer.start()


def flush_save():
    global _save_timer
    with state_file_lock:
        if _save_timer is not None:
            _save_timer.cancel()
            _save_timer = None
    with param_lock:
        snapshot = beamforming_params.copy()
    _write_state_now(snapshot)


beamforming_params = load_state() or default_params.copy()
param_lock = threading.Lock()
engine = None

app = Flask(__name__)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')


def sync_engine_params():
    if engine is None:
        return
    with param_lock:
        p = beamforming_params
        engine.set_targets(
            p['azimuth'],
            p['elevation'],
            p['gain'],
            p['phase'],
            p['beamwidth'],
            p['focus_dist'],
            p['orientation'],
            p['array_span'],
            p['focus_mode'],
            p['window_type'],
        )


def serialize_params(p):
    out = p.copy()
    out['focus_dist'] = 'inf' if math.isinf(out['focus_dist']) else out['focus_dist']
    return out


@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE)


@socketio.on('connect')
def handle_connect():
    with param_lock:
        params = serialize_params(beamforming_params)
    emit('params_update', params)


@socketio.on('set_param')
def set_param(data):
    if not isinstance(data, dict):
        return
    key = data.get('key')
    value = data.get('value')
    if key not in beamforming_params:
        return

    clamped = False
    with param_lock:
        try:
            if key == 'orientation':
                if value not in VALID_ORIENTATIONS:
                    return
                beamforming_params[key] = value
            elif key == 'focus_mode':
                if value not in VALID_FOCUS_MODES:
                    return
                beamforming_params[key] = value
            elif key == 'window_type':
                if value not in VALID_WINDOWS:
                    return
                beamforming_params[key] = value
            elif key == 'focus_dist':
                fval = float('inf') if value == 'inf' else float(value)
                if math.isnan(fval):
                    return
                lo, _ = PARAM_BOUNDS['focus_dist']
                if fval < lo:
                    fval = lo
                    clamped = True
                beamforming_params[key] = fval
            else:
                fval = float(value)
                if math.isnan(fval):
                    return
                lo, hi = PARAM_BOUNDS[key]
                if fval < lo:
                    fval = lo
                    clamped = True
                elif fval > hi:
                    fval = hi
                    clamped = True
                beamforming_params[key] = fval
        except (TypeError, ValueError):
            return
        params = serialize_params(beamforming_params)
        snapshot = beamforming_params.copy()

    schedule_save(snapshot)
    sync_engine_params()
    emit('params_update', params, broadcast=True, include_self=False)
    if clamped:
        emit('params_update', params)


@socketio.on('reset_params')
def reset_params():
    with param_lock:
        beamforming_params.clear()
        beamforming_params.update(default_params)
        params = serialize_params(beamforming_params)
        snapshot = beamforming_params.copy()
    schedule_save(snapshot)
    sync_engine_params()
    emit('params_update', params, broadcast=True, include_self=True)


# ---------------------------- Main ----------------------------
def main():
    global engine
    parser = argparse.ArgumentParser()
    parser.add_argument('--dummy', action='store_true', help="Use internal 440 Hz sine generator")
    parser.add_argument('--host', default='0.0.0.0', help="Bind host (default: 0.0.0.0)")
    parser.add_argument('--port', type=int, default=5000, help="HTTP port (default: 5000)")
    args = parser.parse_args()

    engine = RustJackBeamformer(dummy_mode=args.dummy)
    sync_engine_params()
    engine.start()

    stop_event = threading.Event()

    def level_poller():
        while not stop_event.is_set():
            levels = engine.pop_latest_levels()
            if levels is not None:
                socketio.emit('level_update', list(levels))
            time.sleep(Config.LEVEL_SEND_INTERVAL)

    threading.Thread(target=level_poller, daemon=True).start()
    threading.Thread(
        target=lambda: socketio.run(app, host=args.host, port=args.port, debug=False, use_reloader=False),
        daemon=True,
    ).start()

    print(f"JACK client 'BeamShaper' (Rust DSP) running. GUI at http://localhost:{args.port}")
    try:
        signal.pause()
    except KeyboardInterrupt:
        print("\nShutdown.")
    finally:
        stop_event.set()
        flush_save()
        engine.stop()


if __name__ == "__main__":
    main()
