// 3D chessboard built with three.js: wooden frame, black/white squares, turned wooden
// pieces, tilted camera you can rotate, tap/click-to-move input, last-move and check
// highlights, captured pieces lined up beside the board, and a capture animation.
//
// It only draws. Legality comes from the caller (chess.js hints) and the server decides.
import * as THREE from "three"
import {OrbitControls} from "three/addons/OrbitControls.js"
import {RoomEnvironment} from "three/addons/RoomEnvironment.js"

const FILES = "abcdefgh"
const START_COUNTS = {p: 8, n: 2, b: 2, r: 2, q: 1}
const TRAY_ORDER = ["q", "r", "b", "n", "p"]
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches

// ------------------------------------------------------------------ helpers

export function webglAvailable() {
    try {
        const c = document.createElement("canvas")
        return !!(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")))
    } catch {
        return false
    }
}

function squareToXZ(square) {
    const f = FILES.indexOf(square[0])
    const r = parseInt(square[1], 10) - 1
    return {x: f - 3.5, z: 3.5 - r}
}

function parseFen(fen) {
    const map = new Map()
    const rows = fen.split(" ")[0].split("/")
    rows.forEach((row, i) => {
        let file = 0
        for (const ch of row) {
            if (/\d/.test(ch)) { file += parseInt(ch, 10); continue }
            const color = ch === ch.toUpperCase() ? "w" : "b"
            map.set(FILES[file] + (8 - i), color + ch.toLowerCase())
            file++
        }
    })
    return map
}

const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)

function woodTexture(base, dark, size = 512, rings = 40) {
    const c = document.createElement("canvas")
    c.width = c.height = size
    const g = c.getContext("2d")
    g.fillStyle = base
    g.fillRect(0, 0, size, size)
    for (let i = 0; i < rings; i++) {
        g.strokeStyle = dark
        g.globalAlpha = 0.08 + Math.random() * 0.12
        g.lineWidth = 1 + Math.random() * 3
        g.beginPath()
        const y0 = Math.random() * size
        for (let x = 0; x <= size; x += 16) {
            const y = y0 + Math.sin(x / (60 + Math.random() * 30) + i) * 6
            x === 0 ? g.moveTo(x, y) : g.lineTo(x, y)
        }
        g.stroke()
    }
    g.globalAlpha = 1
    const tex = new THREE.CanvasTexture(c)
    tex.colorSpace = THREE.SRGBColorSpace
    tex.wrapS = tex.wrapT = THREE.RepeatWrapping
    return tex
}

function marbleTexture(base, vein, size = 256, veins = 9) {
    const c = document.createElement("canvas")
    c.width = c.height = size
    const g = c.getContext("2d")
    g.fillStyle = base
    g.fillRect(0, 0, size, size)
    g.strokeStyle = vein
    for (let i = 0; i < veins; i++) {
        g.globalAlpha = 0.12 + Math.random() * 0.28
        g.lineWidth = 0.6 + Math.random() * 2.2
        g.beginPath()
        let x = Math.random() * size, y = -10
        g.moveTo(x, y)
        while (y < size + 10) {
            x += (Math.random() - 0.45) * 34
            y += 12 + Math.random() * 22
            g.lineTo(x, y)
        }
        g.stroke()
    }
    g.globalAlpha = 1
    const tex = new THREE.CanvasTexture(c)
    tex.colorSpace = THREE.SRGBColorSpace
    tex.wrapS = tex.wrapT = THREE.RepeatWrapping
    return tex
}

// Piece sets: one material per colour. Black pieces are kept a step lighter than pure
// black so their outlines still read against dark squares and against each other.
const PIECE_SETS = {
    basic: () => ({
        w: new THREE.MeshPhysicalMaterial({color: 0xf7f7f5, roughness: 0.35, clearcoat: 0.4, clearcoatRoughness: 0.3}),
        b: new THREE.MeshPhysicalMaterial({color: 0x2a2a2c, roughness: 0.3, clearcoat: 0.6, clearcoatRoughness: 0.25}),
    }),
    wood: () => ({
        w: new THREE.MeshPhysicalMaterial({color: 0xf2dfbd, roughness: 0.5, clearcoat: 0.25,
            clearcoatRoughness: 0.5, map: woodTexture("#f2dfbd", "#c19d6a", 256, 18)}),
        b: new THREE.MeshPhysicalMaterial({color: 0x5a4636, roughness: 0.42, clearcoat: 0.45,
            clearcoatRoughness: 0.35, sheen: 0.4, sheenColor: 0x9a7a5c,
            map: woodTexture("#4a3a2d", "#1a130e", 256, 18)}),
    }),
    glass: () => ({
        w: new THREE.MeshPhysicalMaterial({color: 0xf4f8ff, roughness: 0.18, transmission: 0.92, thickness: 0.6,
            ior: 1.5, clearcoat: 1, clearcoatRoughness: 0.1, attenuationColor: 0xdde8f5, attenuationDistance: 1.2}),
        b: new THREE.MeshPhysicalMaterial({color: 0x18212c, roughness: 0.18, transmission: 0.35, thickness: 0.6,
            ior: 1.5, clearcoat: 1, clearcoatRoughness: 0.1, attenuationColor: 0x0d141c, attenuationDistance: 0.25,
            sheen: 0.6, sheenColor: 0x8fb4d9}),
    }),
    marble: () => ({
        w: new THREE.MeshPhysicalMaterial({color: 0xffffff, roughness: 0.28, clearcoat: 0.6, clearcoatRoughness: 0.2,
            map: marbleTexture("#f1efea", "#8f8b84")}),
        b: new THREE.MeshPhysicalMaterial({color: 0xffffff, roughness: 0.28, clearcoat: 0.6, clearcoatRoughness: 0.2,
            map: marbleTexture("#3a4440", "#c9d2cc")}),
    }),
    metal: () => ({
        w: new THREE.MeshStandardMaterial({color: 0xe4e6ea, metalness: 1, roughness: 0.22}),
        b: new THREE.MeshStandardMaterial({color: 0xa4703f, metalness: 1, roughness: 0.32}),
    }),
}

