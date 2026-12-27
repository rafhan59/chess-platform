// Live game page. The server is the authority: this file draws the board, collects
// move input and sends moves over the WebSocket. Your own move is shown at once
// (optimistically) and rolled back if the server rejects it.
import {Chess} from "/static/vendor/chess.js/chess.js"
import {showGameOverBanner} from "/static/js/effects.js"
import {Board2D} from "/static/js/board2d.js"
import {sounds} from "/static/js/sound.js"
import {Voice} from "/static/js/voice.js"

const ids = JSON.parse(document.getElementById("game-ids").textContent)
const T = JSON.parse(document.getElementById("js-strings").textContent)
/** Translated string `key`, with {name} placeholders filled from `vars`. */
const reason = (s) => T["term_" + s.termination] || s.termination_label
const t = (key, vars = {}) => (T[key] || key).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? "")
const seat = ids.seat // "white" | "black"
const $ = (id) => document.getElementById(id)

let state = null          // last authoritative state from the server
let ws = null
let retry = 0
let orientation = seat
let pendingMove = false
let soundedPly = 0        // the last move (by ply) that made its sound here
let opponentOnline = false
let offlineTimer = null
let clock = null          // {white_ms, black_ms, running, at}: `at` = performance.now() on receipt
let flagSent = false
let board = null
let mode = null
const look = {piece_set: ids.pieceSet || "wood", board_style: ids.boardStyle || "classic"}

const voice = new Voice({seat, t, send, httpsPort: ids.httpsPort})

// ------------------------------------------------------------------ board (3D with 2D fallback)

async function createBoard(wanted) {
    const holder = $("board")
    if (board && board.destroy) board.destroy()
    holder.replaceChildren()
    let made = null
    if (wanted === "3d") {
        try {
            const {Board3D, webglAvailable} = await import("/static/js/board3d.js")
            if (webglAvailable()) made = new Board3D(holder, {orientation, look})
        } catch (e) {
            console.warn("3D board unavailable, using 2D", e)
        }
    }
    mode = made ? "3d" : "2d"
    holder.className = `board board-${mode}`
    board = made || new Board2D(holder, {orientation})
    window.chessBoard = board // handy for debugging and browser tests
    applyLook()
    $("view-btn").textContent = mode === "3d" ? t("board_2d") : t("board_3d")
    $("reset-view-btn").hidden = mode !== "3d"
    try { localStorage.setItem("chess.boardMode", mode) } catch {}
    if (state) render(state, false)
}

// ------------------------------------------------------------------ socket

function connect() {
    const scheme = location.protocol === "https:" ? "wss" : "ws"
    ws = new WebSocket(`${scheme}://${location.host}/ws/game/${ids.gameId}/`)
    setConn("connecting")
    ws.onopen = () => { retry = 0; setConn("online"); voice.socketOpened() }
    ws.onmessage = (e) => handle(JSON.parse(e.data))
    ws.onclose = (e) => {
        setConn("offline")
        board && board.disableInput()
        if (e.code === 4403 || e.code === 4404) {
            setStatus(t("no_access"))
            return
        }
        const delay = Math.min(10000, 500 * 2 ** retry++)
        setTimeout(connect, delay)
    }
}

function send(msg) {
    if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(msg))
        return true
    }
    return false
}

function handle(msg) {
    switch (msg.type) {
        case "game_state":
        case "game_started":
        case "move_made":
        case "game_over": {
            pendingMove = false
            const previous = state
            const captured = msg.type === "move_made" && wasCapture(previous, msg.move)
            const isNewMove = msg.type === "move_made" && msg.move && msg.move.ply > soundedPly
            state = msg
            setClock(msg) // only fresh server snapshots restart the local countdown
            const landing = render(msg, msg.type === "move_made")
            if (isNewMove) playMoveSound(captured, landing)
            soundedPly = msg.ply
            // Banner only for a game that ends while this page is open, not on reloads.
            if (msg.status === "completed" && previous && previous.status !== "completed") {
                setTimeout(() => showBanner(msg), captured ? 900 : 350)
            }
            break
        }
        case "style_changed":
            setLook(msg)
            break
        case "game_cancelled":
            setStatus(t("cancelled"))
            board.disableInput()
            break
        case "player_connected":
        case "player_present":
        case "player_disconnected":
            if (msg.color !== seat) {
                setOpponentOnline(msg.type !== "player_disconnected")
                if (msg.type === "player_connected") voice.opponentOpenedPage()
            }
            break
        case "voice":
        case "voice_config":
            voice.receive(msg)
            break
        case "error":
            pendingMove = false
            flash(T["err_" + msg.code] || msg.message)
            if (state) soundedPly = state.ply
            if (state) render(state, false) // roll back any optimistic piece move
            break
    }
}

