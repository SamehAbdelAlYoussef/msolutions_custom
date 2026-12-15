import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

const IMG = "/msolutions_theme/static/src/img/preview";
const VIDEO = "/msolutions_theme/static/src/video/preview";

const isStill = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const isRtl = (el) => getComputedStyle(el).direction === "rtl";

/** Press one button of a group and release the others. */
function press(buttons, index) {
    buttons.forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
}

/**
 * A section that moves by itself while it is on screen, until the visitor
 * takes over. Subclasses implement `advance()`.
 */
class SelfMoving extends Interaction {
    delay = 4500;

    watch(el, threshold = 0.4) {
        const observer = new IntersectionObserver(
            ([entry]) => this.onVisible(entry.isIntersecting),
            { threshold }
        );
        observer.observe(el);
        this.registerCleanup(() => {
            observer.disconnect();
            clearInterval(this.timer);
        });
    }

    onVisible(visible) {
        clearInterval(this.timer);
        if (visible && !this.taken && !isStill()) {
            this.timer = setInterval(() => this.advance(), this.delay);
        }
    }

    /** The visitor chose something: leave it in front of them. */
    takeOver() {
        this.taken = true;
        clearInterval(this.timer);
    }

    /** Horizontal swipe, in reading direction: +1 is the next one. */
    watchSwipe(el, onSwipe) {
        let from = null;
        this.addListener(el, "pointerdown", (ev) => (from = ev.clientX));
        this.addListener(window, "pointerup", (ev) => {
            const moved = from === null ? 0 : ev.clientX - from;
            from = null;
            if (Math.abs(moved) > 36) {
                this.swiped = performance.now();
                onSwipe(moved > 0 === isRtl(this.el) ? 1 : -1);
            }
        });
    }

    /** A swipe also ends in a click on whatever was under the finger. */
    isSwipeClick() {
        return performance.now() - (this.swiped || -1000) < 300;
    }
}

/** Industries: a ring of photographs in depth, with the apps of the front one. */
export class IndustryPicker extends SelfMoving {
    static selector = ".ms-sectors";
    delay = 7500; // the time its story takes
    dynamicContent = {
        ".ms-card": { "t-on-click": this.onPick },
        ".ms-arrow-prev": { "t-on-click": () => this.move(-1) },
        ".ms-arrow-next": { "t-on-click": () => this.move(1) },
    };

    start() {
        this.ring = this.el.querySelector(".ms-ring");
        this.cards = [...this.el.querySelectorAll(".ms-card")];
        this.infos = [...this.el.querySelectorAll(".ms-info")];
        this.ring.classList.add("is-live");
        this.registerCleanup(() => {
            this.ring.classList.remove("is-live");
            this.cards.forEach((card) => card.removeAttribute("style"));
        });
        this.show(0);
        this.watch(this.ring);
        this.watchSwipe(this.ring, (step) => this.move(step));
    }

    show(index) {
        const count = this.cards.length;
        const side = isRtl(this.el) ? -1 : 1;
        this.index = (index + count) % count;
        this.cards.forEach((card, i) => {
            let offset = (i - this.index + count) % count;
            if (offset > count / 2) {
                offset -= count;
            }
            const far = Math.abs(offset);
            const x = Math.sign(offset) * side * (far && 22 + far * 46);
            card.style.transform = `translateX(${x}%) translateZ(${-130 * far}px) rotateY(${-Math.sign(x) * Math.min(far, 1) * 34}deg)`;
            card.style.zIndex = count - far;
            card.style.opacity = far > 3 ? 0 : 1;
            card.style.visibility = far > 3 ? "hidden" : "visible";
            card.style.setProperty("--ms-shade", Math.min(far * 0.22, 0.6));
        });
        press(this.cards, this.index);
        this.infos.forEach((info, i) => info.classList.toggle("is-on", i === this.index));
    }

    advance() {
        this.show(this.index + 1);
    }

    move(step) {
        this.takeOver();
        this.show(this.index + step);
    }

    onPick(ev) {
        if (!this.isSwipeClick()) {
            this.takeOver();
            this.show(this.cards.indexOf(ev.currentTarget));
        }
    }
}

/** Services: a block pinned on screen, turned face by face by scrolling. */
export class ServicePrism extends Interaction {
    static selector = ".ms-about";
    dynamicContent = {
        ".ms-face-btn": { "t-on-click": this.onPick },
        _document: { "t-on-scroll": this.turn },
        _window: { "t-on-resize": this.build },
    };

