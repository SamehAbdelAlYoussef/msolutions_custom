import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

// Land cells between 20E-64E and 10N-46N, one character each, every 0.44
// degrees: a letter for a country with clients, "." for other land. Made from
// the world map that ships with Odoo (spreadsheet/static/topojson).
const ROWS = [
    "........................       ....      .........................          ........................",
    "......................       ......     .......................            .........................",
    "......................         ....... .......................          ............................",
    "....................          ...       .....................          .............................",
    "....................                       ...................        ..............................",
    "....................                        ..................        ..............................",
    "...................                           ggg..............        .............................",
    "..................                              ggggg..........          ...........................",
    "..................                               ggggggggg......           .........................",
    "..................                               gggggggggg.....          .. .......................",
    "...................         .........             gggggggggg......            ......................",
    ".................... ..   ..............       ......gg....g......            ......................",
    ".........     ...    ...............................................       .. ......................",
    "...... ...    . .....................................................     ..........................",
    ".......         ....................................................        ........................",
    ".......       .....................................................        .........................",
    "  .....         ...................................................          .......................",
    "  ......       ...................................................           .......................",
    "   .......     ...................................................           .......................",
    "   ....         ..................................................           .......................",
    "    ...          ..................................iiii...............        ......................",
    "    ...          ................ ......yy...yyyyyiiiiiii...............  ..........................",
    "                      ..    .....   ..yyyyyyyyyyyiiiiiiiii..........................................",
    "                                     yyyyyyyyyyyyiiiiiiiii..........................................",
    "         .                           yyyyyyyyyyyyiiiiiiiiiii........................................",
    "           ...              ....    yyyyyyyyyyyyiiiiiiiiiii.........................................",
    "                                     .yyyyyyyyyyiiiiiiiiiii.........................................",
    "                                    .yyyyyyyyyiiiiiiiiiiii..........................................",
    "                                   ..yyyyyyyyiiiiiiiiiiiiii.........................................",
    "                                   .yyyyyyjiiiiiiiiiiiiiiii.........................................",
    "    .                             ..yyyyyjjjiiiiiiiiiiiiiiiii.......................................",
    " ......                           .jjjjjjjjiiiiiiiiiiiiiiiiiii......................................",
    "...........                       ..jjjjjjjssssiiiiiiiiiiiiiiii.....................................",
    "............eeee       eee       ..jjjjsssssssssiiiiiiiiiiiiiii.....................................",
    " ..........eeeeeeeee  eeeeeeee  e...jjjjsssssssssssiiiiiiiiiiii.....................................",
    "...........eeeeeeeeeeeeeeeeeeeeee..jjjjjjsssssssssssiiiiiiiiiiii....................................",
    "...........eeeeeeeeeeeeeeeeeeeeeee.jjjjjssssssssssssssiiiiiiiiiii. .................................",
    "...........eeeeeeeeeeeeeeeeeeeeeeejjjjssssssssssssssssiiiiiii...     ...............................",
    "............eeeeeeeeeeeeeeeeeeeeeessjsssssssssssssssssssiiiii...      ..............................",
    "...........eeeeeeeeeeeeeeeeeeeeee sssssssssssssssssssssssssssss.      ..............................",
    "............eeeeeeeeeeeeeeeeeeeee sssssssssssssssssssssssssssssss      .............................",
    "...........eeeeeeeeeeeeeeeeeee e   ssssssssssssssssssssssssssssss      .............................",
    "............eeeeeeeeeeeeeeeeeee     sssssssssssssssssssssssssssssss        .........................",
    "...........eeeeeeeeeeeeeeeeeeee     sssssssssssssssssssssssssssssss        ....... .................",
    "............eeeeeeeeeeeeeeeeeeee     ssssssssssssssssssssssssssssssss         ..     ...............",
    "...........eeeeeeeeeeeeeeeeeeeee     ssssssssssssssssssssssssssssssss             .  ...............",
    "............eeeeeeeeeeeeeeeeeeeee      ssssssssssssssssssssssssssssss  q          u  ...............",
    "...........eeeeeeeeeeeeeeeeeeeeee      ssssssssssssssssssssssssssssss qq        uuu        .........",
    "............eeeeeeeeeeeeeeeeeeeeee     sssssssssssssssssssssssssssssssqq        uu.",
    "...........eeeeeeeeeeeeeeeeeeeeeeee     ssssssssssssssssssssssssssssssss      uuu..",
    "............eeeeeeeeeeeeeeeeeeeeeeee      ssssssssssssssssssssssssssssssuuuuuuuuuu...",
    "...........eeeeeeeeeeeeeeeeeeeeeeee       ssssssssssssssssssssssssssssssuuuuuuuuu.......",
    "............eeeeeeeeeeeeeeeeeeeeeeee       ssssssssssssssssssssssssssssssuuuuuuuu........",
    "...........eeeeeeeeeeeeeeeeeeeeeeeeee      ssssssssssssssssssssssssssssssssssuuu..........",
    "............eeeeeeeeeeeeeeeeeeeeeeeeee      sssssssssssssssssssssssssssssssssssss..........",
    "......................................     ssssssssssssssssssssssssssssssssssssss.........",
    ".......................................     sssssssssssssssssssssssssssssssssssss.........",
    ".......................................     ssssssssssssssssssssssssssssssssssss........",
    ".......................................      sssssssssssssssssssssssssssssssssss........",
    ".......................................       ssssssssssssssssssssssssssssssssss......",
    "........................................        sssssssssssssssssssssssssssss.........",
    ".......................................         ssssssssssssssssssssssssss............",
    "........................................         sssssssssssssssssss................",
    ".........................................        ssssssssssssssss..................",
    "...........................................       ssssssssssssss.................",
    "...........................................        ss.s..ssssss.................",
    "............................................        s......................... .",
    "...........................................         ......................",
    "............................................        ......................",
    ".............................................       .....................",
    "..............................................      ...................",
    "...............................................     ................",
    ".................................................    ..............",
    ".................................................    ..........",
    "...................................................  .........",
    "...................................................  .....",
    ".....................................................",
    ".....................................................",
    "....................................................                 ..",
    ".....................................................           .......",
    "......................................................       ..........",
];
const STEP = 0.44;
const CENTER = [43, 29];
const HOME = [31.24, 30.04]; // Cairo

