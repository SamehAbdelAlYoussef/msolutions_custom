import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

/**
 * The card leans towards the pointer and the page inside follows it: the top of
 * the frame is the top of the website, the bottom is its end. The movement itself
 * is in profile.css, here only the position of the pointer is written.
 */
export class ProfileCard extends Interaction {
    static selector = ".pr-card";
    dynamicContent = {
        _root: {
            "t-on-pointermove": this.follow,
            "t-on-pointerleave": this.rest,
        },
    };

    setup() {
        this.still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        this.stage = this.el.querySelector(".pr-view, .pr-stage");
    }

    start() {
        // Touch screens have no pointer: a card moves by itself while it is seen.
        const seen = new IntersectionObserver(
            ([entry]) => this.el.classList.toggle("is-seen", entry.isIntersecting), { threshold: 0.6 });
        seen.observe(this.el);
        this.registerCleanup(() => seen.disconnect());
    }

    follow(ev) {
        if (this.still || ev.pointerType === "touch") {
            return;
        }
        const box = this.stage.getBoundingClientRect();
        const part = (value, start, size) => Math.min(1, Math.max(0, (value - start) / size));
        const x = part(ev.clientX, box.left, box.width);
        const y = part(ev.clientY, box.top, box.height);
        const style = this.el.style;
        this.el.classList.add("is-led");
        style.setProperty("--go", part(y, 0.12, 0.76).toFixed(3));
        style.setProperty("--ry", `${((x - 0.5) * 9).toFixed(2)}deg`);
        style.setProperty("--rx", `${((0.5 - y) * 7).toFixed(2)}deg`);
        style.setProperty("--px", x.toFixed(3));
    }

    rest() {
        this.el.classList.remove("is-led");
        for (const name of ["--go", "--rx", "--ry", "--px"]) {
            this.el.style.removeProperty(name);
        }
    }
}

/** The story of one order plays only while it is seen. */
export class ProfileScene extends Interaction {
    static selector = ".pr-scene";

    start() {
        const seen = new IntersectionObserver(([entry]) => this.el.classList.toggle("is-on", entry.isIntersecting), { threshold: 0.25 });
        seen.observe(this.el);
        this.registerCleanup(() => seen.disconnect());
    }
}

registry.category("public.interactions").add("sameh_profile.scene", ProfileScene);
registry.category("public.interactions").add("sameh_profile.card", ProfileCard);