    start() {
        this.stage = this.el.querySelector(".ms-about-stage");
        this.body = this.el.querySelector(".ms-prism-body");
        this.faces = [...this.el.querySelectorAll(".ms-face")];
        this.buttons = [...this.el.querySelectorAll(".ms-face-btn")];
        this.el.classList.add("is-live");
        this.registerCleanup(() => {
            this.el.classList.remove("is-live");
            [this.body, ...this.faces].forEach((el) => el.removeAttribute("style"));
        });
        this.build();
    }

    build() {
        this.side = isRtl(this.el) ? -1 : 1;
        this.half = this.body.offsetWidth / 2;
        this.faces.forEach((face, i) => {
            face.style.transform = `rotateY(${90 * i * this.side}deg) translateZ(${this.half}px)`;
        });
        this.turn();
    }

    /** Where the pinned stage is in its section, 0..1. */
    get range() {
        return this.el.offsetHeight - this.stage.offsetHeight;
    }

    turn() {
        const offset = this.stage.getBoundingClientRect().top - this.el.getBoundingClientRect().top;
        const last = this.faces.length - 1;
        const at = Math.min(1, Math.max(0, offset / this.range)) * last;
        // Each face rests before the next one comes round.
        const face = Math.min(last - 1, Math.floor(at));
        const part = Math.min(1, Math.max(0, (at - face - 0.28) / 0.44));
        const turned = face + part * part * (3 - 2 * part);
        this.body.style.transform = `translateZ(${-this.half}px) rotateY(${-90 * turned * this.side}deg)`;
        const front = Math.round(turned);
        if (front !== this.front) {
            this.front = front;
            this.faces.forEach((el, i) => el.setAttribute("aria-hidden", String(i !== front)));
            press(this.buttons, front);
        }
    }

    onPick(ev) {
        const index = this.buttons.indexOf(ev.currentTarget);
        const pinned = parseFloat(getComputedStyle(this.stage).top) || 0;
        const top = this.el.getBoundingClientRect().top + window.scrollY - pinned;
        window.scrollTo({ top: top + (index / (this.faces.length - 1)) * this.range, behavior: "smooth" });
    }
}

/** Packages: a row that moves on by itself, and back at the end. */
export class AutoRow extends SelfMoving {
    static selector = ".ms-auto";
    delay = 3200;
    dynamicContent = {
        _root: {
            "t-on-pointerenter": (ev) => ev.pointerType === "mouse" && this.onVisible(false),
            "t-on-pointerleave": (ev) => ev.pointerType === "mouse" && this.onVisible(this.seen),
            "t-on-pointerdown": this.takeOver,
            "t-on-wheel": (ev) => Math.abs(ev.deltaX) > Math.abs(ev.deltaY) && this.takeOver(),
            "t-on-focusin": this.takeOver,
        },
    };

    start() {
        this.way = 1;
        this.watch(this.el, 0.3);
    }

    onVisible(visible) {
        super.onVisible(visible);
        this.seen = visible || this.el.matches(":hover");
    }

    advance() {
        const room = this.el.scrollWidth - this.el.clientWidth;
        if (room < 8) {
            return;
        }
        const at = Math.abs(this.el.scrollLeft);
        if (at >= room - 8) {
            this.way = -1;
        } else if (at <= 8) {
            this.way = 1;
        }
        const [first, second] = this.el.children;
        const step = Math.abs(second.offsetLeft - first.offsetLeft);
        const side = isRtl(this.el) ? -1 : 1;
        this.el.scrollBy({ left: step * this.way * side, behavior: "smooth" });
    }
}

/** Videos: one plays in front at a time, and the next takes its place. */
export class VideoStage extends SelfMoving {
    static selector = ".ms-videos";
    delay = 7000;
    dynamicContent = {
        ".ms-video": { "t-on-click": this.onPick },
        ".ms-video-sound": { "t-on-click.stop": this.onSound },
    };

    start() {
        this.cards = [...this.el.querySelectorAll(".ms-video")];
        this.clips = this.cards.map((card) => card.querySelector("video"));
        this.index = Math.floor(this.cards.length / 2);
        this.el.classList.add("is-live");
        this.registerCleanup(() => {
            this.el.classList.remove("is-live");
            this.clips.forEach((clip) => clip.pause());
        });
        this.focus(this.index);
        this.watch(this.el, 0.35);
    }

    onVisible(visible) {
        super.onVisible(visible);
        this.seen = visible;
        this.focus(this.index);
    }

    focus(index) {
        this.index = index;
        this.cards.forEach((card, i) => {
            const front = i === index;
            card.classList.toggle("is-front", front);
            if (!front || !this.seen) {
                this.clips[i].pause();
            } else if (!isStill() || this.taken) {
                this.clips[i].play().catch(() => {});
            }
            if (!front) {
                this.mute(i, true);
            }
        });
        const middle = (el) => el.getBoundingClientRect().left + el.clientWidth / 2;
        this.el.scrollBy({ left: middle(this.cards[index]) - middle(this.el), behavior: "smooth" });
    }