const VERTEX = `
attribute vec3 a; attribute float c;
uniform vec2 uS; uniform float uT, uOn, uWas, uK, uR; uniform vec2 uP;
varying float v, g;
void main() {
    float on = (c == uOn ? uK : 0.) + (c == uWas ? 1. - uK : 0.);
    float wave = sin(a.x * .55 + uT * 1.1) * cos(a.y * .5 - uT * .8);
    vec3 p = vec3(a.x, -a.y, a.z + wave * .14 + on * (1.9 + wave * .5));
    float r = uP.x * .16, t = .74 + uP.y * .10;
    p.xy = mat2(cos(r), -sin(r), sin(r), cos(r)) * p.xy;
    vec3 q = vec3(p.x, p.y * cos(t) + p.z * sin(t), p.y * sin(t) - p.z * cos(t));
    float w = 1. / (1. + q.z * .021);
    gl_Position = vec4(q.x * w * uR * 2. / uS.x, q.y * w * uR * 2. / uS.y, 0., 1.);
    float size = c < 0. ? .11 : .10 + on * .055 + (c > 0. ? .025 : 0.);
    gl_PointSize = size * uR * w * 2.;
    v = c < 0. ? a.z * .0 + 1. : c == 0. ? .16 : .42 + on * .58;
    g = c < 0. ? 1. : on;
}`;
const FRAGMENT = `
precision mediump float; varying float v, g;
void main() {
    float d = length(gl_PointCoord - .5);
    float a = smoothstep(.5, .36, d) * v;
    gl_FragColor = vec4(mix(vec3(.95, .94, .93), vec3(.90, .74, .42), g) * a, a);
}`;