// The opponent only shows as offline if they stay gone for a moment: closing one of
// two tabs, or a page reload, sends "disconnected" just before "present".
function setOpponentOnline(online) {
    clearTimeout(offlineTimer)
    if (online) {
        opponentOnline = true
        voice.setOpponentOnline(true)
        if (state) renderPlayers(state)
        return
    }
    offlineTimer = setTimeout(() => {
        opponentOnline = false
        voice.setOpponentOnline(false)
        if (state) renderPlayers(state)
        if (state && state.status === "active") flash(t("opponent_dropped"))
    }, 1500)
}

// ------------------------------------------------------------------ clocks

function setClock(s) {
    clock = s.clock ? {...s.clock, at: performance.now()} : null
    flagSent = false
    renderClocks()
}

function clockLeft(color) {
    if (!clock) return null
    let ms = clock[color + "_ms"]
    if (clock.running === color && state && state.status === "active") ms -= performance.now() - clock.at
    return Math.max(0, ms)
}

function formatClock(ms) {
    if (ms < 10000) return (Math.floor(ms / 100) / 10).toFixed(1) // 9.8
    const total = Math.ceil(ms / 1000)
    const h = Math.floor(total / 3600), m = Math.floor(total / 60) % 60, sec = String(total % 60).padStart(2, "0")
    return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`
}

function renderClocks() {
    for (const color of ["white", "black"]) {
        const el = playerBar(color).querySelector(".clock")
        const ms = clockLeft(color)
        el.textContent = ms === null ? "" : formatClock(ms)
        el.classList.toggle("running", !!clock && clock.running === color && state && state.status === "active")
        el.classList.toggle("low", ms !== null && ms < 20000)
    }
    // Our display reached zero: ask the server to check (it decides, using its own clock).
    if (clock && clock.running && state && state.status === "active" && !flagSent && clockLeft(clock.running) <= 0) {
        flagSent = send({type: "flag"})
    }
}

setInterval(() => { if (clock && clock.running) renderClocks() }, 100)

// ------------------------------------------------------------------ board look (creator picks)

function setLook(s) {
    let changed = false
    for (const k of ["piece_set", "board_style"]) {
        if (s[k] && s[k] !== look[k]) { look[k] = s[k]; changed = true }
    }
    if (changed) applyLook()
}

function applyLook() {
    $("board").dataset.boardStyle = look.board_style
    if (board && board.setLook) board.setLook(look)
    for (const k of ["piece_set", "board_style"]) {
        const input = document.querySelector(`input[name="${k}"][value="${look[k]}"]`)
        if (input) input.checked = true
    }
}

document.querySelectorAll('#look-card input[type="radio"]').forEach((input) => {
    input.addEventListener("change", () => {
        if (!send({type: "set_style", [input.name]: input.value})) flash(t("not_connected"))
    })
})

// ------------------------------------------------------------------ rendering

function playerBar(color) {
    const bottom = orientation
    return color === bottom ? $("bottom-player") : $("top-player")
}

/** Draw state `s`. Returns how many ms later the moved piece lands on its square. */
function render(s, animate) {
    state = s
    setLook(s)
    if (!board) return 0
    const landing = board.setPosition(s.fen, animate)
    let check = null
    if (s.in_check) {
        const chess = new Chess(s.fen)
        check = chess.findPiece({type: "k", color: chess.turn()})[0] || null
    }
    board.setHighlights({lastMove: s.last_move, check})
    renderPlayers(s)
    renderClocks()
    renderMoves(s.moves)
    renderStatus(s)
    voice.setAvailable(!!(s.white && s.black))

    $("invite-card").hidden = s.status !== "waiting"
    $("resign-btn").disabled = s.status !== "active"
    $("claim-btn").hidden = !(s.status === "active" && s.claimable_draw && s.turn === seat)

    board.disableInput()
    if (s.status === "active" && s.turn === seat && !pendingMove) {
        board.enableInput({color: seat[0], legalMoves: legalMovesFrom, onMove: onBoardMove})
    }
    return landing
}

function playMoveSound(captured, landing) {
    // A capture clacks when the pieces meet (with the capture effect), a move when it lands.
    sounds.play(captured ? "capture" : "move", captured ? Math.min(landing, 150) : landing)
}

function renderPlayers(s) {
    for (const color of ["white", "black"]) {
        const bar = playerBar(color)
        const p = s[color]
        bar.dataset.color = color
        bar.querySelector(".name").textContent = p ? p.name : t("waiting_opponent")
        const toMove = s.status === "active" && s.turn === color
        bar.classList.toggle("to-move", toMove)
        let presence = ""
        if (color === seat) presence = t("you")
        else if (p) presence = opponentOnline ? t("online") : t("offline")
        if (toMove) presence = `${t("to_move")} · ${presence}`
        bar.querySelector(".presence").textContent = presence
    }
}

function renderMoves(moves) {
    const list = $("moves")
    list.replaceChildren()
    for (let i = 0; i < moves.length; i += 2) {
        const li = document.createElement("li")
        const w = document.createElement("span"); w.textContent = moves[i].san
        li.append(w)
        if (moves[i + 1]) { const b = document.createElement("span"); b.textContent = moves[i + 1].san; li.append(b) }
        list.append(li)
    }
    list.scrollTop = list.scrollHeight
}

function renderStatus(s) {
    let text
    if (s.status === "waiting") text = t("waiting_friend")
    else if (s.status === "active") {
        const mine = s.turn === seat
        text = mine ? t("your_move") : t("their_move")
        if (s.in_check) text = mine ? t("check_your_move") : t("check_their_move")
    } else if (s.status === "completed") {
        text = t("game_over_status", {result: s.result, reason: reason(s)})
        $("gameover-card").hidden = false
        $("gameover-text").textContent = describeResult(s)
    } else text = t("game_is", {status: t("status_" + s.status)})
    setStatus(text)
}

function describeResult(s) {
    if (s.result === "1/2-1/2") return t("draw_reason", {reason: reason(s)})
    const winner = s.result === "1-0" ? "white" : "black"
    return t(winner === seat ? "you_won_result" : "you_lost_result", {result: s.result, reason: reason(s)})
}

function wasCapture(previous, move) {
    if (!previous || !move || previous.ply !== move.ply - 1) return false
    try {
        const m = new Chess(previous.fen).move({from: move.uci.slice(0, 2), to: move.uci.slice(2, 4), promotion: move.uci[4]})
        return !!m.captured
    } catch {
        return false
    }
}

const ENDING_WORDS = {
    checkmate: "word_checkmate", resignation: "word_resigned", stalemate: "word_stalemate",
    insufficient_material: "word_draw", seventyfive_moves: "word_draw", fivefold_repetition: "word_draw",
    threefold_claim: "word_draw", fifty_moves_claim: "word_draw", agreement: "word_draw",
    timeout: "word_time", timeout_vs_insufficient: "word_draw",
}

function showBanner(s) {
    const score = s.result.replace("1/2", "½").replace("-", "–").replace("1/2", "½")
    let kind = "draw", text = t("draw")
    if (s.result !== "1/2-1/2") {
        const winner = s.result === "1-0" ? "white" : "black"
        kind = winner === seat ? "win" : "loss"
        if (s.termination === "resignation") text = kind === "win" ? t("opp_resigned") : t("you_resigned")
        else text = kind === "win" ? t("you_win") : t("you_lose")
    }
    showGameOverBanner({
        kind, score, text,
        word: t(ENDING_WORDS[s.termination] || "word_game_over"),
        labels: {win: t("label_won"), loss: t("label_over"), draw: t("label_drawn"), view: t("view_board"), again: t("new_game")},
        detail: reason(s),
        newGameUrl: "/",
    })
}

function setStatus(t) { $("status").textContent = t }

function setConn(kind) {
    const el = $("conn")
    el.dataset.state = kind
    el.querySelector(".conn-text").textContent =
        {online: t("connected"), connecting: t("connecting"), offline: t("reconnecting")}[kind]
}

let flashTimer
function flash(text) {
    setStatus(text)
    clearTimeout(flashTimer)
    flashTimer = setTimeout(() => state && renderStatus(state), 2500)
}

// ------------------------------------------------------------------ move input

function legalMovesFrom(square) {
    if (!state) return []
    return new Chess(state.fen).moves({square, verbose: true})
}

async function onBoardMove(from, to) {
    if (!state || pendingMove) return
    const options = legalMovesFrom(from).filter((m) => m.to === to)
    if (!options.length) return
    let promotion = ""
    if (options.some((m) => m.promotion)) {
        promotion = await choosePromotion()
        if (!promotion) { render(state, false); return }
    }
    submit(from + to + promotion)
}

const PROMO_GLYPHS = {white: {q: "♕", r: "♖", b: "♗", n: "♘"}, black: {q: "♛", r: "♜", b: "♝", n: "♞"}}
const PROMO_NAMES = {q: "queen", r: "rook", b: "bishop", n: "knight"}

function choosePromotion() {
    return new Promise((resolve) => {
        const dlg = $("promotion")
        const row = dlg.querySelector(".promo-row")
        row.replaceChildren()
        for (const p of ["q", "r", "b", "n"]) {
            const b = document.createElement("button")
            b.type = "button"
            b.className = "promo-piece"
            b.textContent = PROMO_GLYPHS[seat][p]
            b.setAttribute("aria-label", t("promote_to", {piece: t(PROMO_NAMES[p])}))
            b.addEventListener("click", () => finish(p))
            row.append(b)
        }
        const cancel = dlg.querySelector(".promo-cancel")
        const onKey = (e) => { if (e.key === "Escape") finish("") }
        function finish(p) {
            dlg.hidden = true
            cancel.removeEventListener("click", onCancel)
            document.removeEventListener("keydown", onKey)
            resolve(p)
        }
        const onCancel = () => finish("")
        cancel.addEventListener("click", onCancel)
        document.addEventListener("keydown", onKey)
        dlg.hidden = false
        row.firstChild.focus()
    })
}

function submit(uci) {
    const requestId = crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2)
    // Show the move immediately; the server's reply confirms or rolls it back.
    const local = new Chess(state.fen)
    try {
        const made = local.move({from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4]})
        const landing = board.setPosition(local.fen(), true)
        playMoveSound(!!made.captured, landing)
        soundedPly = state.ply + 1 // the server's confirmation stays silent
        board.setHighlights({lastMove: uci, check: null})
    } catch {}
    pendingMove = true
    board.disableInput()
    if (!send({type: "move", uci, ply: state.ply, request_id: requestId})) {
        pendingMove = false
        soundedPly = state.ply
        flash(t("move_not_sent"))
        render(state, false)
    }
}

// ------------------------------------------------------------------ controls

$("flip-btn").addEventListener("click", () => {
    orientation = orientation === "white" ? "black" : "white"
    board.setOrientation(orientation)
    if (state) render(state, false)
})

$("view-btn").addEventListener("click", () => createBoard(mode === "3d" ? "2d" : "3d"))
$("reset-view-btn").addEventListener("click", () => board.resetView())

function showSoundState() { $("sound-btn").textContent = t(sounds.on ? "sound_on" : "sound_off") }
$("sound-btn").addEventListener("click", () => {
    sounds.setOn(!sounds.on)
    showSoundState()
    sounds.play("move", 60) // lets you hear that it is on
})
showSoundState()

$("resign-btn").addEventListener("click", () => {
    if (confirmInline($("resign-btn"), t("confirm_resign"))) send({type: "resign"})
})

$("claim-btn").addEventListener("click", () => send({type: "claim_draw"}))

// Two-step confirmation without a browser dialog.
function confirmInline(btn, prompt) {
    if (btn.dataset.armed === "1") { btn.dataset.armed = ""; btn.textContent = btn.dataset.label; return true }
    btn.dataset.label = btn.textContent
    btn.dataset.armed = "1"
    btn.textContent = prompt
    setTimeout(() => { if (btn.dataset.armed) { btn.dataset.armed = ""; btn.textContent = btn.dataset.label } }, 3000)
    return false
}

// navigator.clipboard only exists on secure pages (https or localhost). On a
// LAN address such as http://192.168.x.x it is undefined, so fall back to the
// older execCommand("copy"), which works on plain http too.
function legacyCopy(text) {
    const ta = document.createElement("textarea")
    ta.value = text
    ta.setAttribute("readonly", "")
    ta.style.position = "fixed"
    ta.style.top = "0"
    ta.style.left = "0"
    ta.style.opacity = "0"
    document.body.appendChild(ta)
    ta.focus()
    ta.select()
    ta.setSelectionRange(0, text.length)
    let ok = false
    try { ok = document.execCommand("copy") } catch { ok = false }
    ta.remove()
    return ok
}

async function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
        try { await navigator.clipboard.writeText(text); return true } catch { /* fall through */ }
    }
    return legacyCopy(text)
}

$("copy-btn").addEventListener("click", async () => {
    const input = $("invite-url")
    const msg = $("copy-msg")
    if (await copyText(input.value)) {
        msg.textContent = t("copied")
    } else {
        input.focus()
        input.select()
        input.setSelectionRange(0, input.value.length)
        msg.textContent = t("copy_failed")
    }
})

let preferred = "3d"
try { preferred = localStorage.getItem("chess.boardMode") || "3d" } catch {}
createBoard(preferred).then(connect)
