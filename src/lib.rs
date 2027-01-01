use jack::{
    AsyncClient, AudioIn, AudioOut, Client, ClientOptions, Control, Port, ProcessHandler,
    ProcessScope,
};
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use rtrb::{Consumer, Producer, RingBuffer};
use std::f32::consts::PI;
use std::sync::Mutex;

const NUM_CH: usize = 8;
const SOUND_SPEED: f32 = 343.0;
const DELAY_BUF_LEN: usize = 4096;
const DELAY_BUF_MASK: usize = DELAY_BUF_LEN - 1;
const HILBERT_HALF: usize = 15;
const HILBERT_BUF_LEN: usize = 64;
const HILBERT_BUF_MASK: usize = HILBERT_BUF_LEN - 1;
const CBW_CROSSOVER_HZ: f32 = 1800.0;

#[derive(Clone, Copy, PartialEq)]
enum Orientation {
    Vertical,
    Horizontal,
}

#[derive(Clone, Copy, PartialEq)]
enum FocusMode {
    Standard,
    NearFieldComp,
    SuperFocus,
    ConstBeamwidth,
}

#[derive(Clone, Copy, PartialEq)]
enum WindowType {
    Hann,
    Hamming,
    Blackman,
    Uniform,
}

#[derive(Clone, Copy)]
struct TargetParams {
    azimuth_deg: f32,
    elevation_deg: f32,
    gain: f32,
    phase_deg: f32,
    beamwidth: f32,
    focus_dist: f32,
    orientation: Orientation,
    array_span: f32,
    focus_mode: FocusMode,
    window_type: WindowType,
}

impl Default for TargetParams {
    fn default() -> Self {
        Self {
            azimuth_deg: 0.0,
            elevation_deg: 0.0,
            gain: 1.0,
            phase_deg: 0.0,
            beamwidth: 1.0,
            focus_dist: f32::INFINITY,
            orientation: Orientation::Vertical,
            array_span: 0.28,
            focus_mode: FocusMode::NearFieldComp,
            window_type: WindowType::Hann,
        }
    }
}

struct BeamformerProcessHandler {
    in_port: Port<AudioIn>,
    out_ports: [Port<AudioOut>; NUM_CH],
    param_rx: Consumer<TargetParams>,
    level_tx: Producer<[f32; NUM_CH]>,

    sample_rate: f32,
    smooth_alpha: f32,
    cbw_lp_alpha: f32,
    dummy_mode: bool,
    dummy_phase: f32,

    // Target DSP values
    target_delays: [f32; NUM_CH],
    target_weights_lf: [f32; NUM_CH],
    target_weights_hf: [f32; NUM_CH],
    target_gain: f32,
    target_cos_ph: f32,
    target_sin_ph: f32,

    // Smoothed current DSP values
    cur_delays: [f32; NUM_CH],
    cur_weights_lf: [f32; NUM_CH],
    cur_weights_hf: [f32; NUM_CH],
    cur_gain: f32,
    cur_cos_ph: f32,
    cur_sin_ph: f32,

    // 1-pole crossover state per channel (zero-latency phase-coherent LF + HF = x)
    lp_state: [f32; NUM_CH],

    // Preallocated audio buffers (zero heap allocations in process callback)
    hilbert_coeffs: [f32; (HILBERT_HALF + 1) / 2],
    hilbert_buf: [f32; HILBERT_BUF_LEN],
    hilbert_write: usize,

    delay_buf: [f32; DELAY_BUF_LEN],
    delay_write: usize,
}