/**
 * Map of the countries Sameh has clients in. The list beside it is plain HTML;
 * pointing at a country, or waiting, lifts its dots and draws the way there
 * from Cairo. Without WebGL the list alone remains.
 */
export class SamehMap extends Interaction {
    static selector = ".sh-map";
    dynamicContent = {
        ".sh-land": {
            "t-on-pointerenter": (ev) => this.pick(ev.currentTarget, true),
            "t-on-focusin": (ev) => this.pick(ev.currentTarget, true),
            "t-on-click": (ev) => this.pick(ev.currentTarget, true),
        },
        _window: { "t-on-resize": () => this.measure() },
        _document: { "t-on-pointermove": (ev) => this.lean(ev) },
    };

    start() {
        this.lands = [...this.el.querySelectorAll(".sh-land")];
        this.canvas = this.el.querySelector("canvas");
        this.still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        this.lean_ = [0, 0];
        this.at = [0, 0];
        this.on = this.was = 0;
        this.k = 1;
        this.active = this.lands[0];
        // The drawing is prepared only when the visitor gets near the map.
        const near = new IntersectionObserver((entries) => {
            if (entries.some((entry) => entry.isIntersecting)) {
                near.disconnect();
                this.protectSyncAfterAsync(() => this.prepare())();
            }
        }, { rootMargin: "400px 0px" });
        near.observe(this.canvas);
        this.registerCleanup(() => near.disconnect());
    }

    prepare() {
        const gl = (this.gl = this.canvas.getContext("webgl", { alpha: true, antialias: false }));
        if (!gl || !this.compile(gl)) {
            this.canvas.remove();
            this.gl = null;
            return;
        }
        this.measure();
        const first = this.active;
        this.active = null;
        this.pick(first);
        const observer = new IntersectionObserver(([entry]) => {
            this.seen = entry.isIntersecting;
            this.wake();
        });
        observer.observe(this.canvas);
        const timer = setInterval(() => {
            if (this.seen && !this.held && !this.still && !document.hidden) {
                this.pick(this.lands[(this.lands.indexOf(this.active) + 1) % this.lands.length]);
            }
        }, 3200);
        this.registerCleanup(() => {
            observer.disconnect();
            clearInterval(timer);
            cancelAnimationFrame(this.raf);
        });
    }