// Board designs. Light squares stay a little grey or tinted so white pieces stand out.
const BOARD_STYLES = {
    classic: () => ({
        light: new THREE.MeshStandardMaterial({color: 0xa7a29a, roughness: 0.6, map: woodTexture("#b3aea6", "#8c877f", 256, 22)}),
        dark: new THREE.MeshStandardMaterial({color: 0x3a312a, roughness: 0.55, map: woodTexture("#2a231e", "#0c0a08", 256, 22)}),
        frame: new THREE.MeshStandardMaterial({color: 0x3a322b, roughness: 0.6, map: woodTexture("#2b2520", "#0f0c0a", 512, 60)}),
        label: "rgba(216, 189, 146, 0.9)",
    }),
    rosewood: () => ({
        light: new THREE.MeshStandardMaterial({color: 0xc49a68, roughness: 0.5, map: woodTexture("#cfa673", "#a37a4b", 256, 26)}),
        dark: new THREE.MeshStandardMaterial({color: 0x6b3822, roughness: 0.45, map: woodTexture("#6e3a22", "#3a1a0d", 256, 26)}),
        frame: new THREE.MeshStandardMaterial({color: 0x7a4428, roughness: 0.5, map: woodTexture("#7a4428", "#3f1f10", 512, 70)}),
        label: "rgba(245, 225, 190, 0.92)",
    }),
    glass: () => ({
        light: new THREE.MeshPhysicalMaterial({color: 0x7d8ea1, roughness: 0.12, transmission: 0.35, thickness: 0.1,
            clearcoat: 1, clearcoatRoughness: 0.05}),
        dark: new THREE.MeshPhysicalMaterial({color: 0x1f2a36, roughness: 0.12, transmission: 0.3, thickness: 0.1,
            clearcoat: 1, clearcoatRoughness: 0.05}),
        frame: new THREE.MeshStandardMaterial({color: 0x2f353d, metalness: 0.85, roughness: 0.3}),
        label: "rgba(230, 238, 248, 0.9)",
    }),
    marble: () => ({
        light: new THREE.MeshPhysicalMaterial({color: 0xa29e97, roughness: 0.35, clearcoat: 0.25, map: marbleTexture("#c9c5be", "#8a867f")}),
        dark: new THREE.MeshPhysicalMaterial({color: 0xffffff, roughness: 0.25, clearcoat: 0.7, map: marbleTexture("#2f4038", "#9fb3a8")}),
        frame: new THREE.MeshPhysicalMaterial({color: 0xffffff, roughness: 0.3, clearcoat: 0.6, map: marbleTexture("#1f2422", "#5d6863", 512, 14)}),
        label: "rgba(235, 232, 225, 0.9)",
    }),
}

// ------------------------------------------------------------------ piece models

function lathe(points, mat) {
    const geo = new THREE.LatheGeometry(points.map(([r, y]) => new THREE.Vector2(r, y)), 40)
    return new THREE.Mesh(geo, mat)
}

const BASE = [[0, 0], [0.36, 0], [0.37, 0.03], [0.36, 0.07], [0.32, 0.09], [0.31, 0.12], [0.26, 0.15]]

function sphere(r, y, mat, sx = 1, sy = 1) {
    const m = new THREE.Mesh(new THREE.SphereGeometry(r, 28, 20), mat)
    m.position.y = y
    m.scale.set(sx, sy, sx)
    return m
}

function box(w, h, d, x, y, z, mat) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat)
    m.position.set(x, y, z)
    return m
}