impl BeamformerProcessHandler {
    fn new(
        in_port: Port<AudioIn>,
        out_ports: [Port<AudioOut>; NUM_CH],
        param_rx: Consumer<TargetParams>,
        level_tx: Producer<[f32; NUM_CH]>,
        sample_rate: f32,
        dummy_mode: bool,
        initial: TargetParams,
    ) -> Self {
        let mut hilbert_coeffs = [0.0f32; (HILBERT_HALF + 1) / 2];
        for (idx, coeff) in hilbert_coeffs.iter_mut().enumerate() {
            let k = (2 * idx + 1) as f32;
            let win = 0.5 * (1.0 + (PI * k / (HILBERT_HALF as f32 + 1.0)).cos());
            *coeff = (2.0 / (PI * k)) * win;
        }

        let sr = sample_rate.max(1.0);
        let smooth_alpha = 1.0 - (-1.0 / (0.015 * sr)).exp();
        let cbw_lp_alpha = 1.0 - (-2.0 * PI * CBW_CROSSOVER_HZ / sr).exp();

        let mut handler = Self {
            in_port,
            out_ports,
            param_rx,
            level_tx,
            sample_rate: sr,
            smooth_alpha,
            cbw_lp_alpha,
            dummy_mode,
            dummy_phase: 0.0,
            target_delays: [1.0; NUM_CH],
            target_weights_lf: [1.0; NUM_CH],
            target_weights_hf: [1.0; NUM_CH],
            target_gain: 1.0,
            target_cos_ph: 1.0,
            target_sin_ph: 0.0,
            cur_delays: [1.0; NUM_CH],
            cur_weights_lf: [1.0; NUM_CH],
            cur_weights_hf: [1.0; NUM_CH],
            cur_gain: 1.0,
            cur_cos_ph: 1.0,
            cur_sin_ph: 0.0,
            lp_state: [0.0; NUM_CH],
            hilbert_coeffs,
            hilbert_buf: [0.0; HILBERT_BUF_LEN],
            hilbert_write: 0,
            delay_buf: [0.0; DELAY_BUF_LEN],
            delay_write: 0,
        };
        handler.apply_targets(initial);
        handler.cur_delays = handler.target_delays;
        handler.cur_weights_lf = handler.target_weights_lf;
        handler.cur_weights_hf = handler.target_weights_hf;
        handler.cur_gain = handler.target_gain;
        handler.cur_cos_ph = handler.target_cos_ph;
        handler.cur_sin_ph = handler.target_sin_ph;
        handler
    }

    fn window_value(wt: WindowType, i: usize) -> f32 {
        let u = i as f32 / (NUM_CH - 1) as f32;
        match wt {
            WindowType::Uniform => 1.0,
            WindowType::Hann => 0.5 - 0.5 * (2.0 * PI * u).cos(),
            WindowType::Hamming => 0.54 - 0.46 * (2.0 * PI * u).cos(),
            WindowType::Blackman => {
                0.42 - 0.5 * (2.0 * PI * u).cos() + 0.08 * (4.0 * PI * u).cos()
            }
        }
    }

