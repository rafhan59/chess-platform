// Visual effects: capture on the 2D board, and the game-over banner.
// Cosmetic only: they read the server's state, they never change it.

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches

const GLYPHS = {
    w: {p: "♙", n: "♘", b: "♗", r: "♖", q: "♕", k: "♔"},
    b: {p: "♟", n: "♞", b: "♝", r: "♜", q: "♛", k: "♚"},
}
const CHIP_COLORS = ["#d8bd92", "#c9a979", "#2a231d", "#4a3c30"]

/** Capture effect on `square` of the 2D board in `boardEl`. The captured piece lifts and
 *  turns away while a few maple and oak chips scatter. */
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

/** Full-width band with the ending in large letters.
 *  {kind: "win"|"loss"|"draw", word, score, text, detail, newGameUrl} */
export function showGameOverBanner({kind, word, score, text, detail, newGameUrl}) {
    document.querySelector(".gameover-overlay")?.remove()
    const overlay = document.createElement("div")
    overlay.className = `gameover-overlay ${kind}`
    overlay.setAttribute("role", "dialog")
    overlay.setAttribute("aria-modal", "true")
    overlay.setAttribute("aria-label", `${word}. ${text}`)

    const band = el("div", "gameover-band")
    const top = el("div", "gameover-top")
    top.append(el("span", "", "(Game_over)"), el("span", "", new Date().toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})))

    const h = el("h2", "gameover-word")
    ;[...word].forEach((ch, i) => {
        const s = el("span", "", ch === " " ? " " : ch)
        s.style.animationDelay = `${0.25 + i * 0.035}s`
        h.append(s)
    })

    const bottom = el("div", "gameover-bottom")
    const p = el("p", "gameover-text", text)
    if (detail) p.append(el("small", "", detail))
    const buttons = el("div", "gameover-buttons")
    const again = el("a", "button primary", "New game")
    again.href = newGameUrl
    const close = el("button", "", "View board")
    close.type = "button"
    buttons.append(again, close)
    bottom.append(el("div", "gameover-score", score), p, buttons)

    band.append(top, h, bottom)
    overlay.append(band)

    const onKey = (e) => { if (e.key === "Escape") dismiss() }
    function dismiss() {
        overlay.classList.add("closing")
        setTimeout(() => overlay.remove(), 260)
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
