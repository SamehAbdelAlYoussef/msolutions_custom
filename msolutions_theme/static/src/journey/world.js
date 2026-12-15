import { launcherSpot, loadOdooShapes, makePapers, makeScreen, SCREEN } from "./props";

/** Scroll length of the journey, in timeline units. */
export const LENGTH = 6.7;

/**
 * Hero, then the five steps of a project. `fade` is when the scene's ground
 * takes over from the one before it; `stop` is where its button scrolls to.
 */
export const SCENES = [
    { ground: "#f6f1f5", stop: 0 },
    { ground: "#e8dde5", fade: [0.45, 0.95], stop: 1.35 },
    { ground: "#f6f1f5", fade: [1.7, 2.2], stop: 2.65 },
    { ground: "#ffffff", fade: [2.95, 3.45], stop: 4.0 },
    { ground: "#f6f1f5", fade: [4.2, 4.7], stop: 5.1 },
    { ground: "#f3ecf1", fade: [5.35, 5.85], stop: 6.4 },
];

// The solution map: app, place on the board, and what feeds what.
const BOARD = {
    crm: [1.75, 2.75],
    sale_management: [0, 2.75],
    account: [-1.75, 2.75],
    purchase: [1.75, 1.35],
    stock: [0, 1.35],
    point_of_sale: [-1.75, 1.35],
    hr: [1.75, -0.05],
    mrp: [0, -0.05],
    project: [-1.75, -0.05],
};
const LINKS = [
    ["crm", "sale_management"],
    ["sale_management", "account"],
    ["sale_management", "stock"],
    ["purchase", "stock"],
    ["stock", "point_of_sale"],
    ["point_of_sale", "account"],
    ["mrp", "stock"],
    ["hr", "mrp"],
    ["project", "mrp"],
];
// Today's files, laid out in two rows: x, y, z, then rotation.
const FILES = [
    [-1.45, 2.28, 0, 0, 0.2, 0],
    [0, 2.28, 0, 0, 0.2, 0],
    [1.45, 2.28, 0, 0, 0.2, 0],
    [-1.45, 0.72, 0, 0, 0.2, 0],
    [0, 0.72, 0, 0, 0.2, 0],
    [1.45, 0.72, 0, 0, 0.2, 0],
];

const BACKDROP = {
    vertexShader: `
        void main() { gl_Position = vec4(position.xy, 1.0, 1.0); }
    `,
    fragmentShader: `
        precision highp float;
        uniform vec2 uSize;
        uniform float uFade;
        uniform vec3 uFrom, uTo;

        void main() {
            vec2 uv = gl_FragCoord.xy / uSize;
            vec3 color = mix(uFrom, uTo, smoothstep(0.0, 1.0, uFade));
            // A soft daylight band, so the flat colour has depth.
            float s = uv.x * 0.85 + uv.y * 0.75 * uSize.y / uSize.x * 1.6;
            float band = smoothstep(0.28, 0.48, s) * (1.0 - smoothstep(0.58, 0.82, s));
            gl_FragColor = vec4(color * (0.98 + 0.02 * band), 1.0);
        }
    `,
};

const clamp01 = (value) => Math.min(1, Math.max(0, value));
const progress = (value, from, to) => clamp01((value - from) / (to - from));
const ease = (value) => value * value * (3 - 2 * value);

export class JourneyWorld {
    static async create(canvas, labels) {
        return new JourneyWorld(canvas, labels, await loadOdooShapes());
    }

    /**
     * @param {HTMLCanvasElement} canvas
     * @param {{el: HTMLElement, app: string}[]} labels app names of the solution map
     */
    constructor(canvas, labels, shapes) {
        const { THREE } = window;
        this.labels = labels;
        this.shapes = shapes;
        this.pointer = { x: 0, y: 0, sx: 0, sy: 0 };
        this.view = { width: 1, height: 1, portrait: false };
        // The text sits on the reading side, the objects on the other one.
        this.side = getComputedStyle(canvas.parentElement || document.body).direction === "rtl" ? 1 : -1;
        this.quality = 1;
        this.slow = 0;
        this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
        this.renderer.toneMapping = THREE.NeutralToneMapping;
        this.renderer.shadowMap.enabled = true;
        this.renderer.shadowMap.type = THREE.PCFShadowMap;
        this.scene = new THREE.Scene();
        this.camera = new THREE.PerspectiveCamera(30, 1, 0.1, 60);
        this.point = new THREE.Vector3();
        this._light();
        this._backdrop();
        this._props();
        this._timeline();
    }