    fn apply_targets(&mut self, p: TargetParams) {
        let az = p.azimuth_deg.to_radians();
        let el = p.elevation_deg.to_radians();
        let dx = el.cos() * az.cos();
        let dy = el.cos() * az.sin();
        let dz = el.sin();

        let span = p.array_span.clamp(0.05, 2.0);
        let step = span / (NUM_CH - 1) as f32;
        let far = !p.focus_dist.is_finite() || p.focus_dist >= 8.0;
        let fv = p.focus_dist.max(0.1);
        let bw = p.beamwidth.clamp(0.0, 1.0);

        let mut taus = [0.0f32; NUM_CH];
        let mut min_tau = f32::INFINITY;
        let mut w_lf = [0.0f32; NUM_CH];
        let mut w_hf = [0.0f32; NUM_CH];

        for i in 0..NUM_CH {
            let c = i as f32 * step - span * 0.5;
            let (py, pz) = match p.orientation {
                Orientation::Horizontal => (c, 0.0),
                Orientation::Vertical => (0.0, c),
            };

            let (t, dist_comp) = if far {
                ((py * dy + pz * dz) / SOUND_SPEED, 1.0)
            } else {
                let rx = -dx * fv;
                let ry = py - dy * fv;
                let rz = pz - dz * fv;
                let r = (rx * rx + ry * ry + rz * rz).sqrt();
                (-(r - fv) / SOUND_SPEED, (r / fv).clamp(0.5, 2.5))
            };
            taus[i] = t;
            if t < min_tau {
                min_tau = t;
            }

            // Base apodization window blended by beamwidth
            let win = Self::window_value(p.window_type, i);
            let base_w = if bw >= 1.0 { 1.0 } else { bw + (1.0 - bw) * win };

            // Normalized position from array center (-1.0 .. +1.0)
            let norm_pos = (2.0 * i as f32 / (NUM_CH - 1) as f32) - 1.0;

            match p.focus_mode {
                FocusMode::Standard => {
                    w_lf[i] = base_w;
                    w_hf[i] = base_w;
                }
                FocusMode::NearFieldComp => {
                    // 1/r amplitude compensation for equal wavefront pressure at focal point
                    let w = base_w * dist_comp;
                    w_lf[i] = w;
                    w_hf[i] = w;
                }
                FocusMode::SuperFocus => {
                    // 1/r compensation + edge boost to narrow the focal spot
                    let edge_boost = 0.65 + 0.85 * norm_pos * norm_pos;
                    let w = base_w * dist_comp * edge_boost;
                    w_lf[i] = w;
                    w_hf[i] = w;
                }
                FocusMode::ConstBeamwidth => {
                    // LF uses full aperture; HF uses tight Gaussian center taper
                    let hf_taper = (-3.2 * norm_pos * norm_pos).exp();
                    w_lf[i] = base_w * dist_comp;
                    w_hf[i] = base_w * dist_comp * hf_taper;
                }
            }
        }

        // Normalize weights so peak driver gain stays consistent across modes
        let max_lf = w_lf.iter().copied().fold(1e-6f32, f32::max);
        let max_hf = w_hf.iter().copied().fold(1e-6f32, f32::max);
        for i in 0..NUM_CH {
            self.target_weights_lf[i] = w_lf[i] / max_lf;
            self.target_weights_hf[i] = w_hf[i] / max_hf;
        }

        let max_delay = (DELAY_BUF_LEN - 4) as f32;
        for i in 0..NUM_CH {
            let d_samples = ((taus[i] - min_tau) * self.sample_rate) + 1.0;
            self.target_delays[i] = d_samples.clamp(1.0, max_delay);
        }

        self.target_gain = p.gain.clamp(0.0, 4.0);
        let ph = p.phase_deg.to_radians();
        self.target_cos_ph = ph.cos();
        self.target_sin_ph = ph.sin();
    }

    #[inline(always)]
    fn read_cubic(delay_buf: &[f32; DELAY_BUF_LEN], w: usize, delay_samples: f32) -> f32 {
        let d_int = delay_samples.floor() as usize;
        let frac = delay_samples - d_int as f32;

        let y0 = delay_buf[(w + DELAY_BUF_LEN - (d_int - 1)) & DELAY_BUF_MASK];
        let y1 = delay_buf[(w + DELAY_BUF_LEN - d_int) & DELAY_BUF_MASK];
        let y2 = delay_buf[(w + DELAY_BUF_LEN - (d_int + 1)) & DELAY_BUF_MASK];
        let y3 = delay_buf[(w + DELAY_BUF_LEN - (d_int + 2)) & DELAY_BUF_MASK];

        let c0 = y1;
        let c1 = 0.5 * (y2 - y0);
        let c2 = y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3;
        let c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2);
        ((c3 * frac + c2) * frac + c1) * frac + c0
    }
}