function buildPiece(type, mat) {
    const g = new THREE.Group()
    switch (type) {
        case "p":
            g.add(lathe([...BASE, [0.16, 0.24], [0.11, 0.36], [0.17, 0.40], [0.17, 0.43], [0.08, 0.46], [0, 0.46]], mat))
            g.add(sphere(0.145, 0.57, mat))
            break
        case "r": {
            g.add(lathe([...BASE, [0.22, 0.30], [0.19, 0.62], [0.25, 0.66], [0.26, 0.72], [0.23, 0.74],
                [0.24, 0.90], [0.17, 0.90], [0.17, 0.84], [0, 0.84]], mat))
            for (let i = 0; i < 4; i++) {
                const a = Math.PI / 4 + (i * Math.PI) / 2
                const m = box(0.13, 0.09, 0.1, Math.cos(a) * 0.2, 0.94, Math.sin(a) * 0.2, mat)
                m.rotation.y = -a
                g.add(m)
            }
            break
        }
        case "n": {
            g.add(lathe([...BASE, [0.24, 0.22], [0.22, 0.28], [0, 0.28]], mat))
            const s = new THREE.Shape()
            const pts = [[-0.20, 0.22], [0.20, 0.22], [0.16, 0.38], [0.08, 0.50], [0.27, 0.58], [0.33, 0.67],
                [0.28, 0.75], [0.12, 0.82], [0.05, 0.93], [-0.02, 1.02], [-0.06, 0.93], [-0.15, 0.90],
                [-0.23, 0.74], [-0.25, 0.52]]
            s.moveTo(...pts[0])
            pts.slice(1).forEach((p) => s.lineTo(...p))
            s.closePath()
            const geo = new THREE.ExtrudeGeometry(s, {depth: 0.2, bevelEnabled: true, bevelThickness: 0.05,
                bevelSize: 0.04, bevelSegments: 4, curveSegments: 8})
            geo.translate(0, 0, -0.1)
            g.add(new THREE.Mesh(geo, mat))
            break
        }
        case "b":
            g.add(lathe([...BASE, [0.19, 0.28], [0.11, 0.62], [0.19, 0.67], [0.19, 0.71], [0.1, 0.74], [0, 0.74]], mat))
            g.add(sphere(0.17, 0.92, mat, 1, 1.35))
            g.add(sphere(0.055, 1.18, mat))
            break
        case "q": {
            g.add(lathe([...BASE, [0.21, 0.30], [0.12, 0.78], [0.21, 0.83], [0.21, 0.87], [0.13, 0.91],
                [0.15, 1.0], [0.24, 1.14], [0.2, 1.16], [0.1, 1.12], [0, 1.12]], mat))
            for (let i = 0; i < 8; i++) {
                const a = (i * Math.PI) / 4
                const m = sphere(0.04, 1.17, mat)
                m.position.x = Math.cos(a) * 0.21
                m.position.z = Math.sin(a) * 0.21
                g.add(m)
            }
            g.add(sphere(0.075, 1.22, mat))
            break
        }
        case "k":
            g.add(lathe([...BASE, [0.22, 0.30], [0.13, 0.82], [0.22, 0.87], [0.22, 0.91], [0.14, 0.95],
                [0.16, 1.05], [0.22, 1.16], [0.22, 1.2], [0, 1.22]], mat))
            g.add(box(0.07, 0.3, 0.07, 0, 1.36, 0, mat))
            g.add(box(0.22, 0.07, 0.07, 0, 1.4, 0, mat))
            break
    }
    g.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true } })
    g.userData.type = type
    return g
}

// ------------------------------------------------------------------ the board

export class Board3D {
    constructor(container, {orientation = "white", look = null} = {}) {
        this.container = container
        this.orientation = orientation
        this.pieces = new Map()      // square -> Group
        this.position = new Map()    // square -> "wp"
        this.tweens = []
        this.input = null
        this.selected = null
        this.trayMeshes = []
        this.lastFen = null

        const renderer = new THREE.WebGLRenderer({antialias: true, alpha: false})
        renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
        renderer.shadowMap.enabled = true
        renderer.shadowMap.type = THREE.PCFShadowMap
        renderer.toneMapping = THREE.ACESFilmicToneMapping
        renderer.outputColorSpace = THREE.SRGBColorSpace
        renderer.domElement.setAttribute("aria-hidden", "true")
        container.append(renderer.domElement)
        this.renderer = renderer

        const scene = new THREE.Scene()
        scene.background = new THREE.Color()
        scene.fog = new THREE.Fog(0x000000, 24, 46)
        const pmrem = new THREE.PMREMGenerator(renderer)
        scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture
        this.scene = scene

        this.camera = new THREE.PerspectiveCamera(38, 1, 0.1, 100)
        this.dirty = true
        this.controls = new OrbitControls(this.camera, renderer.domElement)
        this.controls.addEventListener("change", () => { this.dirty = true })
        Object.assign(this.controls, {enableDamping: true, dampingFactor: 0.08, enablePan: false,
            minDistance: 9, maxDistance: 24, minPolarAngle: 0.12, maxPolarAngle: 1.22, rotateSpeed: 0.6})

        this._applyTheme()
        window.addEventListener("themechange", () => this._applyTheme())
        this._lights()
        this._buildBoard()
        this._buildMarkers()
        this.materials = PIECE_SETS.wood()
        this.look = {piece_set: "wood", board_style: "classic"}

        this.raycaster = new THREE.Raycaster()
        this.pointer = new THREE.Vector2()
        this._bindPointer()
        this._resize()
        new ResizeObserver(() => this._resize()).observe(container)
        this.resetView()
        if (look) this.setLook(look)

        renderer.setAnimationLoop(() => this._frame())
    }