    _light() {
        const { THREE } = window;
        const pmrem = new THREE.PMREMGenerator(this.renderer);
        this.environment = pmrem.fromScene(new THREE.RoomEnvironment(), 0.04);
        this.scene.environment = this.environment.texture;
        this.scene.environmentIntensity = 0.75;
        pmrem.dispose();
        const sun = new THREE.DirectionalLight("#ffffff", 2.2);
        sun.position.set(-3.5, 7, 7);
        sun.castShadow = true;
        sun.shadow.mapSize.set(1024, 1024);
        Object.assign(sun.shadow.camera, { left: -5, right: 5, top: 5, bottom: -4, near: 1, far: 20 });
        sun.shadow.radius = 6;
        sun.shadow.bias = -0.0005;
        sun.shadow.normalBias = 0.02;
        this.scene.add(sun);
        this.floor = new THREE.Mesh(
            new THREE.PlaneGeometry(60, 40).rotateX(-Math.PI / 2),
            new THREE.ShadowMaterial({ color: "#1d0714", opacity: 0 })
        );
        this.floor.receiveShadow = true;
        this.scene.add(this.floor);
    }

    _backdrop() {
        const { THREE } = window;
        // The shader writes screen colours as they are, so keep them unconverted.
        this.grounds = SCENES.map(({ ground }) => {
            const value = parseInt(ground.slice(1), 16);
            return new THREE.Vector3(value >> 16, (value >> 8) & 255, value & 255).divideScalar(255);
        });
        this.backdrop = new THREE.ShaderMaterial({
            ...BACKDROP,
            depthTest: false,
            depthWrite: false,
            toneMapped: false,
            uniforms: {
                uSize: { value: new THREE.Vector2(1, 1) },
                uFade: { value: 0 },
                uFrom: { value: this.grounds[0] },
                uTo: { value: this.grounds[1] },
            },
        });
        const sheet = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), this.backdrop);
        sheet.frustumCulled = false;
        sheet.renderOrder = -1;
        this.scene.add(sheet);
    }

    _props() {
        const { THREE } = window;
        this.scene.add(this.shapes.logo, ...this.shapes.icons.map((icon) => icon.group));
        this.papers = makePapers();
        this.scene.add(...this.papers);
        this.screen = makeScreen();
        this.scene.add(this.screen.group);

        const pipe = new THREE.MeshStandardMaterial({ color: "#714b67", roughness: 0.5 });
        const pulse = new THREE.MeshStandardMaterial({ color: "#b37a4e", roughness: 0.3 });
        this.links = LINKS.map(([from, to]) => {
            const a = new THREE.Vector3(...BOARD[from], -0.22);
            const b = new THREE.Vector3(...BOARD[to], -0.22);
            const length = a.distanceTo(b);
            const geometry = new THREE.CylinderGeometry(0.028, 0.028, length, 10);
            geometry.translate(0, length / 2, 0); // grows from its first app
            const mesh = new THREE.Mesh(geometry, pipe);
            mesh.position.copy(a);
            mesh.quaternion.setFromUnitVectors(
                new THREE.Vector3(0, 1, 0),
                b.clone().sub(a).normalize()
            );
            const dot = new THREE.Mesh(new THREE.SphereGeometry(0.075, 16, 12), pulse);
            this.scene.add(mesh, dot);
            return { mesh, dot, a, b };
        });
    }

    /** Everything that depends on scroll only. Times are in scene units. */
    _timeline() {
        const { gsap } = window;
        const s = (this.state = {
            intro: 0,
            orbit: 1, // icons circle the logo, then the screen
            logo: 1,
            logoY: 1.5,
            map: 0, // icons sit on the solution map
            links: 0,
            launcher: 0, // icons sit on the launcher
            final: 0,
            papers: 0,
            send: 0, // papers fly into the screen
            screenY: -4.2,
            screenTurn: 0.5,
            showLauncher: 0,
            showLive: 0,
            floor: 0,
            camera: { y: 1.55, z: 8.4, ty: 1.2 },
        });
        const tl = (this.timeline = gsap.timeline({
            paused: true,
            defaults: { ease: "power2.inOut" },
        }));
        // 1. The files the company works with today.
        tl.to(s, { orbit: 0, logo: 0, duration: 0.42, ease: "power2.in" }, 0.2);
        tl.to(s, { papers: 1, duration: 0.6, ease: "none" }, 0.55);
        tl.to(s.camera, { y: 1.9, z: 8.2, ty: 1.5, duration: 0.5 }, 0.5);
        // 2. They become a map of connected apps.
        tl.to(s, { papers: 0, duration: 0.42, ease: "none" }, 1.68);
        tl.to(s, { map: 1, duration: 0.62, ease: "none" }, 1.82);
        tl.to(s, { links: 1, duration: 0.4, ease: "none" }, 2.3);
        tl.to(s.camera, { y: 1.7, z: 9.6, ty: 1.3, duration: 0.5 }, 1.75);
        tl.to(s, { links: 0, duration: 0.15, ease: "none" }, 2.88);
        tl.to(s, { map: 0, duration: 0.35, ease: "none" }, 2.92);
        // 3. The data moves in.
        tl.to(s, { screenY: 0, duration: 0.5, ease: "power3.out" }, 3.0);
        tl.to(s, { screenTurn: 0.26, duration: 1.2 }, 3.0);
        tl.to(s, { floor: 0.26, duration: 0.3 }, 3.1);
        tl.to(s.camera, { y: 2.0, z: 8.8, ty: 1.45, duration: 0.5 }, 2.95);
        tl.to(s, { send: 1, duration: 0.82, ease: "none" }, 3.35);
        // 4. The team's launcher.
        tl.to(s, { showLauncher: 1, duration: 0.15, ease: "none" }, 4.32);
        tl.to(s, { launcher: 1, duration: 0.6, ease: "none" }, 4.3);
        tl.to(s, { screenTurn: -0.2, duration: 1 }, 4.3);
        tl.to(s.camera, { z: 7.9, ty: 1.55, duration: 0.5 }, 4.3);
        // 5. Live, with everything around it.
        tl.to(s, { showLive: 1, duration: 0.1, ease: "none" }, 5.38);
        tl.to(s, { launcher: 0, final: 1, duration: 0.5, ease: "none" }, 5.45);
        tl.to(s, { screenTurn: 0.16, duration: 0.8 }, 5.4);
        tl.to(s.camera, { y: 2.1, z: 9.8, ty: 1.6, duration: 0.6 }, 5.4);
        tl.to({}, { duration: 0.01 }, LENGTH - 0.01);

        // The only motion the page starts by itself.
        this.entrance = gsap.to(s, { intro: 1, duration: 1.5, ease: "power3.out", delay: 0.05 });
    }

    setPointer(x, y) {
        this.pointer.x = x;
        this.pointer.y = y;
    }

    /** @param {{top: number, bottom: number}[]} rooms free space of each scene, used on phones */
    resize(width, height, rooms = this.view.rooms) {
        if (!width || !height) {
            return;
        }
        const portrait = width < 900;
        this.view = { width, height, portrait, rooms };
        this.room = null;
        const ratio = Math.min(window.devicePixelRatio || 1, portrait ? 2 : 1.5) * this.quality;
        this.renderer.setPixelRatio(ratio);
        this.renderer.setSize(width, height, false);
        this.camera.aspect = width / height;
        // Objects move away from the text; phones are placed in _stepBack().
        if (!portrait) {
            this.camera.setViewOffset(width, height, width * 0.19 * this.side, 0, width, height);
        }
        this.camera.updateProjectionMatrix();
        this.backdrop.uniforms.uSize.value.set(width * ratio, height * ratio);
    }

    /**
     * Phones: put the scene right under its text, and step back until it fits
     * both the width and the room that is left.
     * @returns {number} camera distance factor
     */
    _stepBack(time, follow) {
        const { width, height, portrait, rooms } = this.view;
        if (!portrait) {
            return 1;
        }
        let index = 0;
        while (index < SCENES.length - 1 && time > SCENES[index + 1].fade[0]) {
            index++;
        }
        const { top, bottom } = rooms[index];
        const room = Math.max(height * 0.2, bottom - top);
        const far = Math.min(4, Math.max(1.3, (1.02 * height) / width, (1.02 * height) / room));
        // A monitor is wider than it is tall, so it sits closer to the text.
        const tall = (index === 3 || index === 4 ? 0.85 : 1.02) * (height / far);
        const centre = top + Math.min(room, tall) / 2;
        this.room ??= { far, centre };
        this.room.far += (far - this.room.far) * follow;
        this.room.centre += (centre - this.room.centre) * follow;
        this.camera.setViewOffset(width, height, 0, height / 2 - this.room.centre, width, height);
        return this.room.far;
    }

    /** Draw fewer pixels on a machine that cannot keep up. */
    _adapt(delta) {
        this.slow = delta > 0.028 ? this.slow + 1 : Math.max(0, this.slow - 1);
        if (this.slow > 45 && this.quality > 0.6) {
            this.slow = 0;
            this.quality *= 0.8;
            this.resize(this.view.width, this.view.height);
        }
    }

    /** @param {number} time timeline position, 0..LENGTH */
    render(time, seconds, delta) {
        this._adapt(delta);
        this.timeline.time(time);
        const s = this.state;
        const p = this.pointer;
        const follow = 1 - Math.exp(-delta * 4);
        p.sx += (p.x - p.sx) * follow;
        p.sy += (p.y - p.sy) * follow;

        this._renderBackdrop(time);
        this._renderIcons(seconds);
        this._renderPapers(seconds);
        this._renderLinks(seconds);
        this._renderScreen();
        this.floor.material.opacity = s.floor;
        this.floor.visible = s.floor > 0.01;

        const far = this._stepBack(time, follow);
        const { y, z, ty } = s.camera;
        this.camera.position.set(p.sx * 0.45, ty + (y - ty + p.sy * 0.25) * far, z * far);
        this.camera.lookAt(0, ty, 0);
        this.renderer.render(this.scene, this.camera);
        this._renderLabels();
    }

    _renderBackdrop(time) {
        let index = 1;
        while (index < SCENES.length - 1 && time > SCENES[index].fade[1]) {
            index++;
        }
        const uniforms = this.backdrop.uniforms;
        uniforms.uFade.value = progress(time, ...SCENES[index].fade);
        uniforms.uFrom.value = this.grounds[index - 1];
        uniforms.uTo.value = this.grounds[index];
    }

    _renderIcons(seconds) {
        const s = this.state;
        const { logo, icons } = this.shapes;
        const shown = s.logo * s.intro;
        logo.visible = shown > 0.01;
        logo.scale.setScalar(Math.max(0.001, shown));
        logo.position.set(0, s.logoY, 0);
        logo.rotation.set(
            -this.pointer.sy * 0.18,
            -0.32 + Math.sin(seconds * 0.5) * 0.1 + this.pointer.sx * 0.45 + (1 - s.intro) * -1.6,
            0
        );
        const turn = this.screen.group.rotation.y;
        icons.forEach(({ group, tile, app }, i) => {
            const n = icons.length;
            // Where each arrangement wants this icon, and how strongly.
            const angle = (i / n) * Math.PI * 2 + seconds * 0.07;
            const orbit = clamp01(s.orbit) * s.intro;
            const last = ease(progress(s.final, (i / n) * 0.5, (i / n) * 0.5 + 0.5));
            const board = BOARD[app];
            const onMap = board ? ease(progress(s.map, (i / n) * 0.6, (i / n) * 0.6 + 0.4)) : 0;
            const onScreen = ease(progress(s.launcher, (i / n) * 0.6, (i / n) * 0.6 + 0.4));

            let [x, y, z, size, turnY] = [0, 1.5, 0, 0, 0];
            if (last > 0) {
                const spot = launcherSpot(i);
                const radius = [2.45, 1.75];
                x = Math.cos(angle) * radius[0] * last + spot.x * (1 - last);
                y = (1.75 + Math.sin(angle) * radius[1]) * last + spot.y * (1 - last);
                z = -0.5 * last + 0.2 * (1 - last);
                size = 0.5 * last + 0.36 * (1 - last);
                turnY = Math.sin(seconds * 0.6 + i) * 0.35 * last + turn * (1 - last);
            } else if (onScreen > 0) {
                const spot = launcherSpot(i);
                const arc = Math.sin(onScreen * Math.PI);
                x = spot.x * Math.cos(turn) * onScreen + (1 - onScreen) * (i % 2 ? 4 : -5);
                y = spot.y + arc * 0.7;
                z = -spot.x * Math.sin(turn) + 0.07 + (1 - onScreen) * 3;
                size = 0.36;
                turnY = turn + (1 - onScreen) * 5;
            } else if (onMap > 0) {
                x = board[0];
                y = board[1] + (1 - onMap) * 0.5;
                size = 0.62 * onMap;
                turnY = (1 - onMap) * 3.2 + Math.sin(seconds * 0.6 + i * 1.3) * 0.08;
            } else if (orbit > 0) {
                const spread = 1 + (1 - s.intro) * 0.8 + (1 - s.orbit) * 1.6;
                const [wide, tall] = this.view.portrait ? [1.95, 1.75] : [2.25, 1.5];
                x = Math.cos(angle) * wide * spread;
                y = 1.5 + Math.sin(angle) * tall * spread;
                z = Math.sin(angle * 2 + i) * 0.5;
                size = 0.5 * Math.min(1, orbit * 1.6);
                turnY = Math.sin(seconds * 0.6 + i) * 0.45 + this.pointer.sx * 0.3;
            }
            group.visible = size > 0.01;
            group.position.set(x, y, z);
            group.rotation.set(0, turnY, 0);
            group.scale.setScalar(Math.max(0.001, size));
            const tiled = last > 0 || (onMap > 0 && onScreen === 0);
            tile.visible = tiled;
            tile.scale.setScalar(last > 0 ? Math.max(0.001, last) : 1);
        });
    }

    _renderPapers(seconds) {
        const s = this.state;
        const n = this.papers.length;
        this.papers.forEach((paper, i) => {
            const [x, y, z, rx, ry, rz] = FILES[i];
            const here = ease(progress(s.papers, (i / n) * 0.5, (i / n) * 0.5 + 0.5));
            const sent = progress(s.send, (i / n) * 0.82, (i / n) * 0.82 + 0.2);
            paper.visible = here > 0.01 || (sent > 0 && sent < 1);
            if (!paper.visible) {
                return;
            }
            if (sent > 0) {
                const t = ease(sent);
                paper.position.set(-3.1 * this.side * (1 - t), 3.3 - (3.3 - SCREEN.y) * t + Math.sin(t * Math.PI) * 0.4, 2.4 * (1 - t) + 0.06);
                paper.rotation.set(0.2 * (1 - t), 0.7 * this.side * (1 - t), 0.3 * (1 - t));
                paper.scale.setScalar(Math.max(0.001, 0.95 * Math.min(1, sent * 6) * (1 - t * 0.92)));
                return;
            }
            const bob = Math.sin(seconds * 0.7 + i * 1.7);
            paper.position.set(x * here, 1.5 + (y - 1.5) * here + bob * 0.03 - (1 - here) * 0.6, z);
            paper.rotation.set(rx, ry * this.side + this.pointer.sx * 0.2 + (1 - here) * 2, rz);
            paper.scale.setScalar(here);
        });
    }

    _renderLinks(seconds) {
        const s = this.state;
        this.links.forEach(({ mesh, dot, a, b }, i) => {
            const k = ease(progress(s.links, (i / LINKS.length) * 0.6, (i / LINKS.length) * 0.6 + 0.4));
            mesh.visible = k > 0.01;
            mesh.scale.y = Math.max(0.001, k);
            dot.visible = k > 0.98;
            if (dot.visible) {
                dot.position.lerpVectors(a, b, (seconds * 0.38 + i * 0.29) % 1);
            }
        });
    }

    _renderScreen() {
        const s = this.state;
        const { group, faces, setImport } = this.screen;
        group.visible = s.screenY > -4.1;
        if (!group.visible) {
            return;
        }
        group.position.y = s.screenY;
        group.rotation.y = s.screenTurn + this.pointer.sx * 0.12;
        setImport(progress(s.send, 0.12, 1));
        faces.data.visible = s.showLauncher < 1;
        faces.launcher.material.opacity = s.showLauncher;
        faces.launcher.visible = s.showLauncher > 0 && s.showLive < 1;
        faces.live.material.opacity = s.showLive;
        faces.live.visible = s.showLive > 0;
    }

    _renderLabels() {
        const opacity = this.state.links;
        for (const { el, app } of this.labels) {
            el.style.opacity = opacity;
            if (opacity < 0.01) {
                continue;
            }
            this.point.set(BOARD[app][0], BOARD[app][1] - 0.47, 0.1).project(this.camera);
            const left = ((this.point.x + 1) / 2) * this.view.width;
            const top = ((1 - this.point.y) / 2) * this.view.height;
            el.style.transform = `translate3d(${left.toFixed(1)}px, ${top.toFixed(1)}px, 0)`;
        }
    }

    destroy() {
        this.entrance.kill();
        this.timeline.kill();
        this.scene.traverse((object) => {
            object.geometry?.dispose();
            for (const material of [object.material].flat()) {
                for (const value of Object.values(material || {})) {
                    value?.isTexture && value.dispose();
                }
                material?.dispose();
            }
        });
        this.environment.dispose();
        this.renderer.dispose();
        this.renderer.forceContextLoss();
    }
}
