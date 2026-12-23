/** @odoo-module **/

import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

/**
 * Bootstrap opens and closes the picture panel, with arrow keys and Escape.
 * Added here: one panel at a time, Escape while the focus is elsewhere, new tab
 * with Ctrl or Cmd, a real link inside the "+" menu of a narrow header, and
 * room to scroll when the window is low.
 */
export class PanelMenu extends Interaction {
    static selector = "header .si-toggle";
    dynamicContent = {
        _root: {
            "t-on-click": this.onClick,
            "t-on-show.bs.dropdown": this.onShow,
        },
        _document: { "t-on-keydown": this.onKeydown },
    };

    get dropdown() {
        return window.Dropdown.getOrCreateInstance(this.el);
    }

    onClick(ev) {
        if (this.el.closest(".o_extra_menu_items")) {
            window.location.href = this.el.href;
        } else if (ev.ctrlKey || ev.metaKey) {
            this.dropdown.hide();
            window.open(this.el.href, "_blank", "noopener");
        }
    }

    onShow() {
        for (const el of document.querySelectorAll("header .dropdown-toggle.show")) {
            if (el !== this.el && !el.closest(".o_extra_menu_items")) {
                window.Dropdown.getOrCreateInstance(el).hide();
            }
        }
        const bottom = this.el.closest(".navbar").getBoundingClientRect().bottom;
        this.el.nextElementSibling.style.maxHeight = `${Math.max(240, window.innerHeight - bottom)}px`;
    }

    onKeydown(ev) {
        if (ev.key === "Escape" && this.el.classList.contains("show")) {
            this.dropdown.hide();
            this.el.focus();
        }
    }
}

registry.category("public.interactions").add("sameh_industry.panel_menu", PanelMenu);
