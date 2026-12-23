import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

// One small report when a page is opened and one when it is left. Nothing here
// recognises a person: the server decides, after the answer to the cookies bar.
const EVERY = 5; // seconds
const KEY = "sv_i"; // {x: day the invitation was shown, p: {page: times}}, only in this browser

export class PageView extends Interaction {
    static selector = "#wrapwrap";
    dynamicContent = {
        _document: {
            "t-on-visibilitychange": this.onVisibility,
            "t-on-optionalCookiesAccepted.once": () => this.open(true),
        },
    };

    setup() {
        this.isOff = (navigator.webdriver && !window.svTest) || window.self !== window.top || document.body.classList.contains("editor_enable");
        this.key = [...crypto.getRandomValues(new Uint8Array(8))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
        this.seconds = this.depth = 0;
        this.isAsked = !document.querySelector(".ss-page.ss-service");
    }

    start() {
        if (this.isOff) {
            return;
        }
        (window.requestIdleCallback || window.setTimeout)(() => document.visibilityState === "visible" && this.open());
        const timer = setInterval(() => this.tick(), EVERY * 1000);
        this.registerCleanup(() => clearInterval(timer));
    }

    send(values) {
        const data = new FormData();
        for (const [name, value] of Object.entries({ k: this.key, u: location.pathname, ...values })) {
            data.append(name, value);
        }
        navigator.sendBeacon("/sv/p", data);
    }

    open(isConsent = false) {
        if (this.isOff || (this.isOpen && !isConsent)) {
            return;
        }
        this.isOpen = true;
        let from = "";
        try {
            from = document.referrer && new URL(document.referrer).host;
        } catch {
            // An app sent something that is no address.
        }
        const type = performance.getEntriesByType("navigation")[0]?.type;
        const isEntry = from !== location.host && (!type || type === "navigate");
        this.send({ ...(isEntry && { e: 1 }), ...(isConsent && { c: 1 }) });
    }

    measure() {
        const height = document.documentElement.scrollHeight;
        this.depth = Math.max(this.depth, Math.min(100, Math.round(((scrollY + innerHeight) / height) * 100)));
    }

    onVisibility() {
        if (this.isOff) {
            return;
        }
        if (document.visibilityState === "visible") {
            this.open();
        } else if (this.isOpen) {
            this.measure();
            this.send({ t: this.seconds, d: this.depth });
        }
    }

    tick() {
        if (document.visibilityState !== "visible") {
            return;
        }
        this.seconds += EVERY;
        this.measure();
        if (!this.isAsked) {
            this.invite();
        }
    }

    // ------------------------------------------------------------------
    // The invitation: a quiet block in the text, below what is on the screen
    // ------------------------------------------------------------------

    memory(change) {
        try {
            const value = JSON.parse(localStorage.getItem(KEY)) || {};
            if (change) {
                change(value);
                localStorage.setItem(KEY, JSON.stringify(value));
            }
            return value;
        } catch {
            return {};
        }
    }

    mayRemember() {
        if (!document.getElementById("website_cookies_bar")) {
            return true;
        }
        const cookie = document.cookie.split("; ").find((c) => c.startsWith("website_cookies_bar="));
        try {
            return JSON.parse(decodeURIComponent(cookie.slice(cookie.indexOf("=") + 1))).optional === true;
        } catch {
            return false;
        }
    }

    async invite() {
        const memory = this.memory();
        if (memory.x) {
            this.isAsked = true;
            return;
        }
        if (!this.isNoted && this.seconds >= 10 && this.mayRemember()) {
            this.isNoted = true;
            this.memory((value) => {
                value.p = value.p || {};
                value.p[location.pathname] = (value.p[location.pathname] || 0) + 1;
            });
        }
        const pages = Object.values(this.memory().p || {});
        const isInterested = (this.seconds >= 40 && this.depth >= 35) || (this.seconds >= 15 && (pages.length > 1 || pages[0] > 1));
        const isBusy = [...document.querySelectorAll(".sa-panel, .sa-invite, .sd-rail.sd-open, .modal.show")].some((el) => el.offsetHeight > 0);
        if (!isInterested || isBusy) {
            return;
        }
        // After the second section of the text, or the next heading below the screen.
        const titles = [...document.querySelectorAll(".ss-service .ss-body h2")].slice(2);
        const sections = [...document.querySelectorAll(".ss-service > .ss-section")].slice(1);
        const place = [...titles, ...sections].find(
            (el) => el.getBoundingClientRect().top > innerHeight && !el.previousElementSibling?.matches(".sd-slot"));
        if (!place) {
            return;
        }
        this.isAsked = true;
        const [, prefix = ""] = location.pathname.match(/^(\/[a-z]{2}(?:_[A-Z]{2})?)(?:\/|$)/) || [];
        this.address = prefix + "/sv/";
        const response = await this.waitFor(fetch(`${this.address}ask?u=${encodeURIComponent(location.pathname)}`));
        const html = response.status === 200 ? await this.waitFor(response.text()) : "";
        // The reader may have scrolled on while the answer was under way.
        if (html && place.getBoundingClientRect().top > innerHeight) {
            this.show(new DOMParser().parseFromString(html, "text/html").querySelector(".sv-ask"), place);
        }
    }

    show(block, place) {
        block.classList.toggle("container", place.matches(".ss-section"));
        this.insert(block, place, "beforebegin");
        const observer = new IntersectionObserver(([entry]) => {
            // One thing at a time: the offer beside the text steps back.
            document.body.classList.toggle("sv-asking", entry.isIntersecting);
            if (entry.intersectionRatio > 0.5) {
                this.memory((value) => (value.x = Math.floor(Date.now() / 864e5)));
            }
        }, { threshold: [0, 0.6] });
        observer.observe(block);
        const end = () => {
            observer.disconnect();
            document.body.classList.remove("sv-asking");
        };
        this.registerCleanup(end);
        this.addListener(block.querySelector(".sv-close"), "click", () => {
            this.memory((value) => (value.x = Math.floor(Date.now() / 864e5)));
            end();
            block.remove();
        });
        this.addListener(block.querySelector("form"), "submit", (ev) => this.onSubmit(ev, block));
    }

    async onSubmit(ev, block) {
        ev.preventDefault();
        const form = ev.currentTarget || block.querySelector("form");
        const button = form.querySelector("[type=submit]");
        const result = block.querySelector(".sv-result");
        button.disabled = true;
        const data = new FormData(form);
        data.append("u", location.pathname);
        let answer = { ok: false, text: form.dataset.error };
        try {
            answer = await this.waitFor(fetch(`${this.address}leave`, { method: "POST", body: data }).then((r) => r.json()));
        } catch {
            // Offline: the text above is shown.
        }
        result.textContent = answer.text;
        button.disabled = false;
        if (answer.ok) {
            form.remove();
        }
    }
}

registry.category("public.interactions").add("sameh_visitors.page_view", PageView);