    // ---------------------------------------------------------------- scene setup

    _applyTheme() {
        const css = getComputedStyle(document.documentElement)
        const bg = new THREE.Color(css.getPropertyValue("--bg-alt").trim() || "#f6f7fb")
        this.scene.background.copy(bg)
        this.scene.fog.color.copy(bg)
        if (this.tableMat) {
            const dark = document.documentElement.dataset.theme === "dark"
            this.tableMat.color.set(dark ? 0x23272f : 0xe3e6ee)
        }
        this.dirty = true
    }

    _lights() {
        this.scene.add(new THREE.HemisphereLight(0xfff4e5, 0x20150c, 0.55))
        const sun = new THREE.DirectionalLight(0xfff1dc, 2.2)
        sun.position.set(-6, 14, 7)
        sun.castShadow = true
        sun.shadow.mapSize.set(2048, 2048)
        Object.assign(sun.shadow.camera, {left: -9, right: 9, top: 9, bottom: -9, near: 1, far: 40})
        sun.shadow.bias = -0.0004
        sun.shadow.radius = 4
        this.scene.add(sun)
        const fill = new THREE.DirectionalLight(0xbcd2ff, 0.5)
        fill.position.set(8, 6, -6)
        this.scene.add(fill)
    }

    _buildBoard() {
        const scene = this.scene
        // table
        this.tableMat = new THREE.MeshStandardMaterial({color: 0xe3e6ee, roughness: 0.95})
        const table = new THREE.Mesh(new THREE.PlaneGeometry(80, 80), this.tableMat)
        table.rotation.x = -Math.PI / 2
        table.position.y = -0.42
        table.receiveShadow = true
        scene.add(table)
        this._applyTheme()

        // frame body
        this.boardMats = BOARD_STYLES.classic()
        const frameMat = this.boardMats.frame
        this.frameMeshes = []
        const body = new THREE.Mesh(new THREE.BoxGeometry(9.8, 0.4, 9.8), frameMat)
        body.position.y = -0.22
        body.castShadow = body.receiveShadow = true
        scene.add(body)
        this.frameMeshes.push(body)
        const ring = [[0, -4.45, 9.8, 0.9], [0, 4.45, 9.8, 0.9], [-4.45, 0, 0.9, 8], [4.45, 0, 0.9, 8]]
        for (const [x, z, w, d] of ring) {
            const m = new THREE.Mesh(new THREE.BoxGeometry(w, 0.1, d), frameMat)
            m.position.set(x, 0.03, z)
            m.castShadow = m.receiveShadow = true
            scene.add(m)
            this.frameMeshes.push(m)
        }
        // coordinate labels drawn on a transparent plane over the frame
        this.labelCanvas = document.createElement("canvas")
        this.labelCanvas.width = this.labelCanvas.height = 1024
        this.labelTex = new THREE.CanvasTexture(this.labelCanvas)
        this.labelTex.colorSpace = THREE.SRGBColorSpace
        this.labelTex.anisotropy = 4
        const labels = new THREE.Mesh(new THREE.PlaneGeometry(9.8, 9.8),
            new THREE.MeshBasicMaterial({map: this.labelTex, transparent: true, depthWrite: false}))
        labels.rotation.x = -Math.PI / 2
        labels.position.y = 0.082
        scene.add(labels)
        this._drawLabels()

        // squares
        this.squareMeshes = []
        // Light squares are a warm grey so the maple pieces stand out against them.
        const {light, dark} = this.boardMats
        const geo = new THREE.BoxGeometry(1, 0.06, 1)
        for (let f = 0; f < 8; f++) {
            for (let r = 0; r < 8; r++) {
                const sq = FILES[f] + (r + 1)
                const m = new THREE.Mesh(geo, (f + r) % 2 === 0 ? dark : light)
                const {x, z} = squareToXZ(sq)
                m.position.set(x, -0.03, z)
                m.receiveShadow = true
                m.userData.square = sq
                m.userData.light = (f + r) % 2 !== 0
                scene.add(m)
                this.squareMeshes.push(m)
            }
        }
    }

