/**
 * The objects of the homepage journey. Odoo's logo and app icons are its own
 * SVG files, given depth here; the papers and the screen are drawn in code.
 */

const FONT = "'IBM Plex Sans Arabic', 'IBM Plex Sans', sans-serif";
const IMG = "/msolutions_theme/static/src/img";
const ARABIC = document.documentElement.lang.startsWith("ar");
const pick = (arabic, english) => (ARABIC ? arabic : english);

/** Apps shown in 3D, in launcher order (reading direction). */
export const APPS = [
    ["crm", pick("العملاء المحتملون", "CRM")],
    ["sale_management", pick("المبيعات", "Sales")],
    ["point_of_sale", pick("نقطة البيع", "Point of Sale")],
    ["account", pick("المحاسبة", "Accounting")],
    ["purchase", pick("المشتريات", "Purchase")],
    ["stock", pick("المخزون", "Inventory")],
    ["mrp", pick("التصنيع", "Manufacturing")],
    ["maintenance", pick("الصيانة", "Maintenance")],
    ["project", pick("المشاريع", "Projects")],
    ["hr", pick("الموظفون", "Employees")],
    ["hr_expense", pick("المصروفات", "Expenses")],
    ["website", pick("الموقع", "Website")],
    ["website_sale", pick("المتجر", "eCommerce")],
    ["fleet", pick("المركبات", "Fleet")],
    ["calendar", pick("المواعيد", "Calendar")],
];

// ---------------------------------------------------------------- textures

export function canvasTexture(width, height, draw) {
    const { THREE } = window;
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    ctx.direction = pick("rtl", "ltr");
    draw(ctx, width, height);
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = 8;
    return texture;
}

// ---------------------------------------------------------------- Odoo shapes

async function readSvg(url) {
    const response = await fetch(url);
    if (!response.ok) {
        throw new Error(`Could not load ${url}`);
    }
    return new window.THREE.SVGLoader().parse(await response.text());
}

/** One mesh per file: each layer of the drawing sits in front of the last. */
function solid(svg, size, depth, lift, material) {
    const { THREE } = window;
    const layers = [];
    svg.paths.forEach((path, layer) => {
        if (path.userData.style.fill === "none") {
            return;
        }
        const geometry = new THREE.ExtrudeGeometry(path.toShapes(), {
            depth,
            bevelSize: depth * 0.07,
            bevelThickness: depth * 0.07,
            bevelSegments: 2,
            curveSegments: 9,
        });
        geometry.translate(0, 0, -layer * lift);
        const count = geometry.attributes.position.count;
        const color = new Float32Array(count * 3);
        for (let i = 0; i < count; i++) {
            path.color.toArray(color, i * 3);
        }
        geometry.setAttribute("color", new THREE.Float32BufferAttribute(color, 3));
        layers.push(geometry);
    });
    const geometry = THREE.mergeGeometries(layers);
    // SVG counts downwards; turning the shape over keeps its faces outside.
    geometry.rotateX(Math.PI);
    geometry.center();
    geometry.computeBoundingBox();
    const { min, max } = geometry.boundingBox;
    geometry.scale(...Array(3).fill(size / Math.max(max.x - min.x, max.y - min.y)));
    const mesh = new THREE.Mesh(geometry, material);
    mesh.castShadow = true;
    return mesh;
}

export async function loadOdooShapes() {
    const { THREE } = window;
    const [logoSvg, ...iconSvgs] = await Promise.all([
        readSvg(`${IMG}/odoo_logo.svg`),
        ...APPS.map(([app]) => readSvg(`${IMG}/apps/${app}.svg`)),
    ]);
    const gloss = new THREE.MeshPhysicalMaterial({
        vertexColors: true,
        roughness: 0.34,
        clearcoat: 0.5,
        clearcoatRoughness: 0.25,
    });
    const logo = solid(logoSvg, 3, 34, 0, gloss);
    const white = new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.5 });
    const tileGeometry = new THREE.RoundedBoxGeometry(1.5, 1.5, 0.14, 4, 0.07);
    const icons = iconSvgs.map((svg, i) => {
        const group = new THREE.Group();
        const shape = solid(svg, 1, 5, 1.6, gloss);
        const tile = new THREE.Mesh(tileGeometry, white);
        tile.position.z = -0.2;
        tile.castShadow = tile.receiveShadow = true;
        group.add(shape, tile);
        return { group, shape, tile, app: APPS[i][0] };
    });
    return { logo, icons };
}

