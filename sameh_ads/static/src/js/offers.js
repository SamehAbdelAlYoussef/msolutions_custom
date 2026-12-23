import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

// What this browser remembers, under "sd_o":
// {offer: {n: views, t: day of the first of them, x: day it was closed}}.
// It stays in the browser. The server only gets the number of the offer.
const KEY = "sd_o";
const DAY = 864e5;

function remember(id, change) {
    try {
        const seen = JSON.parse(localStorage.getItem(KEY)) || {};
        change((seen[id] = seen[id] || {}), Math.floor(Date.now() / DAY));
        localStorage.setItem(KEY, JSON.stringify(seen));
    } catch {
        // No storage: the offer simply comes back.
    }
}

function tell(url, id) {
    const data = new FormData();
    data.append("o", id);
    if (navigator.webdriver && !window.sdTest) {
        return;
    }
    navigator.sendBeacon(url, data);
}

export class Offer extends Interaction {
    static selector = ".sd-slot, .sd-hold, .sd-rail, .s_sd_offer";
    dynamicContent = {
        ".sd-go": { "t-on-click": this.onGo },
        ".sd-close": { "t-on-click": this.onClose },
        ".sd-dots button": { "t-on-click": this.onDot },
        ".sd-tab": { "t-on-click": this.onTab },
        _document: { "t-on-keydown": this.onKey, "t-on-click": this.onOutside },
    };

    setup() {
        this.isPreview = Boolean(this.el.closest(".sd-look"));
    }

    async willStart() {
        // The building block is an empty place: fill it with a running offer.
        if (this.el.matches(".s_sd_offer")) {
            const query = new URLSearchParams({ page: window.sdPage || "", o: this.el.dataset.offer || "" });
            const base = document.documentElement.lang.startsWith("ar") && location.pathname.match(/^\/ar(?=\/|$)/) ? "/ar" : "";
            const response = await this.waitFor(fetch(`${base}/sd/block?${query}`));
            this.html = response.ok ? await this.waitFor(response.text()) : "";
        }
    }

    start() {
        if (this.el.matches(".s_sd_offer")) {
            const slot = new DOMParser().parseFromString(this.html, "text/html").querySelector(".sd-slot");
            this.el.replaceChildren(...(slot ? [slot] : []));
            if (slot && window.sdPick) {
                window.sdPick(slot);
            }
            // The slot inside starts its own interaction.
            if (this.el.childElementCount) {
                this.services["public.interactions"].startInteractions(this.el.firstElementChild);
            } else {
                this.el.hidden = true;
            }
        } else if (this.el.matches(".sd-hold")) {
            this.waitForReader();
        } else if (this.el.matches(".sd-rail")) {
            this.besideText();
        } else {
            this.watch(this.el);
        }
    }

    /** Counts one view after a second in sight, and lets the light move only in sight. */
    watch(root) {
        const offer = root.querySelector(".sd-offer");
        if (!offer) {
            return;
        }
        let timer, isCounted = this.isPreview;
        const set = this.pictureSet(offer);
        const observer = new IntersectionObserver(([entry]) => {
            const isVisible = entry.intersectionRatio >= 0.5;
            offer.classList.toggle("sd-live", entry.isIntersecting);
            set?.(isVisible);
            clearTimeout(timer);
            if (isVisible && !isCounted) {
                timer = setTimeout(() => {
                    isCounted = true;
                    remember(offer.dataset.sd, (me, day) => {
                        if (!me.t || day - me.t >= 7) {
                            Object.assign(me, { n: 0, t: day });
                        }
                        me.n += 1;
                    });
                    tell("/sd/seen", offer.dataset.sd);
                }, 1000);
            }
        }, { threshold: [0, 0.5] });
        observer.observe(offer);
        this.registerCleanup(() => {
            observer.disconnect();
            clearTimeout(timer);
            set?.(false);
        });
    }

    /** The other pictures of an offer: loaded when it is in sight, one after the
     *  other every five seconds. Stops under the pointer and after a dot was used. */
    pictureSet(offer) {
        const more = [...offer.querySelectorAll(".sd-more")];
        if (!more.length) {
            return null;
        }
        const isStill = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        let index = 0, timer;
        this.showPicture = (next) => {
            const picture = more[next - 1];
            if (picture && !picture.src) {
                picture.src = window.innerWidth < 768 ? picture.dataset.phone : picture.dataset.src;
            }
            const show = () => {
                index = next;
                more.forEach((el, number) => {
                    el.classList.toggle("sd-on", number === next - 1);
                    el.setAttribute("aria-hidden", number !== next - 1);
                });
                offer.querySelectorAll(".sd-dots button").forEach((dot, number) => {
                    number === next ? dot.setAttribute("aria-current", "true") : dot.removeAttribute("aria-current");
                });
            };
            // Only a picture that is really there replaces the one before.
            picture ? picture.decode().then(show, () => {}) : show();
        };
        return (isVisible) => {
            clearInterval(timer);
            if (isVisible && !isStill) {
                timer = setInterval(() => {
                    if (!this.isChosen && !offer.matches(":hover, :focus-within")) {
                        this.showPicture((index + 1) % (more.length + 1));
                    }
                }, 5000);
            }
        };
    }

    onDot(ev) {
        this.isChosen = true;
        this.showPicture?.([...ev.currentTarget.parentElement.children].indexOf(ev.currentTarget));
    }

