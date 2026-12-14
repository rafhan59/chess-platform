// Visual effects: capture on the 2D board, and the game-over banner.
// Cosmetic only: they read the server's state, they never change it.

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches

const GLYPHS = {
    w: {p: "♙", n: "♘", b: "♗", r: "♖", q: "♕", k: "♔"},
    b: {p: "♟", n: "♞", b: "♝", r: "♜", q: "♛", k: "♚"},
}
const CHIP_COLORS = ["#4eb947", "#e9b949", "#a4aec4", "#e9d3ad"]

/** Capture effect on `square` of the 2D board in `boardEl`. The captured piece lifts and
 *  turns away while a few coloured tiles scatter. */
export function playCapture(boardEl, square, piece, color) {
    const target = boardEl.querySelector(`[data-square="${square}"]`)
    if (!target) return
    const boardBox = boardEl.getBoundingClientRect()
    const box = target.getBoundingClientRect()
    const size = box.width

    const fx = document.createElement("div")
    fx.className = "capture-fx"
    fx.setAttribute("aria-hidden", "true")
    Object.assign(fx.style, {left: `${box.left - boardBox.left}px`, top: `${box.top - boardBox.top}px`,
        width: `${size}px`, height: `${size}px`})

    const ring = document.createElement("span")
    ring.className = "capture-ring"
    const ghost = document.createElement("span")
    ghost.className = `capture-ghost ${color === "w" ? "light" : "dark"}`
    ghost.textContent = GLYPHS[color]?.[piece] ?? ""
    ghost.style.fontSize = `${size * 0.8}px`
    ghost.style.setProperty("--spin", `${(Math.random() < 0.5 ? -1 : 1) * (90 + Math.random() * 90)}deg`)
    ghost.style.setProperty("--dx", `${(Math.random() - 0.5) * size}px`)
    fx.append(ring, ghost)

    if (!reduceMotion) {
        for (let i = 0; i < 12; i++) {
            const chip = document.createElement("span")
            chip.className = "capture-chip"
            const angle = (Math.PI * 2 * i) / 12 + Math.random() * 0.5
            const dist = size * (0.45 + Math.random() * 0.5)
            chip.style.background = CHIP_COLORS[i % CHIP_COLORS.length]
            chip.style.setProperty("--x", `${Math.cos(angle) * dist}px`)
            chip.style.setProperty("--y", `${Math.sin(angle) * dist}px`)
            chip.style.setProperty("--r", `${Math.random() * 540}deg`)
            fx.append(chip)
        }
    }
    boardEl.append(fx)
    setTimeout(() => fx.remove(), 1000)
}

/** Result card: the ending word is spelled out in tiles that flip over one by one and
 *  take the result colour (green win, grey loss, yellow draw).
 *  {kind: "win"|"loss"|"draw", word, score, text, detail, newGameUrl} */
export function showGameOverBanner({kind, word, score, text, detail, newGameUrl, labels = {}}) {
    document.querySelector(".gameover-overlay")?.remove()
    const overlay = document.createElement("div")
    overlay.className = `gameover-overlay ${kind}`
    overlay.setAttribute("role", "dialog")
    overlay.setAttribute("aria-modal", "true")
    overlay.setAttribute("aria-label", `${word}. ${text}`)

    const card = el("div", "card gameover-card")
    const label = labels[kind] || {win: "You won", loss: "Game over", draw: "Game drawn"}[kind] || "Game over"
    card.append(el("p", "gameover-label", label))

    const tiles = el("div", "gameover-tiles")
    tiles.setAttribute("aria-hidden", "true")
    let n = 0
    // Split into user-perceived letters so Bangla conjuncts stay whole on one tile.
    const letters = window.Intl?.Segmenter
        ? [...new Intl.Segmenter(undefined, {granularity: "grapheme"}).segment(word)].map((g) => g.segment)
        : [...word]
    for (const ch of letters) {
        if (ch === " ") { tiles.append(el("span", "gap")); continue }
        const t = el("span", "", ch)
        t.style.animationDelay = `${0.2 + n++ * 0.12}s`
        tiles.append(t)
    }
    card.append(tiles, el("div", "gameover-score", score), el("p", "gameover-text", text))
    if (detail) card.append(el("p", "gameover-detail", detail))

    const buttons = el("div", "gameover-buttons")
    const close = el("button", "", labels.view || "View board")
    close.type = "button"
    const again = el("a", "button primary", labels.again || "New game")
    again.href = newGameUrl
    buttons.append(close, again)
    card.append(buttons)
    overlay.append(card)

    const onKey = (e) => { if (e.key === "Escape") dismiss() }
    function dismiss() {
        overlay.classList.add("closing")
        setTimeout(() => overlay.remove(), 240)
        document.removeEventListener("keydown", onKey)
    }
    close.addEventListener("click", dismiss)
    overlay.addEventListener("click", (e) => { if (e.target === overlay) dismiss() })
    document.addEventListener("keydown", onKey)
    document.body.append(overlay)
    close.focus({preventScroll: true})
}

function el(tag, className, text) {
    const e = document.createElement(tag)
    if (className) e.className = className
    if (text !== undefined) e.textContent = text
    return e
}