// ---------------------------------------------------------------- papers

const PAPERS = [
    ["sheet", pick("مبيعات الشهر.xlsx", "Sales.xlsx")],
    ["lines", pick("دفتر المخزن", "Stock notebook")],
    ["bill", pick("فواتير الموردين", "Supplier bills")],
    ["sheet", pick("أرصدة العملاء.xlsx", "Balances.xlsx")],
    ["chat", pick("طلبات على الموبايل", "Phone orders")],
    ["lines", pick("كشف المرتبات", "Payroll")],
];

function paperTexture([kind, title]) {
    return canvasTexture(512, 660, (ctx, w, h) => {
        ctx.fillStyle = "#fff";
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = { sheet: "#714b67", lines: "#16273d", bill: "#714b67", chat: "#16273d" }[kind];
        ctx.fillRect(0, 0, w, 104);
        ctx.fillStyle = "#fff";
        ctx.font = `600 42px ${FONT}`;
        ctx.textAlign = "start";
        ctx.fillText(title, pick(w - 30, 30), 68);
        ctx.fillStyle = "#a99ca5";
        ctx.strokeStyle = "#d9d0d6";
        ctx.lineWidth = 3;
        for (let row = 0; row < 8; row++) {
            const y = 150 + row * 62;
            const length = 0.45 + ((row * 37) % 50) / 100;
            if (kind === "sheet") {
                for (let column = 0; column < 4; column++) {
                    ctx.strokeRect(28 + column * 114, y - 20, 114, 62);
                    ctx.fillRect(48 + column * 114, y + 4, 34 + ((row * 23 + column * 31) % 44), 13);
                }
            } else if (kind === "chat") {
                const mine = row % 2 === 0;
                ctx.fillStyle = mine ? "#e6d9e2" : "#e4e8ee";
                const bubble = 300 * length + 80;
                ctx.beginPath();
                ctx.roundRect(mine ? w - 28 - bubble : 28, y - 14, bubble, 46, 16);
                ctx.fill();
            } else {
                ctx.fillRect(w - 30 - 290 * length, y, 290 * length, 14);
                ctx.fillRect(32, y, 62, 14);
                ctx.fillRect(30, y + 36, w - 60, 2);
            }
        }
        ctx.strokeStyle = "#cdbfc9";
        ctx.lineWidth = 6;
        ctx.strokeRect(0, 0, w, h);
    });
}

export function makePapers() {
    const { THREE } = window;
    const geometry = new THREE.PlaneGeometry(1.02, 1.32, 12, 12);
    const position = geometry.attributes.position;
    for (let i = 0; i < position.count; i++) {
        position.setZ(i, 0.12 * position.getX(i) ** 2 + 0.05 * Math.sin(position.getY(i) * 3));
    }
    geometry.computeVertexNormals();
    return PAPERS.map((paper) => {
        const mesh = new THREE.Mesh(
            geometry,
            new THREE.MeshStandardMaterial({
                map: paperTexture(paper),
                roughness: 0.8,
                side: THREE.DoubleSide,
            })
        );
        mesh.castShadow = true;
        return mesh;
    });
}

// ---------------------------------------------------------------- screen

export const SCREEN = { width: 3.7, height: 2.16, y: 1.78 };
const IMPORTS = pick(
    ["العملاء", "الموردون", "الأصناف", "أرصدة المخزون", "الأرصدة الافتتاحية"],
    ["Customers", "Suppliers", "Products", "Stock levels", "Opening balances"]
);

/** Launcher cell of an app, on the screen's plane. */
export function launcherSpot(index) {
    const column = index % 5;
    const row = Math.floor(index / 5);
    return { x: (2 - column) * pick(0.68, -0.68), y: SCREEN.y + (1 - row) * 0.62 + 0.1 };
}

