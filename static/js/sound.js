// Move and capture sounds, made in the browser with Web Audio (no sound files).
// Browsers only allow sound after the visitor has touched the page, so the audio
// starts on the first tap, click or key press; sounds before that are skipped.

const KEY = "chess.sound"
// Each knock: start (s), loudness, wooden tones as [frequency (Hz), loudness, fade time (s)],
// and the loudness of the short click when the pieces touch.
const SOUNDS = {
    // a wooden piece set down on the board
    move: {length: 0.22, knocks: [
        {at: 0, gain: 0.55, tones: [[210, 0.9, 0.045], [540, 0.7, 0.03], [1180, 0.35, 0.014]], click: 0.35},
    ]},
    // a sharp clack of piece against piece, then a heavier landing
    capture: {length: 0.38, knocks: [
        {at: 0, gain: 0.6, tones: [[820, 0.6, 0.022], [1730, 0.6, 0.016], [2900, 0.3, 0.009]], click: 0.7},
        {at: 0.085, gain: 0.85, tones: [[165, 1, 0.06], [430, 0.8, 0.04], [960, 0.4, 0.018]], click: 0.4},
    ]},
}

/** The samples of one sound, as a Float32Array. */
export function synthesize(name, rate) {
    const {length, knocks} = SOUNDS[name]
    const out = new Float32Array(Math.ceil(length * rate))
    for (const {at, gain, tones, click} of knocks) {
        const first = Math.round(at * rate)
        let noise = 0
        for (let i = first; i < out.length; i++) {
            const time = (i - first) / rate
            let v = 0
            for (const [freq, level, fade] of tones) v += level * Math.sin(2 * Math.PI * freq * time) * Math.exp(-time / fade)
            noise += 0.45 * (Math.random() * 2 - 1 - noise) // softened noise
            v += click * noise * Math.exp(-time / 0.004)
            out[i] += gain * v * Math.min(1, time / 0.0008) // tiny fade-in: no digital pop
        }
    }
    return out.map((v) => Math.tanh(v)) // keeps the peaks from clipping
}

class BoardSounds {
    constructor() {
        this.context = null
        this.buffers = {}
        this.on = true
        try { this.on = localStorage.getItem(KEY) !== "off" } catch {}
        // Every time, not once: phones pause the audio after a call or a locked screen.
        const unlock = () => this.unlock()
        for (const type of ["pointerup", "click", "keydown"]) window.addEventListener(type, unlock, {capture: true, passive: true})
    }

    unlock() {
        const AudioContext = window.AudioContext || window.webkitAudioContext
        if (!this.on || !AudioContext) return
        if (!this.context) {
            this.context = new AudioContext()
            for (const name of Object.keys(SOUNDS)) {
                const samples = synthesize(name, this.context.sampleRate)
                this.buffers[name] = this.context.createBuffer(1, samples.length, this.context.sampleRate)
                this.buffers[name].getChannelData(0).set(samples)
            }
        }
        if (this.context.state !== "running") this.context.resume().catch(() => {})
    }

    setOn(on) {
        this.on = on
        try { localStorage.setItem(KEY, on ? "on" : "off") } catch {}
        this.unlock()
    }

    /** Play "move" or "capture" after `delay` ms, when the piece touches the board. */
    play(name, delay = 0) {
        setTimeout(() => {
            if (!this.on || !this.context || this.context.state !== "running") return
            const source = this.context.createBufferSource()
            source.buffer = this.buffers[name]
            source.playbackRate.value = 0.95 + Math.random() * 0.1 // no two moves sound identical
            source.connect(this.context.destination)
            source.start()
        }, delay)
    }
}

export const sounds = new BoardSounds()
