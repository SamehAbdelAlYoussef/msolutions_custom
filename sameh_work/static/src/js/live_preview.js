import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

const WIDTH = 1440; // the website is drawn as on a desktop, then made smaller
const AT_ONCE = 2;
const PATIENCE = 20000;
const SMALL = window.matchMedia("(max-width: 767.98px), (pointer: coarse)"); // the same as in work.css
const BOT = /bot|crawl|spider|slurp|preview|lighthouse|headless|facebookexternalhit|whatsapp|embed/i;

/**
 * Shows the real website of a project inside its frame, when the visitor gets
 * near it. Until then, and whenever something goes wrong, the frame shows the
 * name of the website.
 */
export class LivePreviews extends Interaction {
    static selector = "#wrap:has([data-sw-live])";

    setup() {
        this.waiting = new Set();
        this.shown = new Map(); // frame element -> iframe
        this.loading = 0;
    }

    start() {
        const saving = navigator.connection && (navigator.connection.saveData || /2g/.test(navigator.connection.effectiveType || ""));
        if (saving || BOT.test(navigator.userAgent) || window.self !== window.top) {
            return;
        }
        const begin = () => this.waitForTimeout(() => this.observe(), 600);
        if (document.readyState === "complete") {
            begin();
        } else {
            this.addListener(window, "load", begin, { once: true });
        }
    }

    observe() {
        const near = new IntersectionObserver((entries) => {
            for (const { target, isIntersecting } of entries) {
                this.waiting[isIntersecting ? "add" : "delete"](target);
            }
            this.next();
        }, { rootMargin: "250px 0px" });
        this.sizes = new ResizeObserver((entries) => entries.forEach(({ target }) => this.fit(target)));
        for (const frame of this.el.querySelectorAll("[data-sw-live]")) {
            near.observe(frame);
        }
        this.registerCleanup(() => {
            near.disconnect();
            this.sizes.disconnect();
            this.shown.forEach((iframe) => iframe.remove());
        });
    }

    next() {
        for (const frame of this.waiting) {
            // A stored picture of the page is shown instead: faster, and errors of that site stay out of our console.
            if (SMALL.matches || frame.querySelector(".sw-tall")) {
                this.waiting.delete(frame);
                continue;
            }
            if (this.loading >= AT_ONCE) {
                return;
            }
            this.waiting.delete(frame);
            if (!this.shown.has(frame)) {
                this.show(frame);
            }
        }
    }

    show(frame) {
        let url;
        try {
            url = new URL(frame.dataset.swLive);
        } catch {
            return;
        }
        // The website keeps its own origin to work, so it must never be ours.
        if (url.protocol !== "https:" || url.host === location.host) {
            return;
        }
        const iframe = document.createElement("iframe");
        iframe.title = frame.dataset.swTitle;
        iframe.tabIndex = -1;
        iframe.setAttribute("scrolling", "no");
        iframe.setAttribute("aria-hidden", "true");
        iframe.setAttribute("sandbox", "allow-scripts allow-same-origin");
        iframe.referrerPolicy = "no-referrer";
        iframe.allow = "autoplay 'none'; camera 'none'; microphone 'none'; geolocation 'none'";
        const view = frame.querySelector(".sw-view");
        this.shown.set(frame, iframe);
        this.loading++;
        let settled = false;
        const settle = (loaded) => {
            if (settled) {
                return;
            }
            settled = true;
            this.loading--;
            view.classList.remove("is-loading");
            if (loaded) {
                iframe.classList.add("is-in");
            } else {
                iframe.remove();
            }
            this.next();
        };
        iframe.addEventListener("load", () => settle(true));
        this.waitForTimeout(() => settle(false), PATIENCE);
        iframe.src = url.href;
        view.append(iframe);
        view.classList.add("is-loading");
        this.sizes.observe(view);
        this.fit(view);
    }

    fit(view) {
        const iframe = view.querySelector("iframe");
        if (iframe) {
            const scale = view.clientWidth / WIDTH;
            Object.assign(iframe.style, {
                left: 0, top: 0, width: `${WIDTH}px`, height: `${Math.ceil(view.clientHeight / scale)}px`,
                transformOrigin: "0 0", transform: `scale(${scale})`,
            });
        }
    }
}

registry.category("public.interactions").add("sameh_work.live_previews", LivePreviews);