    _drawLabels() {
        const g = this.labelCanvas.getContext("2d")
        const S = 1024, unit = S / 9.8
        g.clearRect(0, 0, S, S)
        g.fillStyle = this.boardMats?.label || "rgba(216, 189, 146, 0.9)"
        g.font = `700 ${Math.round(unit * 0.34)}px Montserrat, "Helvetica Neue", Arial, sans-serif`
        g.textAlign = "center"
        g.textBaseline = "middle"
        const flip = this.orientation === "black"
        const put = (text, x, y) => {
            g.save()
            g.translate(x, y)
            if (flip) g.rotate(Math.PI)
            g.fillText(text, 0, 0)
            g.restore()
        }
        for (let i = 0; i < 8; i++) {
            const pos = (0.9 + i + 0.5) * unit
            const file = FILES[i]
            put(file.toUpperCase(), pos, S - 0.45 * unit)
            put(file.toUpperCase(), pos, 0.45 * unit)
            put(String(8 - i), 0.45 * unit, pos)
            put(String(8 - i), S - 0.45 * unit, pos)
        }
        this.labelTex.needsUpdate = true
    }

    _buildMarkers() {
        const plane = (color, opacity) => {
            const m = new THREE.Mesh(new THREE.PlaneGeometry(1, 1),
                new THREE.MeshBasicMaterial({color, transparent: true, opacity, depthWrite: false}))
            m.rotation.x = -Math.PI / 2
            m.visible = false
            this.scene.add(m)
            return m
        }
        const outline = () => {
            const c = document.createElement("canvas")
            c.width = c.height = 128
            const g = c.getContext("2d")
            g.strokeStyle = "#e9b949"
            g.lineWidth = 14
            g.strokeRect(9, 9, 110, 110)
            const tex = new THREE.CanvasTexture(c)
            tex.colorSpace = THREE.SRGBColorSpace
            const m = new THREE.Mesh(new THREE.PlaneGeometry(1, 1),
                new THREE.MeshBasicMaterial({map: tex, transparent: true, depthWrite: false, toneMapped: false}))
            m.rotation.x = -Math.PI / 2
            m.visible = false
            this.scene.add(m)
            return m
        }
        this.lastFrom = outline()
        this.lastTo = outline()
        this.selectMarker = plane(0x4eb947, 0.35)
        this.hoverMarker = plane(0xffffff, 0.12)
        // red glow under a king in check
        const c = document.createElement("canvas")
        c.width = c.height = 128
        const g = c.getContext("2d")
        const grad = g.createRadialGradient(64, 64, 4, 64, 64, 64)
        grad.addColorStop(0, "rgba(255,40,40,0.95)")
        grad.addColorStop(1, "rgba(255,40,40,0)")
        g.fillStyle = grad
        g.fillRect(0, 0, 128, 128)
        this.checkMarker = new THREE.Mesh(new THREE.PlaneGeometry(1.3, 1.3),
            new THREE.MeshBasicMaterial({map: new THREE.CanvasTexture(c), transparent: true, depthWrite: false}))
        this.checkMarker.rotation.x = -Math.PI / 2
        this.checkMarker.visible = false
        this.scene.add(this.checkMarker)

        this.dotGeo = new THREE.CylinderGeometry(0.13, 0.13, 0.02, 24)
        this.ringGeo = new THREE.RingGeometry(0.38, 0.47, 36)
        this.hintMat = new THREE.MeshBasicMaterial({color: 0x4eb947, transparent: true, opacity: 0.8, depthWrite: false})
        this.hints = []
    }

    _place(mesh, square, y = 0.01) {
        this.dirty = true
        const {x, z} = squareToXZ(square)
        mesh.position.set(x, y, z)
        if (mesh.visible === false) mesh.visible = true
    }

    // ---------------------------------------------------------------- camera

    /** Switch piece set and/or board design: {piece_set, board_style}. */
    setLook({piece_set, board_style} = {}) {
        if (piece_set && PIECE_SETS[piece_set] && piece_set !== this.look.piece_set) {
            const old = this.materials
            this.materials = PIECE_SETS[piece_set]()
            const apply = (root) => root.traverse((o) => {
                const c = root.userData.color
                if (o.isMesh && c) o.material = this.materials[c]
            })
            this.pieces.forEach(apply)
            this.trayMeshes.forEach(apply)
            Object.values(old).forEach((m) => { m.map?.dispose(); m.dispose() })
            this.look.piece_set = piece_set
        }
        if (board_style && BOARD_STYLES[board_style] && board_style !== this.look.board_style) {
            const old = this.boardMats
            this.boardMats = BOARD_STYLES[board_style]()
            this.frameMeshes.forEach((m) => { m.material = this.boardMats.frame })
            this.squareMeshes.forEach((m) => { m.material = m.userData.light ? this.boardMats.light : this.boardMats.dark })
            for (const k of ["light", "dark", "frame"]) { old[k].map?.dispose(); old[k].dispose() }
            this.look.board_style = board_style
            this._drawLabels()
        }
        this.dirty = true
    }

    resetView() {
        const s = this.orientation === "white" ? 1 : -1
        const far = Math.max(1, 1.3 / (this.aspect || 1.3)) // step back on narrow screens
        this.camera.position.set(0, 9.3 * far, 8.2 * far * s)
        this.controls.target.set(0, -0.6, 0.5 * s)
        this.controls.update()
        this.dirty = true
    }

