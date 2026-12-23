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
        const items = [
            ["sameh.service", "sameh_seo.sameh_service_action_add", _t("Service"), _t("Present a service")],
            ["sameh.case.study", "sameh_seo.sameh_case_study_action_add", _t("Case Study"), _t("Present a project")],
        ];
        for (const [model, action, title, description] of items) {
            this.state.newContentElements.push({
                moduleName: "sameh_seo",
                moduleXmlId: `sameh_seo.${model}`,
                status: MODULE_STATUS.INSTALLED,
                icon: "/website/static/description/icon.png",
                title,
                description,
                model,
                createNewContent: () => this.onAddContent(action, true),
            });
        }
    },
});