    compile(gl) {
        const program = gl.createProgram();
        for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
            const shader = gl.createShader(type);
            gl.shaderSource(shader, source);
            gl.compileShader(shader);
            gl.attachShader(program, shader);
        }
        gl.linkProgram(program);
        if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
            return false;
        }
        gl.useProgram(program);
        const points = [];
        const sums = {};
        ROWS.forEach((row, j) => {
            [...row].forEach((ch, i) => {
                if (ch === " ") {
                    return;
                }
                const lon = 20 + i * STEP + (j % 2 ? STEP / 2 : 0);
                const lat = 46 - j * STEP;
                const code = ch === "." ? 0 : ch.charCodeAt(0);
                points.push(...this.place(lon, lat), 0, code);
                if (code) {
                    const s = (sums[code] ||= [0, 0, 0]);
                    s[0] += lon;
                    s[1] += lat;
                    s[2]++;
                }
            });
        });
        this.middle = Object.fromEntries(Object.entries(sums).map(([c, s]) => [c, [s[0] / s[2], s[1] / s[2]]]));
        this.count = points.length / 4;
        this.mapBuffer = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, this.mapBuffer);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(points), gl.STATIC_DRAW);
        this.wayBuffer = gl.createBuffer();
        this.aPlace = gl.getAttribLocation(program, "a");
        this.aCode = gl.getAttribLocation(program, "c");
        gl.enableVertexAttribArray(this.aPlace);
        gl.enableVertexAttribArray(this.aCode);
        this.u = {};
        for (const name of ["uS", "uT", "uOn", "uWas", "uK", "uR", "uP"]) {
            this.u[name] = gl.getUniformLocation(program, name);
        }
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        return true;
    }

    place(lon, lat) {
        return [(lon - CENTER[0]) * 0.88, CENTER[1] - lat];
    }

    pick(land, held = false) {
        this.held = this.held || held;
        if (land === this.active) {
            return;
        }
        this.active?.classList.remove("is-on");
        land.classList.add("is-on");
        this.active = land;
        this.was = this.on;
        this.on = land.dataset.land.charCodeAt(0);
        this.k = this.still ? 1 : 0;
        this.wake();
    }

    lean(ev) {
        if (ev.pointerType === "mouse" && !this.still) {
            this.lean_ = [ev.clientX / window.innerWidth - 0.5, ev.clientY / window.innerHeight - 0.5];
        }
    }

    measure() {
        if (!this.gl) {
            return;
        }
        const ratio = Math.min(window.devicePixelRatio || 1, 2);
        this.canvas.width = this.canvas.clientWidth * ratio;
        this.canvas.height = this.canvas.clientHeight * ratio;
        this.wake();
    }

    wake() {
        if (this.gl && !this.raf) {
            this.last = performance.now();
            this.raf = requestAnimationFrame((now) => this.frame(now));
        }
    }

    draw(buffer, count) {
        const gl = this.gl;
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        gl.vertexAttribPointer(this.aPlace, 3, gl.FLOAT, false, 16, 0);
        gl.vertexAttribPointer(this.aCode, 1, gl.FLOAT, false, 16, 12);
        gl.drawArrays(gl.POINTS, 0, count);
    }

    frame(now) {
        this.raf = 0;
        const gl = this.gl;
        const dt = Math.min((now - this.last) / 1000, 0.05);
        this.last = now;
        this.k = Math.min(1, this.k + dt / 0.9);
        const ease = 1 - Math.pow(1 - this.k, 4);
        this.at = this.at.map((v, i) => v + (this.lean_[i] - v) * Math.min(1, dt * 3));
        const { width: w, height: h } = this.canvas;
        gl.viewport(0, 0, w, h);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.uniform2f(this.u.uS, w, h);
        gl.uniform1f(this.u.uT, this.still ? 0 : now / 1000);
        gl.uniform1f(this.u.uOn, this.on);
        gl.uniform1f(this.u.uWas, this.was || -99);
        gl.uniform1f(this.u.uK, ease);
        gl.uniform1f(this.u.uR, Math.max(w / 40, h / 31));
        gl.uniform2f(this.u.uP, this.at[0], this.at[1]);
        this.draw(this.mapBuffer, this.count);
        const to = this.middle[this.on];
        if (to && this.on !== 101) {
            const from = this.place(...HOME);
            const end = this.place(...to);
            const far = Math.hypot(end[0] - from[0], end[1] - from[1]);
            const steps = Math.max(14, Math.round(far * 3.2));
            const way = [];
            for (let i = 0; i <= steps * ease; i++) {
                const t = i / steps;
                way.push(from[0] + (end[0] - from[0]) * t, from[1] + (end[1] - from[1]) * t, Math.sin(Math.PI * t) * far * 0.3 + t * 1.9, -1);
            }
            gl.bindBuffer(gl.ARRAY_BUFFER, this.wayBuffer);
            gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(way), gl.DYNAMIC_DRAW);
            this.draw(this.wayBuffer, way.length / 4);
        }
        if (this.seen && !document.hidden && (!this.still || this.k < 1)) {
            this.raf = requestAnimationFrame((time) => this.frame(time));
        }
    }
}

registry.category("public.interactions").add("sameh_theme.map", SamehMap);