    setOrientation(color) {
        if (color === this.orientation) return
        this.orientation = color
        this._drawLabels()
        this.resetView()
    }

    _resize() {
        this.dirty = true
        const w = this.container.clientWidth, h = this.container.clientHeight
        if (!w || !h) return
        this.aspect = w / h
        this.renderer.setSize(w, h, false)
        this.camera.aspect = w / h
        this.camera.updateProjectionMatrix()
    }

    // ---------------------------------------------------------------- position

    /** Show `fen`. With `animate`, pieces slide/hop to their new squares and captured
     *  pieces get the capture effect. Without it, everything snaps (load, resync).
     *  Returns how many ms later the moved piece lands. */
    setPosition(fen, animate = false) {
        if (fen === this.lastFen) return 0
        this.lastFen = fen
        const next = parseFen(fen)
        if (!animate || reduceMotion) {
            this._finishTweens()
            for (const mesh of this.pieces.values()) this.scene.remove(mesh)
            this.pieces.clear()
            for (const [sq, code] of next) this.pieces.set(sq, this._newPiece(code, sq))
            this.position = next
            this._rebuildTrays()
            this.dirty = true
            return 0
        }
        this._finishTweens()
        let landing = 0
        const prev = this.position
        const removed = [...prev].filter(([sq, code]) => next.get(sq) !== code)
        const added = [...next].filter(([sq, code]) => prev.get(sq) !== code)
        const newPieces = new Map(this.pieces)
        const used = new Set()
        const captures = []

        // Pieces that moved: match each new arrival with a vacated piece of the same kind.
        for (const [to, code] of added) {
            let match = removed.find(([sq, c]) => !used.has(sq) && c === code && !next.has(sq))
            let promote = false
            if (!match) { // promotion: a pawn of the same colour left its square
                match = removed.find(([sq, c]) => !used.has(sq) && c === code[0] + "p" && !next.has(sq))
                promote = !!match
            }
            if (!match) {
                // Captured-then-reappeared or resync: just create it.
                if (newPieces.has(to)) captures.push({mesh: newPieces.get(to), square: to})
                newPieces.set(to, this._newPiece(code, to))
                continue
            }
            const [from] = match
            used.add(from)
            const mesh = this.pieces.get(from)
            newPieces.delete(from)
            if (newPieces.has(to) && newPieces.get(to) !== mesh) captures.push({mesh: newPieces.get(to), square: to})
            newPieces.set(to, mesh)
            const slide = this._tweenMove(mesh, from, to, code[1] === "n", promote ? code : null, newPieces)
            landing = Math.max(landing, slide.duration * 0.85) // it slows down just above the square
        }
        // Pieces gone without a replacement on their square (en passant victim).
        for (const [sq] of removed) {
            if (used.has(sq) || next.has(sq)) continue
            const mesh = this.pieces.get(sq)
            if (mesh && newPieces.get(sq) === mesh) { newPieces.delete(sq); captures.push({mesh, square: sq}) }
        }
        this.pieces = newPieces
        this.position = next
        captures.forEach((c, i) => c.mesh && this._captureEffect(c.mesh, c.square, i))
        if (!captures.length) this._rebuildTrays()
        return landing
    }

    _newPiece(code, square) {
        const mesh = buildPiece(code[1], this.materials[code[0]])
        if (code[1] === "n") mesh.rotation.y = code[0] === "w" ? 0 : Math.PI
        mesh.userData.code = code
        mesh.userData.color = code[0]
        this._place(mesh, square)
        this.scene.add(mesh)
        return mesh
    }

    _tween(duration, update, done) {
        const t = {start: performance.now(), duration, update, done}
        this.tweens.push(t)
        return t
    }

    _finishTweens() {
        for (const t of this.tweens) { t.update(1); t.done && t.done() }
        this.tweens = []
    }

    _tweenMove(mesh, from, to, hop, promoteTo, pieceMap) {
        const a = squareToXZ(from), b = squareToXZ(to)
        const dist = Math.hypot(b.x - a.x, b.z - a.z)
        const height = hop ? 0.9 : 0.15 + dist * 0.04
        return this._tween(260 + dist * 45, (t) => {
            const e = ease(t)
            mesh.position.set(a.x + (b.x - a.x) * e, 0.01 + Math.sin(Math.PI * e) * height, a.z + (b.z - a.z) * e)
        }, () => {
            if (promoteTo) {
                this.scene.remove(mesh)
                const fresh = this._newPiece(promoteTo, to)
                if (pieceMap.get(to) === mesh) pieceMap.set(to, fresh)
                this._burst(to)
            }
        })
    }

    // ---------------------------------------------------------------- capture effect

