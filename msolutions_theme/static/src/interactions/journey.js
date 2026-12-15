import { loadBundle } from "@web/core/assets";
import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function hasWebGL() {
    try {
        return Boolean(document.createElement("canvas").getContext("webgl2"));
    } catch {
        return false;
    }
}

/**
 * Homepage journey: one order, told by scrolling. The markup is a readable
 * stack of panels on its own; this takes it over with a pinned 3D stage. It
 * never runs inside the website editor, so nothing it adds can be saved.
 */
export class Journey extends Interaction {
    static selector = ".ms-j";
    dynamicContent = {
        ".ms-j-steps button": { "t-on-click": this.onStepClick },
        _window: { "t-on-pointermove": this.onPointerMove },
    };

    start() {
        if (reducedMotion() || !hasWebGL()) {
            return;
        }
        // Pin right away, so the page height does not jump once 3D is ready.
        this.el.classList.add("is-live");
        this.registerCleanup(() => this.el.classList.remove("is-live", "is-ready"));
        this.load();
    }

    async load() {
        try {
            // The text is on screen already; the 3D waits for an idle moment.
            await this.waitFor(new Promise((resolve) => (window.requestIdleCallback || setTimeout)(resolve)));
            await this.waitFor(
                Promise.all([
                    loadBundle("msolutions_theme.assets_journey"),
                    ...[500, 600, 700].map((weight) =>
                        document.fonts.load(`${weight} 40px "IBM Plex Sans Arabic"`, "أودو 2")
                    ),
                ])
            );
            const { JourneyWorld, LENGTH, SCENES } = odoo.loader.modules.get(
                "@msolutions_theme/journey/world"
            );
            this.length = LENGTH;
            this.scenes = SCENES;
            const canvas = document.createElement("canvas");
            canvas.className = "ms-j-canvas";
            canvas.setAttribute("aria-hidden", "true");
            const labels = [...this.el.querySelectorAll(".ms-j-app")].map((el) => ({
                el,
                app: el.dataset.app,
            }));
            const world = await JourneyWorld.create(canvas, labels);
            if (this.isDestroyed) {
                world.destroy();
                return;
            }
            this.protectSyncAfterAsync(() => this.run(world, canvas))();
        } catch (error) {
            // Without 3D the panels still tell the story.
            this.el.classList.remove("is-live", "is-ready");
            console.warn("Journey: the 3D stage could not start.", error);
        }
    }

    run(world, canvas) {
        this.world = world;
        this.stage = this.el.querySelector(".ms-j-stage");
        this.insert(canvas, this.stage, "afterbegin");
        this.steps = [...this.el.querySelectorAll(".ms-j-steps button")];
        this.panels = [...this.el.querySelectorAll(".ms-j-panel")].map((el) => ({
            el,
            step: parseInt(el.dataset.step),
            from: parseFloat(el.dataset.from),
            to: parseFloat(el.dataset.to),
        }));
        for (const { el } of this.panels) {
            el.inert = true;
        }
        this.registerCleanup(() => {
            for (const { el } of this.panels) {
                el.inert = false;
                el.classList.remove("is-on");
            }
            this.el.classList.remove("is-started");
            cancelAnimationFrame(this.frame);
            world.destroy();
        });

        const resize = new ResizeObserver(() => this.fit());
        resize.observe(this.stage);
        // The text grows when its font arrives.
        resize.observe(this.el.querySelector(".ms-j-hero h1"));
        this.fit();
        const visibility = new IntersectionObserver(([entry]) => this.toggle(entry.isIntersecting));
        visibility.observe(this.el);
        this.registerCleanup(() => {
            resize.disconnect();
            visibility.disconnect();
        });
        this.time = this.target();
        this.el.classList.add("is-ready");
    }

    /** On phones each scene gets the room between its text and the bar below. */
    fit() {
        const bottomOf = (el) => el.offsetTop + el.offsetHeight;
        const strip = this.el.querySelector(".ms-j-strip");
        const bar = this.el.querySelector(".ms-j-steps");
        const rooms = this.panels
            .filter(({ el }) => el !== strip)
            .map(({ el, step }) => ({
                top: bottomOf(el.lastElementChild),
                bottom: (step ? bar : strip).offsetTop,
            }));
        this.world.resize(this.stage.clientWidth, this.stage.clientHeight, rooms);
    }

    /** Scroll position inside the section, as a timeline position. */
    target() {
        const box = this.el.getBoundingClientRect();
        const range = box.height - this.stage.clientHeight;
        return range > 0 ? Math.min(1, Math.max(0, -box.top / range)) * this.length : 0;
    }

    toggle(visible) {
        cancelAnimationFrame(this.frame);
        if (!visible) {
            return;
        }
        let last = performance.now();
        const tick = (now) => {
            this.frame = requestAnimationFrame(tick);
            const delta = Math.min(0.05, Math.max(0, (now - last) / 1000));
            last = now;
            this.time += (this.target() - this.time) * (1 - Math.exp(-delta * 7));
            this.world.render(this.time, now / 1000, delta);
            this.updatePanels();
        };
        this.frame = requestAnimationFrame(tick);
    }

    updatePanels() {
        let current = -1;
        this.panels.forEach(({ el, step, from, to }) => {
            const active = this.time >= from && this.time < to;
            if (active) {
                current = step;
            }
            if (el.classList.contains("is-on") !== active) {
                el.inert = !active;
                el.classList.toggle("is-on", active);
            }
        });
        if (current !== -1 && current !== this.current) {
            this.current = current;
            this.el.classList.toggle("is-started", current > 0);
            this.steps.forEach((step, i) => {
                step.classList.toggle("is-done", i + 1 < current);
                step.toggleAttribute("aria-current", i + 1 === current);
            });
        }
    }

    onStepClick(ev) {
        const stop = this.scenes[this.steps.indexOf(ev.currentTarget) + 1].stop;
        const range = this.el.offsetHeight - this.stage.clientHeight;
        const top = this.el.getBoundingClientRect().top + window.scrollY;
        window.scrollTo({ top: top + (stop / this.length) * range, behavior: "smooth" });
    }

    onPointerMove(ev) {
        if (this.world && ev.pointerType === "mouse") {
            this.world.setPointer(
                (ev.clientX / window.innerWidth) * 2 - 1,
                1 - (ev.clientY / window.innerHeight) * 2
            );
        }
    }
}

registry.category("public.interactions").add("msolutions_theme.journey", Journey);