    /** The corner card comes once per visit, only after the visitor has read a
     *  part of the page, and leaves when a form, another offer or the end is in sight. */
    waitForReader() {
        const isShownBefore = () => {
            try {
                return sessionStorage.getItem("sd_c") === "1";
            } catch {
                return true;
            }
        };
        // Not on small screens: there it would lie on the text.
        if (isShownBefore() || !window.sdPick || !window.matchMedia("(min-width: 992px)").matches) {
            return;
        }
        this.el.dataset.skip = document.querySelector(".sd-slot .sd-offer")?.dataset.sd || "";
        window.sdPick(this.el);
        const card = this.el.querySelector(".sd-offer");
        if (!card) {
            return;
        }
        const since = Date.now();
        const inTheWay = new Set();
        const blocks = document.querySelectorAll("form, .ss-cta, .sd-slot, .s_sd_offer, footer, .sh-end");
        const observer = new IntersectionObserver((entries) => {
            for (const entry of entries) {
                inTheWay[entry.isIntersecting ? "add" : "delete"](entry.target);
            }
            update();
        });
        blocks.forEach((block) => observer.observe(block));
        this.registerCleanup(() => observer.disconnect());
        let isStarted = false;
        const update = () => {
            const root = document.documentElement;
            const read = window.scrollY / Math.max(1, root.scrollHeight - window.innerHeight);
            const cookies = document.querySelector("#website_cookies_bar .modal.show, #website_cookies_bar .show");
            if (!isStarted && read > 0.25 && Date.now() - since > 8000 && !inTheWay.size && !cookies) {
                isStarted = true;
                this.el.hidden = false;
                try {
                    sessionStorage.setItem("sd_c", "1");
                } catch {
                    // Checked above.
                }
                this.watch(this.el);
            }
            this.el.classList.toggle("sd-in", isStarted && !inTheWay.size && !cookies);
            this.el.inert = !this.el.classList.contains("sd-in");
        };
        this.addListener(window, "scroll", update, { passive: true });
    }

    /** Wide screens: a card in the free space beside the text, or a narrow tab at
     *  the edge where there is no such space. It gives way to every other offer,
     *  to the open chat and to its invitation. */
    besideText() {
        const wide = window.matchMedia("(min-width: 1200px)");
        const text = document.querySelector(".o_wblog_post_content_field, .ss-page .ss-body");
        const chat = document.querySelector(".sa-root");
        const offers = [...document.querySelectorAll(".sd-slot, .s_sd_offer, .sd-hold")];
        window.sdPick?.(this.el.querySelector(".sd-box"));
        if (!this.el.querySelector(".sd-offer")) {
            return;
        }
        const isRtl = getComputedStyle(document.documentElement).direction === "rtl";
        const onScreen = (el) => {
            const box = el.getBoundingClientRect();
            return box.height > 0 && box.bottom > 0 && box.top < window.innerHeight;
        };
        const update = () => {
            this.frame = null;
            let mode = "";
            const isBusy = offers.some(onScreen) ||
                [...(chat?.querySelectorAll(".sa-panel, .sa-invite") || [])].some((el) => el.offsetHeight > 0);
            if (wide.matches && !isBusy && window.scrollY > 120) {
                mode = "tab";
                const box = text?.getBoundingClientRect();
                const middle = window.innerHeight / 2;
                if (box && box.top < middle - 190 && box.bottom > middle + 190) {
                    const width = document.documentElement.clientWidth;
                    const edges = [...text.children].map((el) => el.getBoundingClientRect()).filter((el) => el.width);
                    const free = isRtl ? Math.min(...edges.map((el) => el.left)) : width - Math.max(...edges.map((el) => el.right));
                    if (free >= 190) {
                        mode = "card";
                        this.el.style.setProperty("--sd-room", `${Math.min(free - 36, 288)}px`);
                    }
                }
            }
            if (mode !== this.mode) {
                this.mode = mode;
                this.el.hidden = false;
                this.el.classList.toggle("sd-as-card", mode === "card");
                this.el.classList.toggle("sd-as-tab", mode === "tab");
                this.toggleTab(false);
            }
        };
        const plan = () => (this.frame = this.frame || requestAnimationFrame(update));
        this.addListener(window, "scroll", plan, { passive: true });
        this.addListener(window, "resize", plan);
        if (chat) {
            const observer = new MutationObserver(plan);
            observer.observe(chat, { subtree: true, attributes: true, attributeFilter: ["class"] });
            this.registerCleanup(() => observer.disconnect());
        }
        this.registerCleanup(() => cancelAnimationFrame(this.frame));
        this.watch(this.el);
        update();
    }

    toggleTab(isOpen) {
        this.el.classList.toggle("sd-open", isOpen);
        this.el.querySelector(".sd-tab")?.setAttribute("aria-expanded", isOpen);
    }

    onTab() {
        this.toggleTab(!this.el.classList.contains("sd-open"));
    }

    onKey(ev) {
        if (ev.key === "Escape" && this.el.classList.contains("sd-open")) {
            this.toggleTab(false);
            this.el.querySelector(".sd-tab").focus();
        }
    }

    onOutside(ev) {
        if (this.el.classList.contains("sd-open") && !this.el.contains(ev.target)) {
            this.toggleTab(false);
        }
    }

    onGo(ev) {
        if (!this.isPreview) {
            tell("/sd/go", ev.currentTarget.closest(".sd-offer").dataset.sd);
        }
    }

    onClose(ev) {
        if (this.isPreview) {
            return;
        }
        const { sd } = ev.currentTarget.closest(".sd-offer").dataset;
        remember(sd, (me, day) => (me.x = day));
        // The same offer may be here twice: beside the text and, on a small screen, inside it.
        for (const offer of document.querySelectorAll(`.sd-offer[data-sd="${sd}"]`)) {
            offer.closest(".sd-rail, .sd-hold, .sd-slot").remove();
        }
    }
}

registry.category("public.interactions").add("sameh_ads.offer", Offer);