function importPainter(ctx, w, h) {
    return (done) => {
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = "#714b67";
        ctx.fillRect(0, 0, w, 96);
        ctx.fillStyle = "#fff";
        ctx.textAlign = "start";
        ctx.font = `600 46px ${FONT}`;
        ctx.fillText(pick("نقل البيانات", "Data import"), pick(w - 50, 50), 64);
        IMPORTS.forEach((name, i) => {
            const part = Math.min(1, Math.max(0, done * IMPORTS.length - i));
            const y = 190 + i * 124;
            ctx.fillStyle = "#2c1c28";
            ctx.font = `600 44px ${FONT}`;
            ctx.textAlign = "start";
            ctx.fillText(name, pick(w - 60, 60), y);
            ctx.textAlign = "end";
            ctx.font = `500 38px ${FONT}`;
            ctx.fillStyle = part === 1 ? "#2f6b4f" : "#7a6a75";
            ctx.fillText(part === 1 ? pick("تم النقل", "Done") : `${Math.round(part * 100)}%`, pick(60, w - 60), y);
            ctx.fillStyle = "#eee6ec";
            ctx.fillRect(60, y + 24, w - 120, 18);
            ctx.fillStyle = part === 1 ? "#2f8f68" : "#b37a4e";
            ctx.fillRect(pick(w - 60 - (w - 120) * part, 60), y + 24, (w - 120) * part, 18);
        });
    };
}

export function makeScreen() {
    const { THREE } = window;
    const { width, height, y } = SCREEN;
    const group = new THREE.Group();
    const dark = new THREE.MeshStandardMaterial({ color: "#2a2430", roughness: 0.4, metalness: 0.5 });
    const steel = new THREE.MeshStandardMaterial({ color: "#d5cfd8", roughness: 0.3, metalness: 0.85 });
    const add = (geometry, material, py, pz) => {
        const mesh = new THREE.Mesh(geometry, material);
        mesh.position.set(0, py, pz);
        mesh.castShadow = mesh.receiveShadow = true;
        group.add(mesh);
    };
    add(new THREE.RoundedBoxGeometry(width + 0.14, height + 0.14, 0.09, 4, 0.04), dark, y, -0.06);
    add(new THREE.BoxGeometry(0.5, 0.75, 0.05), steel, 0.4, -0.16);
    add(new THREE.RoundedBoxGeometry(1.3, 0.05, 0.7, 3, 0.024), steel, 0.025, -0.1);

    const plane = new THREE.PlaneGeometry(width, height);
    const face = (map, order) => {
        const material = new THREE.MeshBasicMaterial({ map, transparent: true, toneMapped: false });
        const mesh = new THREE.Mesh(plane, material);
        mesh.position.set(0, y, 0.002 + order * 0.004);
        mesh.renderOrder = order;
        group.add(mesh);
        return mesh;
    };
    let paint;
    const importMap = canvasTexture(1400, 818, (ctx, w, h) => {
        paint = importPainter(ctx, w, h);
        paint(0);
    });
    const launcherMap = canvasTexture(1400, 818, (ctx, w, h) => {
        const ground = ctx.createLinearGradient(0, 0, w, h);
        ground.addColorStop(0, "#f3e9f1");
        ground.addColorStop(1, "#dfeceb");
        ctx.fillStyle = ground;
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = "#3b2536";
        ctx.textAlign = "center";
        ctx.font = `600 26px ${FONT}`;
        const scale = w / width;
        APPS.forEach(([, name], i) => {
            const spot = launcherSpot(i);
            ctx.fillText(name, w / 2 + spot.x * scale, h / 2 - (spot.y - y - 0.31) * scale);
        });
    });
    const liveMap = new THREE.TextureLoader().load(`${IMG}/preview/sales${pick("", "_en")}.webp`);
    liveMap.colorSpace = THREE.SRGBColorSpace;
    liveMap.anisotropy = 8;
    const faces = { data: face(importMap, 1), launcher: face(launcherMap, 2), live: face(liveMap, 3) };
    let last = 0;
    return {
        group,
        faces,
        /** @param {number} done share of the data already moved, 0..1 */
        setImport(done) {
            const step = Math.round(done * 60) / 60;
            if (step !== last) {
                last = step;
                paint(step);
                importMap.needsUpdate = true;
            }
        },
    };
}
