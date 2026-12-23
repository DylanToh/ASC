(() => {
    "use strict";
    const root = document.documentElement;
    const preference = "trms.theme";
    let toggle;

    // Apply the saved preference before CSS loads. Storage can be disabled.
    function setTheme(value) {
        const dark = value !== "light";
        root.dataset.bsTheme = dark ? "dark" : "light";
        if (toggle) {
            toggle.setAttribute("aria-checked", String(dark));
            toggle.title = dark ? "Switch to light mode" : "Switch to dark mode";
        }
    }

    try { setTheme(localStorage.getItem(preference)); }
    catch { setTheme("dark"); }

    window.addEventListener("storage", event => {
        if (event.key === preference || event.key === null) setTheme(event.newValue);
    });

    function addReveal(input) {
        if (!input.parentElement.classList.contains("control")) {
            const control = document.createElement("div");
            control.className = "control";
            input.before(control);
            control.append(input);
        }
        const button = document.createElement("button");
        button.type = "button";
        button.className = "reveal";
        button.setAttribute("aria-controls", input.id);
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        const use = document.createElementNS(svg.namespaceURI, "use");
        svg.setAttribute("class", "icon");
        svg.setAttribute("aria-hidden", "true");
        svg.append(use);
        button.append(svg);
        input.after(button);

        function reveal(visible) {
            input.type = visible ? "text" : "password";
            button.title = visible ? "Hide password" : "Show password";
            button.setAttribute("aria-label", button.title);
            use.setAttribute("href", visible ? "#eye-off" : "#eye");
        }
        reveal(false);
        button.addEventListener("click", () => reveal(input.type === "password"));
        window.addEventListener("pagehide", () => reveal(false));
    }

    function enableFilter(filter) {
        const list = filter.closest("[data-list]");
        const rows = list.querySelectorAll(":scope > article, :scope > .entry");
        if (!rows.length) return;
        const search = filter.querySelector("input");
        const status = filter.querySelector('[role="status"]');
        const normalize = text => text.trim().toLowerCase().replace(/\s+/g, " ");
        const labels = Array.from(rows, row => normalize(row.textContent));
        function update() {
            const query = normalize(search.value);
            let matches = 0;
            rows.forEach((row, index) => {
                row.hidden = !labels[index].includes(query);
                if (!row.hidden) matches++;
            });
            status.textContent = !query ? "" : matches ? matches + " of " + rows.length : "No matches. Try a different search.";
        }
        filter.hidden = false;
        search.addEventListener("input", update);
        window.addEventListener("pageshow", update);
        update();
    }

    document.addEventListener("DOMContentLoaded", () => {
        toggle = document.querySelector(".theme");
        setTheme(root.dataset.bsTheme);
        toggle.hidden = false;
        toggle.addEventListener("click", () => {
            setTheme(root.dataset.bsTheme === "dark" ? "light" : "dark");
            try { localStorage.setItem(preference, root.dataset.bsTheme); }
            catch { /* Keep the current page usable without persistent storage. */ }
        });
        document.querySelectorAll('input[type="password"][id]').forEach(addReveal);
        document.querySelectorAll(".filter").forEach(enableFilter);
        const menu = document.querySelector(".menu");
        if (menu) {
            const nav = document.getElementById("destinations");
            const current = nav.querySelector('[aria-current="page"]');
            menu.querySelector("span").textContent = current ? current.textContent.trim() : "Workspace";
            menu.hidden = false;
            const expanded = () => menu.getAttribute("aria-expanded") === "true";
            menu.addEventListener("click", () => menu.setAttribute("aria-expanded", String(!expanded())));
            nav.addEventListener("click", () => menu.setAttribute("aria-expanded", "false"));
            document.addEventListener("keydown", event => {
                if (event.key === "Escape" && expanded()) {
                    menu.setAttribute("aria-expanded", "false");
                    menu.focus();
                }
            });
        }
    });
})();