impl ProcessHandler for BeamformerProcessHandler {
    fn process(&mut self, _: &Client, ps: &ProcessScope) -> Control {
        let mut latest = None;
        while let Ok(p) = self.param_rx.pop() {
            latest = Some(p);
        }
        if let Some(p) = latest {
            self.apply_targets(p);
        }

        let n_frames = ps.n_frames() as usize;
        let in_slice = self.in_port.as_slice(ps);
        let out_slices: [&mut [f32]; NUM_CH] =
            self.out_ports.each_mut().map(|port| port.as_mut_slice(ps));

        let a = self.smooth_alpha;
        let lp_a = self.cbw_lp_alpha;
        let phase_inc = 2.0 * PI * 440.0 / self.sample_rate;
        let mut peaks = [0.0f32; NUM_CH];

        for n in 0..n_frames {
            let x = if self.dummy_mode {
                let s = 0.5 * self.dummy_phase.sin();
                self.dummy_phase += phase_inc;
                if self.dummy_phase >= 2.0 * PI {
                    self.dummy_phase -= 2.0 * PI;
                }
                s
            } else {
                in_slice[n]
            };

            // Broadband Hilbert phase rotation
            self.hilbert_buf[self.hilbert_write] = x;
            let center = (self.hilbert_write + HILBERT_BUF_LEN - HILBERT_HALF) & HILBERT_BUF_MASK;
            let real_part = self.hilbert_buf[center];
            let mut imag_part = 0.0f32;
            for (idx, &coeff) in self.hilbert_coeffs.iter().enumerate() {
                let k = 2 * idx + 1;
                let past = self.hilbert_buf[(center + HILBERT_BUF_LEN - k) & HILBERT_BUF_MASK];
                let future = self.hilbert_buf[(center + k) & HILBERT_BUF_MASK];
                imag_part += coeff * (past - future);
            }
            self.hilbert_write = (self.hilbert_write + 1) & HILBERT_BUF_MASK;

            self.cur_cos_ph += a * (self.target_cos_ph - self.cur_cos_ph);
            self.cur_sin_ph += a * (self.target_sin_ph - self.cur_sin_ph);
            self.cur_gain += a * (self.target_gain - self.cur_gain);

            let shifted = real_part * self.cur_cos_ph - imag_part * self.cur_sin_ph;
            self.delay_buf[self.delay_write] = shifted;

            for ch in 0..NUM_CH {
                self.cur_delays[ch] += a * (self.target_delays[ch] - self.cur_delays[ch]);
                self.cur_weights_lf[ch] +=
                    a * (self.target_weights_lf[ch] - self.cur_weights_lf[ch]);
                self.cur_weights_hf[ch] +=
                    a * (self.target_weights_hf[ch] - self.cur_weights_hf[ch]);

                let delayed =
                    Self::read_cubic(&self.delay_buf, self.delay_write, self.cur_delays[ch]);

                // 2-band phase-coherent weighting (identical when LF == HF)
                self.lp_state[ch] += lp_a * (delayed - self.lp_state[ch]);
                let lf = self.lp_state[ch];
                let hf = delayed - lf;

                let out =
                    (lf * self.cur_weights_lf[ch] + hf * self.cur_weights_hf[ch]) * self.cur_gain;
                out_slices[ch][n] = out;

                let abs_out = out.abs();
                if abs_out > peaks[ch] {
                    peaks[ch] = abs_out;
                }
            }

            self.delay_write = (self.delay_write + 1) & DELAY_BUF_MASK;
        }

        let _ = self.level_tx.push(peaks);
        Control::Continue
    }
}

struct RunningState {
    active_client: AsyncClient<(), BeamformerProcessHandler>,
    param_tx: Producer<TargetParams>,
    level_rx: Consumer<[f32; NUM_CH]>,
}

#[pyclass]
pub struct RustJackBeamformer {
    dummy_mode: bool,
    last_params: Mutex<TargetParams>,
    running: Mutex<Option<RunningState>>,
}

