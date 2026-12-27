// Voice chat between the two players. The sound goes straight from browser to browser
// (WebRTC); the game's WebSocket only carries the messages that set the call up.
//
// Each page that joins has a random `peer` id, so a reload or a second tab is a new caller.
//   join   I am in voice chat now (also sent again when the socket reconnects)
//   here   I am in voice chat too: White answers this, and "join", with an offer
//   offer / answer / ice   WebRTC set-up, tagged with the `call` they belong to
//   mute, leave
// Only White ever makes offers, so the two sides cannot call each other at once.

const CONNECT_TIMEOUT = 20000
const MAX_RETRIES = 2
const SPEAKING_LEVEL = 0.02
const randomId = () => Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("")
const $ = (id) => document.getElementById(id)

export class Voice {
    constructor({seat, t, send, httpsPort}) {
        Object.assign(this, {seat, t, send, httpsPort})
        this.other = seat === "white" ? "black" : "white"
        this.state = "idle"        // idle | asking | waiting | connecting | live | failed
        this.problem = ""          // string key shown while idle, e.g. after a denied microphone
        this.muted = false
        this.opponent = {joined: false, muted: false, online: false}
        this.remotePeer = null
        this.queue = Promise.resolve()
        if (!window.isSecureContext) this.blocked = "voice_insecure"
        else if (!window.RTCPeerConnection || !navigator.mediaDevices) this.blocked = "voice_unsupported"

        $("voice-join").addEventListener("click", () => this.state === "failed" ? this.tryAgain() : this.join())
        $("voice-mute").addEventListener("click", () => this.setMuted(!this.muted))
        $("voice-leave").addEventListener("click", () => this.leave())
        window.addEventListener("pagehide", () => this.leave())
        if (this.blocked === "voice_insecure" && httpsPort) {
            $("voice-secure").href = `https://${location.hostname}:${httpsPort}${location.pathname}`
        }
        this.show()
    }

    get joined() { return !["idle", "asking"].includes(this.state) }

    // ---- called by the game page

    setAvailable(available) { $("voice").hidden = !available }

    socketOpened() { if (this.joined) this.tell("join") }

    opponentOpenedPage() { if (this.joined) this.tell("here") } // so a new page knows someone is waiting

    setOpponentOnline(online) {
        this.opponent.online = online
        // A dropped socket does not end a call that still works.
        if (!online && this.state !== "live") this.opponentLeft()
    }

    receive(msg) {
        if (msg.type === "voice_config") {
            if (this.gotConfig) this.gotConfig(msg.ice_servers)
            return
        }
        // One at a time: an "ice" message must wait until the offer before it is applied.
        this.queue = this.queue.then(() => this.handle(msg)).catch((e) => console.warn("voice", e))
    }

    // ---- joining and leaving

