import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

const WAIT = 6000;

/**
 * Client reviews. The list is plain HTML with CSS scroll-snap, usable without
 * this script; it adds buttons, arrow keys, mouse drag and a slow advance.
 */
export class SamehTestimonials extends Interaction {
    static selector = ".s_sameh_testimonials";
    dynamicContent = {
        ".st-prev": { "t-on-click": () => this.step(-1) },
        ".st-next": { "t-on-click": () => this.step(1) },
        ".st-pause": {
            "t-on-click": () => (this.paused = !this.paused),
            "t-att-aria-pressed": () => (this.paused ? "true" : "false"),
            "t-att-class": () => ({ "is-active": this.paused }),
        },
        ".st-track": {
            "t-on-keydown": this.onKeydown,
            "t-on-pointerdown": this.onPointerdown,
            "t-on-click.capture": this.onClick,
        },
        _root: {
            "t-on-pointerenter": () => (this.hovered = true),
            "t-on-pointerleave": () => (this.hovered = false),
            "t-on-focusin": (ev) => (this.focused = ev.target.matches(":focus-visible")),
            "t-on-focusout": () => (this.focused = false),
        },
        _window: {
            "t-on-resize": () => this.measure(),
            "t-on-pointermove": this.onPointermove,
            "t-on-pointerup": this.onPointerup,
            "t-on-pointercancel": this.onPointerup,
        },
    };

    setup() {
        this.track = this.el.querySelector(".st-track");
        this.items = [...this.el.querySelectorAll(".st-item")];
        this.paused = false;
        this.still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    }

    start() {
        if (!this.track) {
            return;
        }
        this.measure();
        this.el.querySelector(".st-pause").hidden = this.still;
        const observer = new IntersectionObserver(([entry]) => (this.seen = entry.isIntersecting), { threshold: 0.3 });
        observer.observe(this.track);
        const timer = this.still
            ? 0
            : setInterval(() => {
                  const held = this.paused || this.hovered || this.focused || this.drag;
                  if (this.seen && this.slides && !held && !document.hidden) {
                      this.step(1);
                  }
              }, WAIT);
        this.registerCleanup(() => {
            observer.disconnect();
            clearInterval(timer);
        });
    }

    measure() {
        if (this.track) {
            this.slides = this.track.scrollWidth > this.track.clientWidth + 8;
            this.el.classList.toggle("st-slides", this.slides);
            this.el.querySelector(".st-controls").hidden = !this.slides;
        }
    }

    /** Distance from the start edge, in reading direction (left or right). */
    offset(item) {
        const a = item.getBoundingClientRect();
        const b = this.track.getBoundingClientRect();
        return this.rtl ? b.right - a.right : a.left - b.left;
    }

    get rtl() {
        return getComputedStyle(this.track).direction === "rtl";
    }

    step(way) {
        const offsets = this.items.map((item) => this.offset(item));
        const now = offsets.reduce((best, value, i) => (Math.abs(value) < Math.abs(offsets[best]) ? i : best), 0);
        const rest = this.track.scrollWidth - this.track.clientWidth - Math.abs(this.track.scrollLeft);
        let next = now + way;
        if (way > 0 && (rest < 8 || next >= this.items.length)) {
            next = 0;
        } else if (next < 0) {
            next = this.items.length - 1;
        }
        this.track.scrollBy({
            left: (offsets[next] - 4) * (this.rtl ? -1 : 1),
            behavior: this.still ? "auto" : "smooth",
        });
    }

    onKeydown(ev) {
        const way = { ArrowRight: 1, ArrowLeft: -1 }[ev.key];
        if (way && this.slides && ev.target === this.track) {
            ev.preventDefault();
            this.step(this.rtl ? -way : way);
        }
    }

    // Mouse only: touch already swipes natively.
    onPointerdown(ev) {
        if (ev.pointerType === "mouse" && ev.button === 0 && this.slides) {
            this.drag = { x: ev.clientX, from: this.track.scrollLeft, moved: false };
        }
    }

    onPointermove(ev) {
        if (!this.drag) {
            return;
        }
        const by = ev.clientX - this.drag.x;
        if (!this.drag.moved && Math.abs(by) > 5) {
            this.drag.moved = true;
            this.el.classList.add("st-drag");
        }
        if (this.drag.moved) {
            this.track.scrollLeft = this.drag.from - by;
        }
    }

    onPointerup() {
        if (this.drag) {
            this.dropped = this.drag.moved;
            this.drag = null;
            this.el.classList.remove("st-drag"); // scroll-snap settles it
            setTimeout(() => (this.dropped = false));
        }
    }

    onClick(ev) {
        if (this.dropped) {
            ev.preventDefault(); // end of a drag, not a click on a link
            ev.stopPropagation();
        }
    }
}

registry.category("public.interactions").add("sameh_testimonials.slider", SamehTestimonials);