#[pymethods]
impl RustJackBeamformer {
    #[new]
    #[pyo3(signature = (dummy_mode = false))]
    fn new(dummy_mode: bool) -> Self {
        Self {
            dummy_mode,
            last_params: Mutex::new(TargetParams::default()),
            running: Mutex::new(None),
        }
    }

    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (azimuth, elevation, gain, phase, beamwidth, focus_dist, orientation, array_span, focus_mode = "near_comp", window_type = "hann"))]
    fn set_targets(
        &self,
        azimuth: f32,
        elevation: f32,
        gain: f32,
        phase: f32,
        beamwidth: f32,
        focus_dist: f32,
        orientation: &str,
        array_span: f32,
        focus_mode: &str,
        window_type: &str,
    ) -> PyResult<()> {
        let ori = match orientation {
            "horizontal" => Orientation::Horizontal,
            _ => Orientation::Vertical,
        };
        let fm = match focus_mode {
            "standard" => FocusMode::Standard,
            "super" => FocusMode::SuperFocus,
            "const_bw" => FocusMode::ConstBeamwidth,
            _ => FocusMode::NearFieldComp,
        };
        let wt = match window_type {
            "hamming" => WindowType::Hamming,
            "blackman" => WindowType::Blackman,
            "uniform" => WindowType::Uniform,
            _ => WindowType::Hann,
        };

        let params = TargetParams {
            azimuth_deg: azimuth,
            elevation_deg: elevation,
            gain,
            phase_deg: phase,
            beamwidth,
            focus_dist,
            orientation: ori,
            array_span,
            focus_mode: fm,
            window_type: wt,
        };

        if let Ok(mut last) = self.last_params.lock() {
            *last = params;
        }
        if let Ok(mut guard) = self.running.lock() {
            if let Some(state) = guard.as_mut() {
                let _ = state.param_tx.push(params);
            }
        }
        Ok(())
    }

    fn start(&self) -> PyResult<()> {
        let mut guard = self
            .running
            .lock()
            .map_err(|_| PyRuntimeError::new_err("Engine lock poisoned"))?;
        if guard.is_some() {
            return Ok(());
        }

        let (client, _status) = Client::new("BeamShaper", ClientOptions::NO_START_SERVER)
            .map_err(|e| PyRuntimeError::new_err(format!("Failed to open JACK client: {e}")))?;

        let sample_rate = client.sample_rate() as f32;
        let in_port = client
            .register_port("in_1", AudioIn::default())
            .map_err(|e| PyRuntimeError::new_err(format!("Failed to register in_1: {e}")))?;

        let mut out_vec = Vec::with_capacity(NUM_CH);
        for i in 0..NUM_CH {
            let port = client
                .register_port(&format!("out_{}", i + 1), AudioOut::default())
                .map_err(|e| {
                    PyRuntimeError::new_err(format!("Failed to register out_{}: {e}", i + 1))
                })?;
            out_vec.push(port);
        }
        let out_ports: [Port<AudioOut>; NUM_CH] = out_vec
            .try_into()
            .map_err(|_| PyRuntimeError::new_err("Output port count mismatch"))?;

        let (param_tx, param_rx) = RingBuffer::<TargetParams>::new(64);
        let (level_tx, level_rx) = RingBuffer::<[f32; NUM_CH]>::new(64);

        let initial = self.last_params.lock().map(|g| *g).unwrap_or_default();
        let handler = BeamformerProcessHandler::new(
            in_port,
            out_ports,
            param_rx,
            level_tx,
            sample_rate,
            self.dummy_mode,
            initial,
        );

        let active_client = client
            .activate_async((), handler)
            .map_err(|e| PyRuntimeError::new_err(format!("Failed to activate JACK client: {e}")))?;

        *guard = Some(RunningState {
            active_client,
            param_tx,
            level_rx,
        });
        Ok(())
    }

    fn stop(&self) -> PyResult<()> {
        if let Ok(mut guard) = self.running.lock() {
            if let Some(state) = guard.take() {
                let _ = state.active_client.deactivate();
            }
        }
        Ok(())
    }

    fn pop_latest_levels(&self) -> Option<Vec<f32>> {
        let mut guard = self.running.lock().ok()?;
        let state = guard.as_mut()?;
        let mut latest = None;
        while let Ok(levels) = state.level_rx.pop() {
            latest = Some(levels);
        }
        latest.map(|arr| arr.to_vec())
    }
}

impl Drop for RustJackBeamformer {
    fn drop(&mut self) {
        let _ = self.stop();
    }
}

#[pymodule]
fn beamshaper_dsp(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<RustJackBeamformer>()?;
    Ok(())
}
