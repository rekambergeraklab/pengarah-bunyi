# BeamShaper (8-Channel Rust JACK + Python 3D Studio)

## Quick Start

1. Create and activate a Python virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install flask flask-socketio maturin
   ```

2. Build and install the Rust PyO3 extension (`beamshaper_dsp`) in release mode:
   ```bash
   maturin develop --release
   ```

3. Start JACK (or use PipeWire's JACK bridge) and launch the controller:
   ```bash
   # With internal 440 Hz test sine wave:
   python3 beamforming_controller.py --dummy

   # Or on PipeWire systems:
   pw-jack python3 beamforming_controller.py --dummy
   ```

4. Open `http://localhost:5000` in your browser and route `BeamShaper:in_1` / `out_1..out_8` in `qjackctl` or `qpwgraph`.