    async join() {
        if (this.state !== "idle" || this.blocked) return
        this.setState("asking")
        const attempt = this.attempt = {}
        // Made during the click, which is what lets browsers play sound.
        this.audioContext = new AudioContext()
        this.speaker = new Audio()
        this.speaker.autoplay = true
        let mic
        try {
            mic = await navigator.mediaDevices.getUserMedia({
                audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true}})
        } catch (e) {
            if (this.attempt === attempt) this.stop(e.name === "NotAllowedError" ? "voice_denied" : "voice_no_mic")
            return
        }
        if (this.attempt !== attempt) return mic.getTracks().forEach((track) => track.stop())
        this.mic = mic
        mic.getAudioTracks()[0].onended = () => { this.leave(); this.problem = "voice_no_mic"; this.show() }
        this.iceServers = await this.fetchIceServers()
        if (this.attempt !== attempt) return
        this.peer = randomId()
        this.retries = 0
        this.setMuted(false)
        this.meters = {[this.seat]: this.meter(mic)}
        this.meterTimer = setInterval(() => this.showSpeaking(), 120)
        this.setState("waiting")
        this.tell("join")
    }

    fetchIceServers() {
        return new Promise((resolve) => {
            const timer = setTimeout(() => resolve([]), 8000)
            this.gotConfig = (servers) => { clearTimeout(timer); resolve(servers) }
            if (!this.send({type: "voice", kind: "config"})) this.gotConfig([])
        })
    }

    leave() {
        if (this.joined) this.tell("leave")
        if (this.state !== "idle") this.stop()
    }

    /** Release the microphone and forget the call. `problem` is a string key to show. */
    stop(problem = "") {
        this.attempt = null
        this.closeCall()
        clearInterval(this.meterTimer)
        if (this.mic) {
            for (const track of this.mic.getTracks()) { track.onended = null; track.stop() }
        }
        if (this.audioContext) this.audioContext.close()
        this.mic = this.audioContext = this.remotePeer = null
        this.meters = {}
        this.problem = problem
        this.setState("idle")
    }

    setMuted(muted) {
        this.muted = muted
        this.mic.getAudioTracks().forEach((track) => { track.enabled = !muted })
        if (this.joined) this.tell("mute")
        this.show()
    }

    // ---- messages

    tell(kind, data = {}) {
        this.send({type: "voice", kind, peer: this.peer, to: this.remotePeer || "", data: {muted: this.muted, ...data}})
    }

    async handle({color, kind, peer, to, data}) {
        if (color === this.seat) { // this player joined from another tab: the call moves there
            if (this.joined) this.stop()
            return
        }
        // "join" and "here" are for any page; the rest only for the page they name.
        const forEveryone = kind === "join" || kind === "here"
        if (kind === "leave") {
            if (!this.remotePeer || peer === this.remotePeer) this.opponentLeft()
            return
        }
        if (!forEveryone && this.joined && to && to !== this.peer) return
        this.opponent.joined = true
        this.opponent.muted = !!data.muted
        this.show()
        if (!this.joined) return

        if (forEveryone) {
            const working = this.pc && peer === this.remotePeer && !data.retry
            this.remotePeer = peer
            if (working) return
            if (this.seat === "white") await this.offer()
            else {
                if (this.state === "failed") this.retries = 0
                this.setState("connecting")
                this.startTimeout()
                this.tell("here")
            }
        } else if (kind === "offer" && this.seat === "black") {
            this.remotePeer = peer
            const pc = this.openCall(data.call)
            await pc.setRemoteDescription({type: "offer", sdp: data.sdp})
            await pc.setLocalDescription()
            if (pc === this.pc) this.tell("answer", {call: data.call, sdp: pc.localDescription.sdp})
        } else if (kind === "answer" && this.pc && data.call === this.call) {
            await this.pc.setRemoteDescription({type: "answer", sdp: data.sdp})
        } else if (kind === "ice" && this.pc && data.call === this.call) {
            for (const candidate of data.candidates || []) await this.pc.addIceCandidate(candidate)
        }
    }

    // ---- the call

    async offer() {
        const pc = this.openCall(randomId())
        await pc.setLocalDescription()
        if (pc === this.pc) this.tell("offer", {call: this.call, sdp: pc.localDescription.sdp})
    }

    openCall(id) {
        this.closeCall()
        this.call = id
        const pc = this.pc = new RTCPeerConnection({iceServers: this.iceServers})
        this.mic.getTracks().forEach((track) => pc.addTrack(track, this.mic))
        // Candidates come in bursts: collect them for a moment and send them together.
        let candidates = []
        pc.onicecandidate = ({candidate}) => {
            if (!candidate) return
            candidates.push(candidate.toJSON())
            if (candidates.length > 1) return
            setTimeout(() => {
                if (pc === this.pc) this.tell("ice", {call: id, candidates})
                candidates = []
            }, 100)
        }
        pc.ontrack = ({track}) => {
            const stream = new MediaStream([track])
            this.speaker.srcObject = stream
            this.speaker.play().catch(() => {
                document.addEventListener("pointerdown", () => this.speaker.play().catch(() => {}), {once: true})
            })
            this.meters[this.other] = this.meter(stream)
        }
        pc.onconnectionstatechange = () => {
            if (pc !== this.pc) return
            if (pc.connectionState === "connected") {
                clearTimeout(this.timeout)
                this.retries = 0
                this.setState("live")
                this.tell("mute")
            } else if (pc.connectionState === "failed") this.callFailed()
        }
        this.setState("connecting")
        this.startTimeout()
        return pc
    }

    startTimeout() {
        clearTimeout(this.timeout)
        this.timeout = setTimeout(() => this.callFailed(), CONNECT_TIMEOUT)
    }

    closeCall() {
        clearTimeout(this.timeout)
        if (this.pc) this.pc.close()
        this.pc = this.call = null
        if (this.speaker) this.speaker.srcObject = null
        if (this.meters) delete this.meters[this.other]
    }

    async callFailed() {
        this.closeCall()
        if (!this.opponent.online) return this.opponentLeft()
        if (this.retries++ < MAX_RETRIES) return this.callAgain()
        this.setState("failed")
    }

    tryAgain() {
        this.retries = 0
        this.callAgain()
    }

    async callAgain() {
        this.iceServers = await this.fetchIceServers() // relay passwords expire
        if (!this.joined || this.pc) return
        if (this.seat === "white" && this.remotePeer) return this.offer()
        this.setState("connecting")
        this.startTimeout()
        this.tell("here", {retry: true})
    }

    opponentLeft() {
        this.opponent.joined = false
        this.remotePeer = null
        this.closeCall()
        if (this.joined) this.setState("waiting")
        else this.show()
    }

    // ---- what the player sees

    setState(state) {
        this.state = state
        if (state !== "idle") this.problem = ""
        this.show()
    }

    text() {
        if (this.blocked) return this.blocked
        if (this.state === "idle") return this.problem || (this.opponent.joined ? "voice_invited" : "voice_idle")
        if (this.state === "live") return this.muted ? "voice_muted" : this.opponent.muted ? "voice_opp_muted" : "voice_live"
        return "voice_" + this.state
    }

    show() {
        const text = this.t(this.text())
        if ($("voice-text").textContent !== text) $("voice-text").textContent = text
        $("voice").dataset.state = this.state
        const invited = !this.blocked && this.state === "idle" && this.opponent.joined
        $("voice").classList.toggle("invited", invited)
        $("voice").classList.toggle("muted", this.joined && this.muted)
        $("voice-join").hidden = !!this.blocked || !["idle", "failed"].includes(this.state)
        $("voice-join").textContent = this.t(this.state === "failed" ? "voice_retry" : "voice_join")
        $("voice-join").classList.toggle("primary", invited)
        $("voice-secure").hidden = !(this.blocked === "voice_insecure" && this.httpsPort)
        $("voice-mute").hidden = !this.joined
        $("voice-mute").textContent = this.t(this.muted ? "voice_unmute" : "voice_mute")
        $("voice-mute").setAttribute("aria-pressed", String(this.muted))
        $("voice-leave").hidden = this.state === "idle"
        this.showSpeaking()
    }

    /** A microphone beside each player who is in voice chat, green while they speak. */
    showSpeaking() {
        for (const bar of document.querySelectorAll(".player-bar")) {
            const color = bar.dataset.color
            const mine = color === this.seat
            const mark = bar.querySelector(".voice-mark")
            const muted = mine ? this.muted : this.opponent.muted
            mark.toggleAttribute("hidden", !color || !(mine ? this.joined : this.opponent.joined))
            mark.classList.toggle("muted", muted)
            const meter = this.meters && this.meters[color]
            mark.classList.toggle("speaking", !!meter && !muted && meter() > SPEAKING_LEVEL)
        }
    }

    /** Returns a function that measures how loud `stream` is now (0 to 1). */
    meter(stream) {
        const analyser = this.audioContext.createAnalyser()
        analyser.fftSize = 512
        const source = this.audioContext.createMediaStreamSource(stream)
        source.connect(analyser)
        const samples = new Float32Array(analyser.fftSize)
        return () => {
            void source // keep it alive as long as the meter
            analyser.getFloatTimeDomainData(samples)
            return Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length)
        }
    }
}
