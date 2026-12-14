// Visual effects for the game page: capture burst and the game-over banner.
// Purely cosmetic: they read the server's state, they never change it.

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches

const GLYPHS = {
    w: {p: "♙", n: "♘", b: "♗", r: "♖", q: "♕", k: "♔"},
    b: {p: "♟", n: "♞", b: "♝", r: "♜", q: "♛", k: "♚"},
}

// ------------------------------------------------------------------ capture

/** Play a capture effect on `square` (e.g. "e5") of the board inside `boardEl`.
 *  `piece` is the captured piece type (p n b r q) and `color` its colour (w | b). */
export function playCapture(boardEl, square, piece, color) {
    const target = boardEl.querySelector(`[data-square="${square}"]`)
    if (!target) return
    const boardBox = boardEl.getBoundingClientRect()
    const box = target.getBoundingClientRect()
    const size = box.width

    const fx = document.createElement("div")
    fx.className = "capture-fx"
    fx.style.left = `${box.left - boardBox.left}px`
    fx.style.top = `${box.top - boardBox.top}px`
    fx.style.width = fx.style.height = `${size}px`
    fx.setAttribute("aria-hidden", "true")

    const flash = document.createElement("span")
    flash.className = "capture-flash"
    const ring = document.createElement("span")
    ring.className = "capture-ring"
    const ghost = document.createElement("span")
    ghost.className = `capture-ghost ${color === "w" ? "light" : "dark"}`
    ghost.textContent = GLYPHS[color]?.[piece] ?? ""
    ghost.style.fontSize = `${size * 0.8}px`
    ghost.style.setProperty("--spin", `${(Math.random() < 0.5 ? -1 : 1) * (120 + Math.random() * 120)}deg`)
    ghost.style.setProperty("--dx", `${(Math.random() - 0.5) * size * 1.2}px`)
    fx.append(flash, ring, ghost)

    if (!reduceMotion) {
        const n = 14
        for (let i = 0; i < n; i++) {
            const shard = document.createElement("span")
            shard.className = "capture-shard"
            const angle = (Math.PI * 2 * i) / n + Math.random() * 0.4
            const dist = size * (0.55 + Math.random() * 0.6)
            shard.style.setProperty("--x", `${Math.cos(angle) * dist}px`)
            shard.style.setProperty("--y", `${Math.sin(angle) * dist}px`)
            shard.style.setProperty("--r", `${Math.random() * 360}deg`)
            shard.style.animationDelay = `${Math.random() * 60}ms`
            fx.append(shard)
        }
    }
    boardEl.append(fx)
    setTimeout(() => fx.remove(), 1100)
}

// ------------------------------------------------------------------ game over banner

/** Big animated banner. `kind` is "win" | "loss" | "draw". */
export function showGameOverBanner({kind, title, subtitle, onNewGame}) {
    document.querySelector(".gameover-overlay")?.remove()
    const overlay = document.createElement("div")
    overlay.className = `gameover-overlay ${kind}`
    overlay.setAttribute("role", "dialog")
    overlay.setAttribute("aria-modal", "true")
    overlay.setAttribute("aria-labelledby", "gameover-banner-title")

    const banner = document.createElement("div")
    banner.className = "gameover-banner"
    const icon = document.createElement("div")
    icon.className = "gameover-icon"
    icon.textContent = kind === "win" ? "♔" : kind === "loss" ? "♚" : "½"
    const h = document.createElement("h2")
    h.id = "gameover-banner-title"
    h.textContent = title
    const p = document.createElement("p")
    p.textContent = subtitle
    const buttons = document.createElement("div")
    buttons.className = "gameover-buttons"
    const again = document.createElement("a")
    again.className = "button primary"
    again.href = onNewGame
    again.textContent = "New game"
    const close = document.createElement("button")
    close.type = "button"
    close.textContent = "View board"
    buttons.append(again, close)
    banner.append(icon, h, p, buttons)
    overlay.append(banner)

    if (kind === "win" && !reduceMotion) overlay.append(confetti())

    const dismiss = () => {
        overlay.classList.add("closing")
        setTimeout(() => overlay.remove(), 300)
        document.removeEventListener("keydown", onKey)
    }
    const onKey = (e) => { if (e.key === "Escape") dismiss() }
    close.addEventListener("click", dismiss)
    overlay.addEventListener("click", (e) => { if (e.target === overlay) dismiss() })
    document.addEventListener("keydown", onKey)

    document.body.append(overlay)
    close.focus({preventScroll: true})
}

function confetti() {
    const layer = document.createElement("div")
    layer.className = "confetti"
    const colors = ["#3fb950", "#58a6ff", "#f2cc60", "#f778ba", "#ffffff"]
    for (let i = 0; i < 90; i++) {
        const c = document.createElement("span")
        c.style.left = `${Math.random() * 100}%`
        c.style.background = colors[i % colors.length]
        c.style.animationDelay = `${Math.random() * 0.8}s`
        c.style.animationDuration = `${2.2 + Math.random() * 1.6}s`
        c.style.setProperty("--drift", `${(Math.random() - 0.5) * 200}px`)
        c.style.setProperty("--spin", `${360 + Math.random() * 720}deg`)
        layer.append(c)
    }
    return layer
}