    _captureEffect(mesh, square, index) {
        const {x, z} = squareToXZ(square)
        const delay = 150 + index * 80
        const spin = (Math.random() < 0.5 ? -1 : 1) * (4 + Math.random() * 3)
        const drift = (Math.random() - 0.5) * 1.2
        const start = mesh.position.clone()
        setTimeout(() => this._burst(square), delay)
        this._tween(delay + 650, (t) => {
            const local = Math.max(0, (t * (delay + 650) - delay) / 650)
            const e = ease(local)
            mesh.position.set(start.x + drift * e, start.y + 2.2 * e - 0.6 * e * e, start.z - 0.4 * e)
            mesh.rotation.z = spin * e
            mesh.rotation.x = spin * 0.4 * e
            const s = 1 - 0.85 * e
            mesh.scale.setScalar(Math.max(0.05, s))
        }, () => {
            this.scene.remove(mesh)
            this._rebuildTrays()
        })
    }

    _burst(square) {
        if (reduceMotion) return
        const {x, z} = squareToXZ(square)
        const n = 60
        const pos = new Float32Array(n * 3)
        const vel = []
        for (let i = 0; i < n; i++) {
            pos.set([x, 0.3, z], i * 3)
            const a = Math.random() * Math.PI * 2
            const sp = 1.5 + Math.random() * 3
            vel.push([Math.cos(a) * sp, 2 + Math.random() * 4, Math.sin(a) * sp])
        }
        const geo = new THREE.BufferGeometry()
        geo.setAttribute("position", new THREE.BufferAttribute(pos, 3))
        const palette = [new THREE.Color(0xd8bd92), new THREE.Color(0xb08a5a), new THREE.Color(0x2b241e)]
        const cols = new Float32Array(n * 3)
        for (let i = 0; i < n; i++) cols.set(palette[i % 3].toArray(), i * 3)
        geo.setAttribute("color", new THREE.BufferAttribute(cols, 3))
        const mat = new THREE.PointsMaterial({size: 0.09, vertexColors: true, transparent: true, opacity: 1, depthWrite: false})
        const pts = new THREE.Points(geo, mat)
        this.scene.add(pts)
        // flash ring on the square
        const ring = new THREE.Mesh(new THREE.RingGeometry(0.36, 0.4, 4, 1, Math.PI / 4),
            new THREE.MeshBasicMaterial({color: 0x4eb947, transparent: true, opacity: 0.9, depthWrite: false}))
        ring.rotation.x = -Math.PI / 2
        ring.position.set(x, 0.04, z)
        this.scene.add(ring)
        const dur = 800
        let last = 0
        this._tween(dur, (t) => {
            const dt = (t - last) * dur / 1000
            last = t
            for (let i = 0; i < n; i++) {
                vel[i][1] -= 9.8 * dt
                pos[i * 3] += vel[i][0] * dt
                pos[i * 3 + 1] = Math.max(0.02, pos[i * 3 + 1] + vel[i][1] * dt)
                pos[i * 3 + 2] += vel[i][2] * dt
            }
            geo.attributes.position.needsUpdate = true
            mat.opacity = 1 - t
            ring.scale.setScalar(1 + t * 3)
            ring.material.opacity = 0.9 * (1 - t)
        }, () => {
            this.scene.remove(pts, ring)
            geo.dispose(); mat.dispose(); ring.geometry.dispose(); ring.material.dispose()
        })
    }

    // ---------------------------------------------------------------- captured trays

    _rebuildTrays() {
        this.dirty = true
        for (const m of this.trayMeshes) this.scene.remove(m)
        this.trayMeshes = []
        const counts = {w: {}, b: {}}
        for (const code of this.position.values()) counts[code[0]][code[1]] = (counts[code[0]][code[1]] || 0) + 1
        // White pieces that were captured sit on Black's right, Black's on White's right.
        for (const color of ["w", "b"]) {
            const missing = []
            for (const t of TRAY_ORDER) {
                const n = Math.max(0, START_COUNTS[t] - (counts[color][t] || 0))
                for (let i = 0; i < n; i++) missing.push(t)
            }
            const side = color === "w" ? -1 : 1
            missing.forEach((t, i) => {
                const mesh = buildPiece(t, this.materials[color])
                mesh.userData.color = color
                const col = Math.floor(i / 8), row = i % 8
                mesh.scale.setScalar(0.62)
                mesh.position.set(side * (5.5 + col * 0.65), -0.42, side * (3.4 - row * 0.85))
                if (t === "n") mesh.rotation.y = color === "w" ? 0 : Math.PI
                this.scene.add(mesh)
                this.trayMeshes.push(mesh)
            })
        }
    }

    // ---------------------------------------------------------------- highlights

    setHighlights({lastMove = null, check = null} = {}) {
        if (lastMove) {
            this._place(this.lastFrom, lastMove.slice(0, 2), 0.012)
            this._place(this.lastTo, lastMove.slice(2, 4), 0.012)
        } else {
            this.lastFrom.visible = this.lastTo.visible = false
        }
        if (check) this._place(this.checkMarker, check, 0.014)
        else this.checkMarker.visible = false
    }

