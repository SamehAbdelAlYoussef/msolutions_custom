/* Homepage helpers: contact details and the self-service signup sheet.
   The scroll journey lives in interactions/journey.js. */
(function () {
    "use strict";

    function brandContact() {
        // Replace Odoo's placeholder header phone/email with the real ones.
        var TEL = "+201131316911", TEL_DISP = "01131316911", EMAIL = "info@msolutions-eg.com";
        Array.prototype.forEach.call(document.querySelectorAll('a[href="tel:+1 555-555-5556"]'), function (a) {
            a.setAttribute("href", "tel:" + TEL);
            var t = a.querySelector(".o_force_ltr small") || a.querySelector(".o_force_ltr") || a.querySelector("small");
            if (t) { t.textContent = TEL_DISP; } else { a.textContent = TEL_DISP; }
        });
        Array.prototype.forEach.call(document.querySelectorAll('a[href^="mailto:info@yourcompany"]'), function (a) {
            a.setAttribute("href", "mailto:" + EMAIL);
            var t = a.querySelector(".o_force_ltr small") || a.querySelector(".o_force_ltr") || a.querySelector("small");
            if (t) { t.textContent = EMAIL; } else { a.textContent = EMAIL; }
        });
    }

    var AR = document.documentElement.lang.indexOf("ar") === 0;
    var TEXT = AR ? {
        go: "أنشئ نظامي", busy: "جاري الإنشاء…", error: "حدث خطأ.", offline: "تعذّر الاتصال، حاول مرة أخرى.",
        failed: "تعذّر إكمال الإنشاء.", slow: "الإنشاء يستغرق وقتًا أطول من المعتاد، سنُعلمك قريبًا.",
        address: "حروف إنجليزية صغيرة وأرقام فقط، 3 خانات على الأقل، ويبدأ بحرف.", company: "من فضلك اكتب اسم الشركة.",
    } : {
        go: "Create my system", busy: "Creating…", error: "Something went wrong.", offline: "No connection. Try again.",
        failed: "The system could not be completed.", slow: "This is taking longer than usual. We will let you know soon.",
        address: "Use small English letters and digits, at least 3, starting with a letter.", company: "Please write the company name.",
    };

    function cleanAddress(value) {
        return (value || "").toLowerCase().replace(/[^a-z0-9]+/g, "").replace(/^[0-9]+/, "").slice(0, 31);
    }

    function rpc(url, params) {
        return fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ jsonrpc: "2.0", method: "call", params: params || {} }),
        }).then(function (r) { return r.json(); }).then(function (j) { return j.result || {}; });
    }

    function initSignup() {
        var wiz = document.getElementById("ms-signup");
        if (!wiz) return;
        var form = wiz.querySelector(".ms-signup-form");
        var result = wiz.querySelector(".ms-signup-result");
        var pkgLabel = wiz.querySelector(".ms-signup-pkg");
        var pkgInput = form.querySelector("[name=package]");
        var planInput = form.querySelector("[name=plan]");
        var msg = wiz.querySelector(".ms-signup-msg");
        var go = form.querySelector(".ms-signup-go");
        var company = form.querySelector("[name=company]");
        var sub = form.querySelector("[name=subdomain]");
        var subEdited = false;

        var sheet = wiz.querySelector(".ms-signup-sheet");
        function openSheet(pkg, plan, address) {
            // The package is sent by its key; the visitor reads its name.
            var card = wiz.parentElement.querySelector('.ms-plan-cta[data-package="' + (pkg || "basic") + '"]');
            pkgLabel.textContent = card ? card.closest(".ms-plan").querySelector(".ms-plan-name").textContent : "";
            pkgInput.value = pkg || "basic";
            if (planInput) planInput.value = plan || "";
            if (address) { sub.value = address; subEdited = true; }
            msg.textContent = "";
            result.hidden = true;
            form.hidden = false;
            wiz.hidden = false;
            wiz.setAttribute("aria-hidden", "false");
            if (sheet) sheet.scrollTop = 0;       // always open at the top
            void wiz.offsetWidth;                 // reflow so the slide-up transition runs
            wiz.classList.add("is-open");
            document.documentElement.style.overflow = "hidden";
            // focus without scrolling the sheet (which pushed mobile to mid-form)
            setTimeout(function () {
                if (sheet) sheet.scrollTop = 0;
                try { company.focus({ preventScroll: true }); } catch (_e) { /* no focus if unsupported */ }
            }, 460);
        }
        function closeSheet() {
            wiz.classList.remove("is-open");
            wiz.setAttribute("aria-hidden", "true");
            document.documentElement.style.overflow = "";
            setTimeout(function () { wiz.hidden = true; }, 450);
        }

        // Every "start" link opens the form, on its own package if it names one.
        document.addEventListener("click", function (e) {
            var link = e.target.closest('a[href$="#ms-start"]');
            var card = !link && e.target.closest(".ms-plan");
            if (card) link = card.querySelector(".ms-plan-cta");
            if (!link) return;
            e.preventDefault();
            openSheet(link.getAttribute("data-package"), link.getAttribute("data-plan"));
        });
        // The short form at the end of the page: address first.
        var quick = document.querySelector(".ms-quick");
        if (quick) {
            quick.elements.address.addEventListener("input", function () {
                this.value = cleanAddress(this.value);
            });
            quick.addEventListener("submit", function (e) {
                e.preventDefault();
                openSheet("", "", quick.elements.address.value);
            });
        }
        if (location.hash === "#ms-start") openSheet();
        Array.prototype.forEach.call(wiz.querySelectorAll("[data-close]"), function (el) {
            el.addEventListener("click", closeSheet);
        });
        document.addEventListener("keydown", function (e) {
            if (e.key === "Escape" && !wiz.hidden) closeSheet();
        });

        sub.addEventListener("input", function () { subEdited = true; sub.value = cleanAddress(sub.value); });
        company.addEventListener("input", function () {
            if (subEdited) return;
            sub.value = cleanAddress(company.value);
        });

        form.noValidate = true;
        form.addEventListener("submit", function (e) {
            e.preventDefault();
            msg.textContent = "";
            if (!company.value.trim()) { msg.textContent = TEXT.company; company.focus(); return; }
            if (!/^[a-z][a-z0-9]{2,30}$/.test(sub.value)) { msg.textContent = TEXT.address; sub.focus(); return; }
            var data = {};
            ["company", "activity", "subdomain", "email", "phone", "package", "plan", "company_url"].forEach(function (n) {
                var el = form.querySelector("[name=" + n + "]");
                data[n] = el ? el.value : "";
            });
            go.disabled = true; go.textContent = TEXT.busy;
            rpc("/ms/signup", data).then(function (r) {
                if (!r.ok) { msg.textContent = r.error || TEXT.error; go.disabled = false; go.textContent = TEXT.go; return; }
                poll(0);
            }).catch(function () { msg.textContent = TEXT.offline; go.disabled = false; go.textContent = TEXT.go; });
        });

        function poll(n) {
            rpc("/ms/signup/status", {}).then(function (r) {
                if (r.state === "active") { showResult(r); return; }
                if (r.state === "error") { msg.textContent = r.error || TEXT.failed; go.disabled = false; go.textContent = TEXT.go; return; }
                if (n > 40) { msg.textContent = TEXT.slow; go.disabled = false; go.textContent = TEXT.go; return; }
                setTimeout(function () { poll(n + 1); }, 2000);
            }).catch(function () { setTimeout(function () { poll(n + 1); }, 2500); });
        }

        function showResult(r) {
            form.hidden = true;
            result.hidden = false;
            var u = result.querySelector(".ms-res-url");
            u.textContent = r.url; u.href = r.url;
            result.querySelector(".ms-res-login").textContent = r.login;
            result.querySelector(".ms-res-pass").textContent = r.password;
            result.querySelector(".ms-res-open").href = "/ms/signup/open";
            result.scrollIntoView({ behavior: "smooth", block: "center" });
        }
    }

    function init() { brandContact(); initSignup(); }
    if (document.readyState !== "loading") init();
    else document.addEventListener("DOMContentLoaded", init);
})();
