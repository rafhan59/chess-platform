// Flat 2D board (cm-chessboard) with the same interface as Board3D. Used when the
// device has no WebGL, or when the player switches to 2D.
import {Chessboard, COLOR, INPUT_EVENT_TYPE} from "/static/vendor/cm-chessboard/src/Chessboard.js"
import {Markers, MARKER_TYPE} from "/static/vendor/cm-chessboard/src/extensions/markers/Markers.js"
import {playCapture} from "/static/js/effects.js"

const FILES = "abcdefgh"

function parseFen(fen) {
    const map = new Map()
    fen.split(" ")[0].split("/").forEach((row, i) => {
        let file = 0
        for (const ch of row) {
            if (/\d/.test(ch)) { file += +ch; continue }
            map.set(FILES[file] + (8 - i), (ch === ch.toUpperCase() ? "w" : "b") + ch.toLowerCase())
            file++
        }
    })
    return map
}

function findCapture(prev, next) {
    for (const [sq, code] of prev) {
        const now = next.get(sq)
        if (now && now[0] !== code[0]) return {square: sq, code}
    }
    if (next.size < prev.size) { // en passant: a pawn vanished from a square nobody moved to
        const arrivals = [...next].filter(([sq, c]) => prev.get(sq) !== c)
        const mover = arrivals.length ? arrivals[0][1][0] : null
        for (const [sq, code] of prev) {
            if (!next.has(sq) && code[0] !== mover) return {square: sq, code}
        }
    }
    return null
}

export class Board2D {
    constructor(container, {orientation = "white"} = {}) {
        this.container = container
        this.position = new Map()
        this.lastFen = null
        this.board = new Chessboard(container, {
            orientation: orientation === "white" ? COLOR.white : COLOR.black,
            assetsUrl: "/static/vendor/cm-chessboard/assets/",
            style: {cssClass: "default", showCoordinates: true, animationDuration: 220},
            extensions: [{class: Markers, props: {autoMarkers: MARKER_TYPE.frame}}],
        })
    }

    /** Returns how many ms later the moved piece lands. */
    setPosition(fen, animate = false) {
        if (fen === this.lastFen) return 0
        this.lastFen = fen
        const next = parseFen(fen)
        const capture = animate ? findCapture(this.position, next) : null
        this.position = next
        this.board.setPosition(fen, animate)
        if (capture) {
            setTimeout(() => playCapture(this.container, capture.square, capture.code[1], capture.code[0]), 120)
        }
        return animate ? 120 : 0
    }

    setOrientation(color) {
        this.board.setOrientation(color === "white" ? COLOR.white : COLOR.black)
    }

    resetView() {}

    setHighlights({lastMove = null, check = null} = {}) {
        this.board.removeMarkers(MARKER_TYPE.square)
        this.board.removeMarkers(MARKER_TYPE.circleDanger)
        if (lastMove) {
            this.board.addMarker(MARKER_TYPE.square, lastMove.slice(0, 2))
            this.board.addMarker(MARKER_TYPE.square, lastMove.slice(2, 4))
        }
        if (check) this.board.addMarker(MARKER_TYPE.circleDanger, check)
    }

    enableInput({color, legalMoves, onMove}) {
        this.board.disableMoveInput()
        this.board.enableMoveInput((event) => {
            switch (event.type) {
                case INPUT_EVENT_TYPE.moveInputStarted: {
                    const moves = legalMoves(event.squareFrom)
                    this.board.addLegalMovesMarkers(moves)
                    return moves.length > 0
                }
                case INPUT_EVENT_TYPE.validateMoveInput: {
                    this.board.removeLegalMovesMarkers()
                    const ok = legalMoves(event.squareFrom).some((m) => m.to === event.squareTo)
                    if (ok) setTimeout(() => onMove(event.squareFrom, event.squareTo))
                    return ok
                }
                case INPUT_EVENT_TYPE.moveInputCanceled:
                    this.board.removeLegalMovesMarkers()
            }
        }, color === "w" ? COLOR.white : COLOR.black)
    }

    disableInput() {
        this.board.disableMoveInput()
    }

    destroy() {
        this.board.destroy()
    }
}