    // ---------------------------------------------------------------- input

    /** opts: {color: "w"|"b", legalMoves(square) -> [{to, captured?}], onMove(from, to)} */
    enableInput(opts) {
        this.input = opts
        this.renderer.domElement.style.cursor = "pointer"
    }

    disableInput() {
        this.dirty = true
        this.input = null
        this._clearSelection()
        this.hoverMarker.visible = false
        this.renderer.domElement.style.cursor = ""
    }

    _clearSelection() {
        this.dirty = true
        this.selected = null
        this.selectMarker.visible = false
        for (const h of this.hints) this.scene.remove(h)
        this.hints = []
    }

    _select(square) {
        this._clearSelection()
        const moves = this.input.legalMoves(square)
        if (!moves.length) return
        this.selected = {square, moves}
        this._place(this.selectMarker, square, 0.013)
        const seen = new Set()
        for (const m of moves) {
            if (seen.has(m.to)) continue
            seen.add(m.to)
            const hint = new THREE.Mesh(m.captured ? this.ringGeo : this.dotGeo, this.hintMat)
            if (m.captured) hint.rotation.x = -Math.PI / 2
            this._place(hint, m.to, 0.02)
            this.scene.add(hint)
            this.hints.push(hint)
        }
        this._lift(square)
    }

    _lift(square) {
        const mesh = this.pieces.get(square)
        if (!mesh || reduceMotion) return
        this._tween(160, (t) => { mesh.position.y = 0.01 + Math.sin(Math.PI * t) * 0.25 })
    }

    _squareAt(clientX, clientY) {
        const rect = this.renderer.domElement.getBoundingClientRect()
        this.pointer.set(((clientX - rect.left) / rect.width) * 2 - 1, -((clientY - rect.top) / rect.height) * 2 + 1)
        this.raycaster.setFromCamera(this.pointer, this.camera)
        // A tap on a piece's body means that piece's square, even when the pointer is
        // above the square behind it. Otherwise use the point on the board plane (y = 0).
        const owner = new Map()
        for (const [sq, mesh] of this.pieces) owner.set(mesh, sq)
        for (const h of this.raycaster.intersectObjects([...this.pieces.values()], true)) {
            for (let o = h.object; o; o = o.parent) if (owner.has(o)) return owner.get(o)
        }
        const hit = new THREE.Vector3()
        if (!this.raycaster.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), hit)) return null
        const f = Math.floor(hit.x + 4), r = Math.floor(4 - hit.z)
        if (f < 0 || f > 7 || r < 0 || r > 7) return null
        return FILES[f] + (r + 1)
    }

    _bindPointer() {
        const el = this.renderer.domElement
        let down = null
        el.addEventListener("pointerdown", (e) => { down = {x: e.clientX, y: e.clientY} })
        el.addEventListener("pointerup", (e) => {
            if (!down) return
            const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y)
            down = null
            if (moved > 8) return // that was a camera drag, not a tap
            this._tap(this._squareAt(e.clientX, e.clientY))
        })
        el.addEventListener("pointermove", (e) => {
            if (!this.input || e.pointerType !== "mouse") return
            const sq = this._squareAt(e.clientX, e.clientY)
            if (sq) this._place(this.hoverMarker, sq, 0.011)
            else { this.hoverMarker.visible = false; this.dirty = true }
        })
        el.addEventListener("pointerleave", () => { this.hoverMarker.visible = false; this.dirty = true })
    }

    _tap(square) {
        if (!this.input || !square) return
        const code = this.position.get(square)
        if (this.selected) {
            const target = this.selected.moves.find((m) => m.to === square)
            if (target) {
                const from = this.selected.square
                this._clearSelection()
                this.input.onMove(from, square)
                return
            }
        }
        if (code && code[0] === this.input.color) this._select(square)
        else this._clearSelection()
    }

    /** Screen coordinates of a square's centre (used by automated browser tests). */
    screenPoint(square) {
        const {x, z} = squareToXZ(square)
        const v = new THREE.Vector3(x, 0, z).project(this.camera)
        const rect = this.renderer.domElement.getBoundingClientRect()
        return {x: rect.left + (v.x + 1) / 2 * rect.width, y: rect.top + (1 - v.y) / 2 * rect.height}
    }

    // ---------------------------------------------------------------- loop

    _frame() {
        const now = performance.now()
        this.tweens = this.tweens.filter((t) => {
            const p = Math.min(1, (now - t.start) / t.duration)
            t.update(p)
            if (p >= 1) { t.done && t.done(); return false }
            return true
        })
        if (this.checkMarker.visible) {
            this.checkMarker.material.opacity = 0.75 + Math.sin(now / 180) * 0.25
            this.dirty = true
        }
        this.controls.update()
        // Only draw when something changed, to save battery when nobody is moving.
        if (this.dirty || this.tweens.length) {
            this.renderer.render(this.scene, this.camera)
            this.dirty = false
        }
    }
}