    mute(index, muted) {
        this.clips[index].muted = muted;
        this.cards[index].classList.toggle("is-playing", !muted);
    }

    advance() {
        this.focus((this.index + 1) % this.cards.length);
    }

    onPick(ev) {
        this.takeOver();
        this.focus(this.cards.indexOf(ev.currentTarget));
    }

    onSound(ev) {
        const index = this.cards.indexOf(ev.currentTarget.closest(".ms-video"));
        this.takeOver();
        this.focus(index);
        this.mute(index, !this.clips[index].muted);
    }
}

/**
 * One order, told by recordings of Odoo. They behave like GIFs (silent, start
 * by themselves) at a tenth of the weight, and nothing is downloaded before
 * the section is in view. Each one hands over to the next stage.
 */
export class SystemPreview extends Interaction {
    static selector = ".ms-preview";
    dynamicContent = {
        ".ms-tab": { "t-on-click": this.onPick },
        ".ms-clip": {
            "t-on-ended": this.onEnded,
            "t-on-timeupdate": this.onProgress,
        },
    };

    start() {
        this.clip = this.el.querySelector(".ms-clip");
        this.row = this.el.querySelector(".ms-tabs");
        this.tabs = [...this.el.querySelectorAll(".ms-tab")];
        this.stories = [...this.el.querySelectorAll(".ms-story")];
        this.suffix = document.documentElement.lang.startsWith("ar") ? "" : "_en";
        this.index = 0;
        this.clip.poster = `${IMG}/${this.tabs[0].dataset.clip}${this.suffix}.webp`;
        const observer = new IntersectionObserver(
            ([entry]) => {
                this.inView = entry.isIntersecting;
                if (!this.inView) {
                    this.clip.pause();
                } else if (this.clip.hasAttribute("src")) {
                    this.play();
                } else {
                    this.show(0);
                }
            },
            { threshold: 0.3 }
        );
        observer.observe(this.clip);
        this.registerCleanup(() => {
            observer.disconnect();
            this.clip.removeAttribute("src");
        });
    }

    play() {
        if (this.inView && !isStill()) {
            this.clip.play().catch(() => {}); // the still picture stays if autoplay is refused
        }
    }

    show(index) {
        this.index = index;
        const tab = this.tabs[index];
        const name = tab.dataset.clip + this.suffix;
        this.clip.poster = `${IMG}/${name}.webp`;
        this.clip.src = `${VIDEO}/${name}.mp4`;
        press(this.tabs, index);
        this.tabs.forEach((other) => other.style.removeProperty("--ms-done"));
        this.stories.forEach((story, i) => story.classList.toggle("is-on", i === index));
        // On phones the stages are a row: bring the current one into it.
        const middle = (el) => el.getBoundingClientRect().left + el.offsetWidth / 2;
        this.row.scrollBy({ left: middle(tab) - middle(this.row), behavior: "smooth" });
        this.play();
    }

    onProgress() {
        if (this.clip.duration) {
            const done = this.clip.currentTime / this.clip.duration;
            this.tabs[this.index].style.setProperty("--ms-done", done.toFixed(3));
        }
    }

    onEnded() {
        this.show((this.index + 1) % this.tabs.length);
    }

    onPick(ev) {
        this.show(this.tabs.indexOf(ev.currentTarget));
    }
}

/** The mark in the navbar: small while going down, full size on the way up. */
export class BrandMark extends Interaction {
    static selector = "#wrapwrap > header#top";
    dynamicContent = {
        _document: { "t-on-scroll": this.onScroll },
    };

    start() {
        this.last = window.scrollY;
        this.registerCleanup(() => this.el.classList.remove("ms-small"));
    }

    onScroll() {
        const now = window.scrollY;
        if (now < 60) {
            this.el.classList.remove("ms-small");
        } else if (Math.abs(now - this.last) > 6) {
            this.el.classList.toggle("ms-small", now > this.last);
        } else {
            return;
        }
        this.last = now;
    }
}

const interactions = registry.category("public.interactions");
interactions.add("msolutions_theme.industry_picker", IndustryPicker);
interactions.add("msolutions_theme.service_prism", ServicePrism);
interactions.add("msolutions_theme.auto_row", AutoRow);
interactions.add("msolutions_theme.video_stage", VideoStage);
interactions.add("msolutions_theme.system_preview", SystemPreview);
interactions.add("msolutions_theme.brand_mark", BrandMark);
