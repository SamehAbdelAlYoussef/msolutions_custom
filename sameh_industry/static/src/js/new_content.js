/** @odoo-module **/

import {
    MODULE_STATUS,
    NewContentSystrayItem,
} from "@website/client_actions/website_preview/new_content_systray_item";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";

patch(NewContentSystrayItem.prototype, {
    setup() {
        super.setup();
        this.state.newContentElements.push({
            moduleName: "sameh_industry",
            moduleXmlId: "sameh_industry.sameh.industry",
            status: MODULE_STATUS.INSTALLED,
            icon: "/website/static/description/icon.png",
            title: _t("Industry"),
            description: _t("Present an industry you work with"),
            model: "sameh.industry",
            createNewContent: () => this.onAddContent("sameh_industry.sameh_industry_action_add", true),
        });
    },
});
