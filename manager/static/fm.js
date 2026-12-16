/* Frappe Multibench UI controller: fetch helpers, jobs, modals and page actions. */
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const icons = {
    check: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m5 12 5 5L20 7"/></svg>',
    x: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m6 6 12 12M18 6 6 18"/></svg>',
    warn: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M10.3 3.7 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.7a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/></svg>',
  };

  // ------------------------------------------------------------------ toast
  function toast(title, message = "", kind = "ok") {
    const stack = $("#toasts");
    if (!stack) return;
    const node = document.createElement("div");
    node.className = `toast ${kind}`;
    node.innerHTML = `<span class="toast-icon">${kind === "err" ? icons.warn : icons.check}</span>`;
    const body = document.createElement("div");
    const strong = document.createElement("strong");
    strong.textContent = title;
    body.append(strong);
    if (message) {
      const span = document.createElement("span");
      span.textContent = message;
      body.append(span);
    }
    node.append(body);
    stack.append(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transform = "translateY(6px)";
      setTimeout(() => node.remove(), 220);
    }, 5000);
  }

  // ------------------------------------------------------------------ fetch
  async function request(url, options = {}) {
    const opts = {
      method: options.method || "GET",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    };
    if (options.json !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(options.json);
    }
    if (options.form !== undefined) opts.body = options.form;
    let response;
    try {
      response = await fetch(url, opts);
    } catch (err) {
      throw new Error(`Network error: ${err.message}`);
    }
    let data = {};
    try {
      data = await response.json();
    } catch (_) {
      /* non-JSON error body */
    }
    if (!response.ok || data.ok === false) {
      const message = data.error || data.detail || `${response.status} ${response.statusText}`;
      const error = new Error(typeof message === "string" ? message : JSON.stringify(message));
      error.code = typeof data.code === "string" ? data.code : "";
      error.status = response.status;
      throw error;
    }
    return data;
  }

  // ------------------------------------------------------------------ modal
  const modal = $("#modal");
  const modalConfirm = $("#modal-confirm");
  let modalAction = null;

  function closeModal() {
    if (!modal) return;
    modal.hidden = true;
    modal.classList.remove("can-confirm");
    modalAction = null;
  }

  function openModal({ kicker = "Confirm", title, body, confirmLabel = "Confirm", danger = true, action }) {
    if (!modal) return;
    $("#modal-kicker").textContent = kicker;
    $("#modal-title").textContent = title;
    const bodyNode = $("#modal-body");
    bodyNode.replaceChildren();
    if (typeof body === "string") bodyNode.innerHTML = body;
    else if (body) bodyNode.append(body);
    modalConfirm.textContent = confirmLabel;
    modalConfirm.className = danger ? "btn btn-danger" : "btn btn-primary";
    modal.classList.add("can-confirm");
    modalAction = action || null;
    modal.hidden = false;
    const firstInput = bodyNode.querySelector("input, select, textarea");
    if (firstInput) setTimeout(() => firstInput.focus(), 30);
  }

  if (modal) {
    $$("[data-close-modal]", modal).forEach((btn) => btn.addEventListener("click", closeModal));
    modalConfirm?.addEventListener("click", async () => {
      if (!modalAction) return closeModal();
      const fn = modalAction;
      modalConfirm.disabled = true;
      try {
        await fn();
      } catch (err) {
        toast("Action failed", err.message, "err");
      } finally {
        modalConfirm.disabled = false;
      }
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !modal.hidden) closeModal();
    });
  }

  // ------------------------------------------------------------------ about
  const aboutModal = $("#about-modal");

  function closeAbout() {
    if (!aboutModal) return;
    aboutModal.hidden = true;
  }

  if (aboutModal) {
    $$("[data-open-about]").forEach((btn) =>
      btn.addEventListener("click", () => {
        aboutModal.hidden = false;
        $(".modal-head .icon-btn", aboutModal)?.focus();
      })
    );
    $$("[data-close-about]", aboutModal).forEach((btn) => btn.addEventListener("click", closeAbout));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !aboutModal.hidden) closeAbout();
    });
  }

  function field(label, input) {
    const wrap = document.createElement("label");
    wrap.className = "field";
    const span = document.createElement("span");
    span.textContent = label;
    wrap.append(span, input);
    return wrap;
  }

  // ------------------------------------------------------------------ jobs
  const drawer = $("#job-drawer");
  let jobTimer = null;
  let jobAfterReload = false;

  function setJobStatus(status) {
    const pill = $("#job-status");
    if (!pill) return;
    pill.className = `status-pill status-${status}`;
    pill.innerHTML = '<span class="dot"></span>' + status;
  }

  const pageLog = $("#job-page-log");

  function watchJob(job, reloadOnDone = false) {
    // A string means "navigate here when the job finishes"; true means reload.
    jobAfterReload = reloadOnDone;
    const useDrawer = drawer && !pageLog;
    if (useDrawer) {
      drawer.hidden = false;
      drawer.classList.add("is-running");
      $("#job-title").textContent = job.title || "Background job";
      $("#job-id").textContent = job.id || "";
      const link = $("#job-link");
      if (link) link.href = job.id ? `/jobs/${job.id}` : "/jobs";
      $("#job-log").textContent = "Waiting for output…";
    }
    if (!job.id) {
      if (useDrawer) setJobStatus("queued");
      return;
    }
    if (useDrawer) setJobStatus(job.status || "queued");
    clearInterval(jobTimer);
    const tick = async () => {
      try {
        const data = await request(`/api/jobs/${job.id}?lines=800`);
        const current = data.job;
        if (useDrawer) setJobStatus(current.status);
        const log = useDrawer ? $("#job-log") : pageLog;
        if (log) {
          log.textContent = data.log || "(no output yet)";
          log.scrollTop = log.scrollHeight;
        }
        if (useDrawer) {
          $("#job-duration").textContent = current.started_at
            ? `started ${current.started_at.slice(11, 19)}`
            : "";
        }
        if (["success", "failed", "cancelled", "interrupted"].includes(current.status)) {
          clearInterval(jobTimer);
          jobTimer = null;
          if (useDrawer) drawer.classList.remove("is-running");
          if (current.status === "success") toast("Job finished", current.title, "ok");
          else toast(`Job ${current.status}`, current.error || current.title, "err");
          if (jobAfterReload) {
            const target = typeof jobAfterReload === "string" ? jobAfterReload : "";
            setTimeout(() => {
              if (target) location.href = target;
              else location.reload();
            }, 1200);
          }
        }
      } catch (_) {
        /* transient errors are retried on the next tick */
      }
    };
    tick();
    jobTimer = setInterval(tick, 1500);
  }

  $("#job-drawer [data-close-job]")?.addEventListener("click", () => {
    drawer.hidden = true;
    clearInterval(jobTimer);
  });

  async function cancelJob(id) {
    const data = await request(`/api/jobs/${id}/cancel`, { method: "POST", json: {} });
    toast("Cancellation requested", data.job?.title || id, "ok");
  }

  $$("[data-cancel-job]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await cancelJob(btn.dataset.cancelJob || $("#job-id")?.textContent || "");
      } catch (err) {
        toast("Could not cancel", err.message, "err");
      }
    });
  });

  const liveJob = $("[data-job-live]");
  if (liveJob && liveJob.dataset.jobLive) {
    watchJob({ id: liveJob.dataset.jobLive, title: "Background job", status: "running" });
  }

  // ------------------------------------------------------------------ tabs
  const tabs = $$(".tab");
  function activateTab(name) {
    tabs.forEach((tab) => {
      const selected = tab.dataset.tab === name;
      tab.classList.toggle("active", selected);
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
    });
    $$(".tab-panel").forEach((panel) => panel.classList.toggle("active", panel.dataset.panel === name));
    if (history.replaceState) history.replaceState(null, "", `#${name}`);
  }
  tabs.forEach((tab) => tab.addEventListener("click", () => activateTab(tab.dataset.tab)));
  tabs.forEach((tab, index) => {
    tab.addEventListener("keydown", (event) => {
      let next = null;
      if (event.key === "ArrowRight") next = tabs[(index + 1) % tabs.length];
      else if (event.key === "ArrowLeft") next = tabs[(index - 1 + tabs.length) % tabs.length];
      else if (event.key === "Home") next = tabs[0];
      else if (event.key === "End") next = tabs[tabs.length - 1];
      if (!next) return;
      event.preventDefault();
      activateTab(next.dataset.tab);
      next.focus();
    });
  });
  if (location.hash) {
    const name = location.hash.slice(1);
    if ($(`.tab[data-tab="${CSS.escape(name)}"]`)) activateTab(name);
  }

  // ------------------------------------------------------------------ sidebar
  $("[data-toggle-sidebar]")?.addEventListener("click", () => document.body.classList.toggle("sidebar-open"));

  // ------------------------------------------------------------------ theme
  const themeMedia = window.matchMedia("(prefers-color-scheme: dark)");
  const themeMeta = $('meta[name="theme-color"]');
  const themeColors = { dark: "#141210", light: "#f8f6f3" };

  function paintTheme(mode) {
    const dark = mode === "dark" || (mode === "auto" && themeMedia.matches);
    const root = document.documentElement;
    root.dataset.theme = dark ? "dark" : "light";
    root.dataset.themeMode = mode;
    if (themeMeta) themeMeta.content = themeColors[dark ? "dark" : "light"];
    $$("[data-theme-set]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.themeSet === mode));
    });
  }

  // Delegated: the switch keeps working regardless of when the buttons render.
  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target.closest("[data-theme-set]") : null;
    if (!target) return;
    const mode = target.dataset.themeSet || "auto";
    try {
      if (mode === "auto") localStorage.removeItem("fm-theme");
      else localStorage.setItem("fm-theme", mode);
    } catch (error) {
      /* storage disabled: the choice still applies to this page */
    }
    paintTheme(mode);
  });

  themeMedia.addEventListener("change", () => {
    if (document.documentElement.dataset.themeMode === "auto") paintTheme("auto");
  });

  paintTheme(document.documentElement.dataset.themeMode || "auto");

  // ------------------------------------------------------------------ copy
  $$("[data-copy]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(btn.dataset.copy);
        toast("Copied", btn.dataset.copy, "ok");
      } catch (_) {
        toast("Copy failed", "Clipboard access was blocked", "err");
      }
    });
  });

  // ------------------------------------------------------------------ simple API buttons
  let liveEpoch = 0;
  $$("[data-api]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const url = btn.dataset.api;
      if (!url) return;
      if (btn.dataset.confirm && !window.confirm(btn.dataset.confirm)) return;
      let body = {};
      if (btn.dataset.body) {
        try {
          body = JSON.parse(btn.dataset.body);
        } catch (_) {
          body = {};
        }
      }
      if (btn.hasAttribute("data-live-stack")) liveEpoch += 1;
      btn.disabled = true;
      try {
        const data = await request(url, { method: "POST", json: body });
        if (data.job) watchJob(data.job, Boolean(btn.dataset.reload));
        else if (btn.hasAttribute("data-live-stack") && data.status) {
          // Stack start/stop returns the new state synchronously. Paint it at
          // once, then let the live poll pick up the ports that open a moment
          // later (the web server is not listening the instant start returns).
          liveEpoch += 1;
          applyLiveBenchStatus({ key: data.status.key, status: data.status });
          refreshLiveStatus();
          if (data.action === "start" || data.action === "restart") {
            setTimeout(refreshLiveStatus, 900);
            setTimeout(refreshLiveStatus, 2000);
          }
        } else if (btn.dataset.reload) {
          toast("Done", "Reloading…", "ok");
          setTimeout(() => location.reload(), 600);
        } else toast("Done", url, "ok");
      } catch (err) {
        if (err.status === 404 && url.startsWith("/api/update")) {
          toast(
            "Restart needed",
            "This manager process is running older code and has no update API yet. Restart it, then try again.",
            "err"
          );
        } else {
          toast("Request failed", err.message, "err");
        }
      } finally {
        btn.disabled = false;
      }
    });
  });

  // ------------------------------------------------------------------ forms (JSON)
  function formToObject(form) {
    const data = {};
    const fd = new FormData(form);
    for (const [key, value] of fd.entries()) {
      if (typeof value !== "string") continue;
      if (Object.prototype.hasOwnProperty.call(data, key)) {
        if (!Array.isArray(data[key])) data[key] = [data[key]];
        data[key].push(value);
      } else {
        data[key] = value;
      }
    }
    return data;
  }

  async function submitForm(form) {
    const url = form.dataset.apiForm;
    if (!url) return;
    // Forms carry plain-language messages beside the fields they describe; show
    // the first broken rule as a toast and put the cursor back in that field.
    const invalid = $$("input[data-error]", form).find((input) => !input.checkValidity());
    if (invalid) {
      toast("Check this field", invalid.dataset.error, "err");
      invalid.focus();
      return;
    }
    const body = formToObject(form);
    if (form.id === "new-bench-form") {
      body.apps = collectApps();
    }
    if (body.sites !== undefined && !Array.isArray(body.sites)) body.sites = [body.sites];
    const filesBox = form.querySelector('[name="with_files"]');
    if (filesBox) body.with_files = filesBox.checked;
    const defaultBox = form.querySelector('[name="set_default"]');
    if (defaultBox) body.set_default = defaultBox.checked;
    const refresh = form.dataset.afterJob === "refresh" || form.id === "restore-existing-form";
    const redirect =
      form.dataset.afterJob === "bench" && body.key ? `/benches/${encodeURIComponent(body.key)}` : "";
    const submit = form.querySelector('[type="submit"]');
    if (submit) submit.disabled = true;
    try {
      const data = await request(url, { method: "POST", json: body });
      if (data.job) {
        if (form.id === "new-bench-form") clearNewBenchDraft();
        watchJob(data.job, redirect || refresh);
        toast("Job started", data.job.title, "ok");
      } else {
        const success = form.dataset.success;
        if (success) toast(success, form.dataset.successDetail || "", "ok");
        else toast("Done", url, "ok");
        if (form.id === "new-bench-form") clearNewBenchDraft();
        if (refresh || form.dataset.afterJob) setTimeout(() => location.reload(), 700);
      }
    } catch (err) {
      toast("Could not submit", err.message, "err");
    } finally {
      if (submit) submit.disabled = false;
    }
  }

  $$("[data-api-form]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      submitForm(form);
    });
  });

  // ------------------------------------------------------------------ upload form
  const uploadForm = $("[data-upload-form]");
  uploadForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submit = uploadForm.querySelector('[type="submit"]');
    if (submit) submit.disabled = true;
    try {
      const data = await request(uploadForm.dataset.uploadForm, {
        method: "POST",
        form: new FormData(uploadForm),
      });
      if (data.job) watchJob(data.job, true);
    } catch (err) {
      toast("Restore failed", err.message, "err");
    } finally {
      if (submit) submit.disabled = false;
    }
  });

  // ------------------------------------------------------------------ git credentials
  function revealAppAuth(panel, selector) {
    if (!panel) return;
    panel.hidden = false;
    const toggle = document.querySelector(`[aria-controls="${panel.id}"]`);
    if (toggle) toggle.setAttribute("aria-expanded", "true");
    const input = selector ? $(selector, panel) : panel.querySelector("input");
    if (input) setTimeout(() => input.focus(), 30);
  }

  $$("[data-toggle-app-auth]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const panel = document.getElementById(btn.dataset.toggleAppAuth);
      if (!panel) return;
      panel.hidden = !panel.hidden;
      btn.setAttribute("aria-expanded", panel.hidden ? "false" : "true");
      if (!panel.hidden) panel.querySelector("input")?.focus();
    });
  });

  // ------------------------------------------------------------------ install app form
  const appForm = $("[data-app-form]");
  const installAuth = $("#install-app-auth");
  const installToken = $("#install-app-token");
  appForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = appForm.querySelector('[name="app_name"]').value.trim();
    const ref = appForm.querySelector('[name="app_ref"]').value.trim();
    const url = appForm.querySelector('[name="app_url"]').value.trim();
    const username = appForm.querySelector('[name="app_username"]')?.value.trim() || "";
    const token = appForm.querySelector('[name="app_token"]')?.value.trim() || "";
    const remember = Boolean(appForm.querySelector('[name="app_remember"]')?.checked);
    const sites = $$('input[name="sites"]:checked', appForm).map((box) => box.value);
    if (!name) return toast("Missing app name", "Enter the app repository name", "err");
    if (!sites.length) return toast("No sites selected", "Choose at least one site", "err");
    const spec = { name, ref, url, username, token, remember };
    const submit = appForm.querySelector('[type="submit"]');
    if (submit) submit.disabled = true;
    const installed = new Set((appForm.dataset.installedApps || "").split(/\s+/).filter(Boolean));
    if (!installed.has(name)) {
      try {
        // Verify first so a private repository asks for credentials instead of
        // failing later inside a long-running job. An app already checked out in
        // this bench needs no fetch, so it goes straight to the install step.
        await request("/api/apps/verify", { method: "POST", json: spec });
      } catch (err) {
        if (err.code === "auth_required" || err.code === "auth_failed") {
          revealAppAuth(installAuth, '[name="app_username"]');
        }
        toast("Could not verify the app", err.message, "err");
        if (submit) submit.disabled = false;
        return;
      }
    }
    try {
      const data = await request(appForm.dataset.appForm, {
        method: "POST",
        json: { apps: [spec], sites },
      });
      if (data.job) {
        watchJob(data.job, true);
        if (installToken) installToken.value = "";
        if (installAuth) installAuth.hidden = true;
      }
    } catch (err) {
      toast("Could not install", err.message, "err");
    } finally {
      if (submit) submit.disabled = false;
    }
  });

  // ------------------------------------------------------------------ new bench logic
  const benchForm = $("#new-bench-form");
  const presetInputs = $$('input[name="preset"]');
  const appPicker = $("#preset-apps");
  const NEW_BENCH_DRAFT_KEY = "fm-new-bench-draft";

  function isPageReload() {
    const nav = performance.getEntriesByType?.("navigation")?.[0];
    if (nav && typeof nav.type === "string") return nav.type === "reload";
    return performance.navigation?.type === 1;
  }

  function readNewBenchDraft() {
    try {
      const raw = sessionStorage.getItem(NEW_BENCH_DRAFT_KEY);
      if (!raw) return null;
      const data = JSON.parse(raw);
      return data && typeof data === "object" ? data : null;
    } catch (_) {
      return null;
    }
  }

  function writeNewBenchDraft(data) {
    try {
      sessionStorage.setItem(NEW_BENCH_DRAFT_KEY, JSON.stringify(data));
    } catch (_) {
      /* storage disabled: the form still works, just without draft restore */
    }
  }

  function clearNewBenchDraft() {
    try {
      sessionStorage.removeItem(NEW_BENCH_DRAFT_KEY);
    } catch (_) {
      /* ignore */
    }
  }

  function selectedPreset() {
    return presetInputs.find((input) => input.checked);
  }

  function collectNewBenchDraft() {
    if (!benchForm) return null;
    const advanced = $("#advanced");
    return {
      preset: selectedPreset()?.value || "",
      key: $("#bench-key")?.value || "",
      site: $("#bench-site")?.value || "",
      siteTouched: $("#bench-site")?.dataset.touched || "",
      frappeRef: $("#frappe-ref")?.value || "",
      python: $("#python-version")?.value || "",
      node: $("#node-version")?.value || "",
      mariadb: $("#mariadb-version")?.value || "",
      webPort: $("#web-port")?.value || "",
      notes: benchForm.querySelector('[name="notes"]')?.value || "",
      advancedOpen: Boolean(advanced && !advanced.hidden),
      removedPresetApps: Array.from(removedPresetApps),
      presetAppChecks: $$('input[data-preset-app]', appPicker).map((box) => ({ spec: box.value, checked: box.checked })),
      customApps: customApps.map((app) => ({
        name: app.name || "",
        ref: app.ref || "",
        url: app.url || "",
        enabled: app.enabled !== false,
      })),
    };
  }

  function saveNewBenchDraft() {
    if (!benchForm) return;
    const draft = collectNewBenchDraft();
    if (draft) writeNewBenchDraft(draft);
  }

  const customApps = [];
  const customAppName = $("#custom-app-name");
  const customAppRef = $("#custom-app-ref");
  const customAppUrl = $("#custom-app-url");
  const customAppUsername = $("#custom-app-username");
  const customAppToken = $("#custom-app-token");
  const customAppRemember = $("#custom-app-remember");
  const customAppAuth = $("#custom-app-auth");
  const addCustomAppBtn = $("#add-custom-app");
  const customAppStatus = $("#custom-app-status");

  const removedPresetApps = new Set();

  function listedDefaultSpecs() {
    const preset = selectedPreset();
    return (preset?.dataset.apps || "")
      .split(/\s+/)
      .filter(Boolean)
      .filter((spec) => !removedPresetApps.has(spec));
  }

  function presetSpecs() {
    if (!appPicker) return [];
    return $$('input[data-preset-app]', appPicker)
      .filter((box) => box.checked)
      .map((box) => box.value);
  }

  function collectApps() {
    const customNames = new Set(customApps.map((app) => app.name.toLowerCase()));
    const apps = presetSpecs().filter((spec) => !customNames.has(spec.split(":", 1)[0].toLowerCase()));
    customApps.forEach((app) => {
      if (app.enabled === false) return;
      apps.push({
        name: app.name,
        ref: app.ref,
        url: app.url,
        username: app.username || "",
        token: app.token || "",
        remember: Boolean(app.remember),
      });
    });
    return apps;
  }

  function appLabel(spec) {
    if (typeof spec === "object") return spec.ref ? `${spec.name}:${spec.ref}` : spec.name;
    const [name, ref = ""] = spec.split(":", 2);
    return ref ? `${name}:${ref}` : name;
  }

  function setAppStatus(message, kind = "") {
    if (!customAppStatus) return;
    customAppStatus.textContent = message;
    customAppStatus.className = `app-status ${kind}`.trim();
  }

  function appExists(name) {
    const wanted = name.trim().toLowerCase();
    if (!wanted) return false;
    if (listedDefaultSpecs().some((spec) => spec.split(":", 1)[0].toLowerCase() === wanted)) return true;
    return customApps.some((app) => app.name.toLowerCase() === wanted);
  }

  function buildAppRow({ spec = "", name, detail, checked, onToggle, onRemove }) {
    const row = document.createElement("div");
    row.className = "app-option app-option-static";
    const body = document.createElement("label");
    body.className = "app-option-body";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.className = "app-check";
    box.checked = checked;
    if (spec) {
      box.value = spec;
      box.dataset.presetApp = "";
    }
    if (onToggle) box.addEventListener("change", () => onToggle(box.checked));
    const main = document.createElement("span");
    main.className = "app-main";
    const strong = document.createElement("strong");
    strong.textContent = name;
    const small = document.createElement("small");
    small.textContent = detail;
    small.title = detail;
    main.append(strong, small);
    body.append(box, main);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "app-remove";
    remove.title = `Remove ${name}`;
    remove.setAttribute("aria-label", `Remove ${name}`);
    remove.innerHTML = icons.x;
    remove.addEventListener("click", onRemove);
    row.append(body, remove);
    return row;
  }

  let verifyingApp = false;

  async function addCustomApp() {
    if (verifyingApp) return;
    const name = customAppName?.value.trim() || "";
    const ref = customAppRef?.value.trim() || "";
    const url = customAppUrl?.value.trim() || "";
    const username = customAppUsername?.value.trim() || "";
    const token = customAppToken?.value.trim() || "";
    const remember = Boolean(customAppRemember?.checked);
    if (!name && !url) {
      setAppStatus("Enter an app name or paste a Git URL.", "err");
      customAppName?.focus();
      return;
    }
    verifyingApp = true;
    if (addCustomAppBtn) addCustomAppBtn.disabled = true;
    setAppStatus(`Verifying ${name || url}…`, "pending");
    try {
      const data = await request("/api/apps/verify", {
        method: "POST",
        json: { name, ref, url, username, token, remember },
      });
      const app = data.app || {};
      if (!app.name) throw new Error("The repository did not return an app name");
      if (appExists(app.name)) {
        setAppStatus(`${app.name} is already in this bench's app list.`, "err");
        return;
      }
      customApps.push({
        name: app.name,
        ref: app.ref || "",
        url: app.url || "",
        username,
        token,
        remember,
      });
      renderApps();
      setAppStatus(
        `Verified ${app.name}${app.ref ? ` at ${app.ref}` : ""}. Add another app or create the bench.`,
        "ok"
      );
      toast("App verified", app.name, "ok");
      if (customAppName) customAppName.value = "";
      if (customAppRef) customAppRef.value = "";
      if (customAppUrl) customAppUrl.value = "";
      if (customAppToken) customAppToken.value = "";
      if (customAppRemember) customAppRemember.checked = false;
      if (customAppAuth) customAppAuth.hidden = true;
      customAppName?.focus();
    } catch (err) {
      if (err.code === "auth_required" || err.code === "auth_failed") {
        revealAppAuth(customAppAuth, "#custom-app-username");
      }
      setAppStatus(err.message, "err");
      toast("App could not be verified", err.message, "err");
    } finally {
      verifyingApp = false;
      if (addCustomAppBtn) addCustomAppBtn.disabled = false;
    }
  }

  function renderApps(reset = false) {
    if (!appPicker || !benchForm) return;
    const prior = new Map();
    if (reset) {
      removedPresetApps.clear();
    } else {
      $$('input[data-preset-app]', appPicker).forEach((box) => prior.set(box.value, box.checked));
    }
    appPicker.replaceChildren();
    listedDefaultSpecs().forEach((spec) => {
      const [name, ref = ""] = spec.split(":", 2);
      appPicker.append(
        buildAppRow({
          spec,
          name,
          detail: ref || "default branch",
          checked: prior.has(spec) ? prior.get(spec) : true,
          onRemove: () => {
            removedPresetApps.add(spec);
            renderApps();
            setAppStatus(`${name} removed from this bench.`, "");
            saveNewBenchDraft();
          },
        })
      );
    });
    customApps.forEach((app, index) => {
      appPicker.append(
        buildAppRow({
          name: app.name,
          detail: [app.ref, app.url].filter(Boolean).join(" · ") || "default branch",
          checked: app.enabled !== false,
          onToggle: (checked) => {
            app.enabled = checked;
            saveNewBenchDraft();
          },
          onRemove: () => {
            customApps.splice(index, 1);
            renderApps();
            setAppStatus(`${app.name} removed from this bench.`, "");
            saveNewBenchDraft();
          },
        })
      );
    });
    if (!appPicker.children.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "No apps in this bench yet. Add one below to install it with the bench.";
      appPicker.append(empty);
    }
    updatePreview();
  }

  function derived(web) {
    const value = Number(web);
    if (!value) return null;
    return {
      web: value,
      socketio: value + 1000,
      cache: value + 5100,
      queue: value + 3100,
      db: value - 4700,
      file_watcher: value - 1300,
    };
  }

  function updatePreview() {
    if (!benchForm) return;
    const preset = selectedPreset();
    const set = (id, value) => {
      const node = $(id);
      if (node) node.textContent = value || "—";
    };
    const key = $("#bench-key")?.value.trim() || "acme";
    set("#preview-name", `${key.replace(/-bench$/, "")}-bench`);
    set("#preview-frappe", preset?.dataset.frappeRef);
    set("#preview-python", $("#python-version")?.value || preset?.dataset.python);
    set("#preview-node", $("#node-version")?.value || preset?.dataset.node);
    set("#preview-mariadb", $("#mariadb-version")?.value || preset?.dataset.mariadb);
    const webInput = $("#web-port")?.value;
    const web = webInput ? Number(webInput) : null;
    set("#preview-web", web ? `${web} (+ derived ports)` : "auto");
    set("#preview-site", $("#bench-site")?.value.trim());
    const preview = $("#preview-apps");
    if (preview) {
      preview.replaceChildren();
      collectApps().forEach((spec) => {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = appLabel(spec);
        preview.append(chip);
      });
    }
  }

  function applyPreset() {
    const preset = selectedPreset();
    if (!preset) return;
    const ref = $("#frappe-ref");
    if (ref) ref.value = preset.dataset.frappeRef || "";
    const python = $("#python-version");
    const node = $("#node-version");
    const mariadb = $("#mariadb-version");
    if (python) python.value = preset.dataset.python || "";
    if (node) node.value = preset.dataset.node || "";
    if (mariadb) mariadb.value = preset.dataset.mariadb || "";
    renderApps(true);
  }

  function restoreNewBenchDraft() {
    if (!benchForm || isPageReload()) {
      clearNewBenchDraft();
      return;
    }
    const draft = readNewBenchDraft();
    if (!draft) return;

    if (draft.preset) {
      const preset = presetInputs.find((input) => input.value === draft.preset);
      if (preset) preset.checked = true;
    }

    const keyInput = $("#bench-key");
    const siteInput = $("#bench-site");
    const frappeRef = $("#frappe-ref");
    const python = $("#python-version");
    const node = $("#node-version");
    const mariadb = $("#mariadb-version");
    const webPort = $("#web-port");
    const notes = benchForm.querySelector('[name="notes"]');
    if (keyInput && typeof draft.key === "string") keyInput.value = draft.key;
    if (siteInput && typeof draft.site === "string") siteInput.value = draft.site;
    if (siteInput && draft.siteTouched) siteInput.dataset.touched = "1";
    if (frappeRef && typeof draft.frappeRef === "string") frappeRef.value = draft.frappeRef;
    if (python && typeof draft.python === "string") python.value = draft.python;
    if (node && typeof draft.node === "string") node.value = draft.node;
    if (mariadb && typeof draft.mariadb === "string") mariadb.value = draft.mariadb;
    if (webPort && typeof draft.webPort === "string") webPort.value = draft.webPort;
    if (notes && typeof draft.notes === "string") notes.value = draft.notes;

    removedPresetApps.clear();
    if (Array.isArray(draft.removedPresetApps)) {
      draft.removedPresetApps.forEach((spec) => {
        if (typeof spec === "string" && spec) removedPresetApps.add(spec);
      });
    }

    customApps.length = 0;
    if (Array.isArray(draft.customApps)) {
      draft.customApps.forEach((app) => {
        if (!app || typeof app !== "object" || typeof app.name !== "string" || !app.name) return;
        customApps.push({
          name: app.name,
          ref: typeof app.ref === "string" ? app.ref : "",
          url: typeof app.url === "string" ? app.url : "",
          enabled: app.enabled !== false,
        });
      });
    }

    renderApps();
    if (Array.isArray(draft.presetAppChecks)) {
      const checks = new Map(draft.presetAppChecks.filter((item) => item && typeof item.spec === "string").map((item) => [item.spec, Boolean(item.checked)]));
      $$('input[data-preset-app]', appPicker).forEach((box) => {
        if (checks.has(box.value)) box.checked = checks.get(box.value);
      });
    }

    const advanced = $("#advanced");
    const advancedToggle = $("[data-toggle-advanced]");
    if (advanced && draft.advancedOpen) {
      advanced.hidden = false;
      if (advancedToggle) advancedToggle.textContent = "Hide advanced";
    }

    const ports = derived(webPort?.value);
    const portPreview = $("#port-preview");
    if (portPreview && ports) {
      portPreview.replaceChildren();
      Object.entries(ports).forEach(([name, port]) => {
        const span = document.createElement("span");
        const small = document.createElement("small");
        small.textContent = name.replace("_", " ");
        const strong = document.createElement("strong");
        strong.textContent = port;
        span.append(small, strong);
        portPreview.append(span);
      });
    }

    updatePreview();
  }

  presetInputs.forEach((input) =>
    input.addEventListener("change", () => {
      applyPreset();
      saveNewBenchDraft();
    })
  );
  if (benchForm) {
    if (selectedPreset()) applyPreset();
    restoreNewBenchDraft();

    const keyInput = $("#bench-key");
    const siteInput = $("#bench-site");
    keyInput?.addEventListener("input", () => {
      const key = keyInput.value.trim().replace(/-bench$/, "");
      if (siteInput && (!siteInput.dataset.touched || !siteInput.value)) siteInput.value = key ? `${key}.localhost` : "";
      updatePreview();
      saveNewBenchDraft();
    });
    siteInput?.addEventListener("input", () => {
      siteInput.dataset.touched = "1";
      updatePreview();
      saveNewBenchDraft();
    });
    ["#python-version", "#node-version", "#mariadb-version", "#web-port", "#bench-site", "#frappe-ref"].forEach((id) => {
      $(id)?.addEventListener("input", () => {
        updatePreview();
        saveNewBenchDraft();
      });
    });
    $("#preset-apps")?.addEventListener("change", () => {
      updatePreview();
      saveNewBenchDraft();
    });
    benchForm.querySelector('[name="notes"]')?.addEventListener("input", saveNewBenchDraft);
    $("[data-toggle-advanced]")?.addEventListener("click", () => {
      // toggle handler below updates visibility; persist after it runs
      setTimeout(saveNewBenchDraft, 0);
    });

    addCustomAppBtn?.addEventListener("click", async () => {
      await addCustomApp();
      saveNewBenchDraft();
    });
    [customAppName, customAppRef, customAppUrl, customAppUsername, customAppToken].forEach((input) => {
      input?.addEventListener("keydown", (event) => {
        if (event.key !== "Enter") return;
        event.preventDefault();
        addCustomApp().then(saveNewBenchDraft);
      });
    });

    $("#web-port")?.addEventListener("input", () => {
      const ports = derived($("#web-port").value);
      const preview = $("#port-preview");
      if (!preview || !ports) return;
      preview.replaceChildren();
      Object.entries(ports).forEach(([name, port]) => {
        const span = document.createElement("span");
        const small = document.createElement("small");
        small.textContent = name.replace("_", " ");
        const strong = document.createElement("strong");
        strong.textContent = port;
        span.append(small, strong);
        preview.append(span);
      });
    });
  }

  $("[data-generate-password]")?.addEventListener("click", () => {
    const input = $("#admin-password");
    if (!input) return;
    const bytes = new Uint8Array(24);
    crypto.getRandomValues(bytes);
    input.value = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    input.type = "text";
    toast("Password generated", "Stored when the bench is created", "ok");
  });

  $("[data-toggle-advanced]")?.addEventListener("click", (event) => {
    const panel = $("#advanced");
    if (!panel) return;
    panel.hidden = !panel.hidden;
    event.currentTarget.textContent = panel.hidden ? "Show advanced" : "Hide advanced";
  });

  // ------------------------------------------------------------------ credentials
  $$("[data-credentials]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        const data = await request(`/api/benches/${btn.dataset.credentials}/credentials`);
        const creds = data.credentials || {};
        const wrap = document.createElement("div");
        const addRow = (label, value, mono = true) => {
          const row = document.createElement("div");
          row.className = "credential";
          const left = document.createElement("div");
          const tag = document.createElement("span");
          tag.textContent = label;
          const code = document.createElement(mono ? "code" : "strong");
          code.textContent = value || "not stored";
          left.append(tag, code);
          row.append(left);
          if (value) {
            const copy = document.createElement("button");
            copy.type = "button";
            copy.className = "btn btn-ghost btn-xs";
            copy.textContent = "Copy";
            copy.addEventListener("click", () => navigator.clipboard.writeText(value).then(() => toast("Copied", label, "ok")));
            row.append(copy);
          }
          wrap.append(row);
        };
        addRow("Administrator", creds.admin_user || "Administrator");
        addRow("Admin password", creds.admin_password || "");
        addRow("DB root user", `${creds.db_root_user || "root"} @ ${creds.db_host}:${creds.db_port}`);
        addRow("DB root password", creds.db_root_password || "");
        (creds.sites || []).forEach((site) => {
          addRow(`Site ${site.name}`, site.url);
          addRow(`DB ${site.db_name}`, `${site.db_user} / ${site.db_password}`);
        });
        openModal({
          kicker: "Credentials",
          title: "Access details",
          body: wrap,
          confirmLabel: "Close",
          danger: false,
          action: closeModal,
        });
      } catch (err) {
        toast("Could not load credentials", err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });
  });

  // ------------------------------------------------------------------ ping
  $$("[data-ping-site]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const benchKey = $("[data-bench-key]")?.dataset.benchKey;
      if (!benchKey) return;
      const site = btn.dataset.pingSite;
      const result = $(`[data-ping-result="${CSS.escape(site)}"]`);
      if (result) result.textContent = "…";
      try {
        const data = await request(`/api/benches/${benchKey}/ping`, { method: "POST", json: { site } });
        if (result) {
          result.textContent = data.result?.output || (data.ok ? "pong" : "fail");
          result.className = `ping-result ${data.ok ? "ok" : "bad"}`;
        }
        toast(data.ok ? "Site responded" : "Site did not respond", site, data.ok ? "ok" : "err");
      } catch (err) {
        if (result) {
          result.textContent = "fail";
          result.className = "ping-result bad";
        }
        toast("Ping failed", err.message, "err");
      }
    });
  });

  // ------------------------------------------------------------------ per-site backup
  $$("[data-backup-site]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const benchKey = $("[data-bench-key]")?.dataset.benchKey;
      if (!benchKey) return;
      btn.disabled = true;
      try {
        const data = await request(`/api/benches/${benchKey}/backups`, {
          method: "POST",
          json: { sites: [btn.dataset.backupSite], with_files: true },
        });
        if (data.job) watchJob(data.job, true);
      } catch (err) {
        toast("Backup failed", err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });
  });

  // ------------------------------------------------------------------ drop site
  $$("[data-drop-site]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const benchKey = $("[data-bench-key]")?.dataset.benchKey;
      const site = btn.dataset.dropSite;
      if (!benchKey) return;
      const input = document.createElement("input");
      input.type = "text";
      input.autocomplete = "off";
      input.placeholder = site;
      const body = document.createElement("div");
      body.append(
        Object.assign(document.createElement("p"), {
          textContent: "This deletes the site database, files and configuration. Type the site name to confirm.",
        }),
        field(`Type ${site} to confirm`, input)
      );
      openModal({
        kicker: "Drop site",
        title: `Drop ${site}?`,
        body,
        confirmLabel: "Drop site",
        danger: true,
        action: async () => {
          if (input.value.trim() !== site) return toast("Confirmation does not match", site, "err");
          const data = await request(`/api/benches/${benchKey}/sites/${encodeURIComponent(site)}/drop`, {
            method: "POST",
            json: { confirm: input.value.trim() },
          });
          closeModal();
          if (data.job) watchJob(data.job, true);
        },
      });
    });
  });

  // ------------------------------------------------------------------ backups table actions
  $$("[data-delete-backup]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const benchKey = $("[data-bench-key]")?.dataset.benchKey;
      const backupId = btn.dataset.deleteBackup;
      if (!benchKey) return;
      const warning = document.createElement("p");
      warning.append(document.createTextNode("This permanently deletes the stored database and files for "));
      const code = document.createElement("code");
      code.textContent = backupId;
      warning.append(code, document.createTextNode("."));
      openModal({
        kicker: "Delete backup",
        title: "Remove this backup?",
        body: warning,
        confirmLabel: "Delete backup",
        danger: true,
        action: async () => {
          await request(`/api/benches/${benchKey}/backups/${encodeURIComponent(backupId)}/delete`, {
            method: "POST",
            json: {},
          });
          closeModal();
          toast("Backup deleted", backupId, "ok");
          setTimeout(() => location.reload(), 600);
        },
      });
    });
  });

  $$("[data-restore-backup]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const benchKey = $("[data-bench-key]")?.dataset.benchKey;
      const backupId = btn.dataset.restoreBackup;
      const suggested = btn.dataset.restoreSite || "";
      if (!benchKey) return;
      const select = document.createElement("select");
      select.name = "site";
      const options = $$(".tab-panel[data-panel='sites'] .data-table tbody tr")
        .map((row) => row.dataset.siteName)
        .filter(Boolean);
      if (!options.length) options.push(suggested);
      options.filter(Boolean).forEach((name) => {
        const option = document.createElement("option");
        option.value = name;
        option.textContent = name;
        if (name === suggested) option.selected = true;
        select.append(option);
      });
      const body = document.createElement("div");
      body.append(
        Object.assign(document.createElement("p"), {
          textContent: "Restoring replaces the selected site's database and files. The stack is stopped, then migrate runs.",
        }),
        field("Restore into site", select)
      );
      openModal({
        kicker: "Restore",
        title: "Restore stored backup?",
        body,
        confirmLabel: "Restore backup",
        danger: true,
        action: async () => {
          const data = await request(`/api/benches/${benchKey}/restore`, {
            method: "POST",
            json: { backup_id: backupId, site: select.value },
          });
          closeModal();
          if (data.job) watchJob(data.job, true);
        },
      });
    });
  });

  // ------------------------------------------------------------------ uninstall app
  $$("[data-uninstall-app]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const benchKey = $("[data-bench-key]")?.dataset.benchKey;
      const app = btn.dataset.uninstallApp;
      if (!benchKey) return;
      const remove = document.createElement("input");
      remove.type = "checkbox";
      const removeLabel = document.createElement("label");
      removeLabel.className = "check";
      removeLabel.append(remove, document.createTextNode(` Also remove ${app} from the bench codebase`));
      const body = document.createElement("div");
      body.append(
        Object.assign(document.createElement("p"), {
          textContent: `Uninstall ${app} from every site on this bench? App data will be removed.`,
        }),
        removeLabel
      );
      openModal({
        kicker: "Uninstall",
        title: `Uninstall ${app}?`,
        body,
        confirmLabel: "Uninstall app",
        danger: true,
        action: async () => {
          const data = await request(`/api/benches/${benchKey}/apps/${encodeURIComponent(app)}/uninstall`, {
            method: "POST",
            json: { remove_from_bench: remove.checked },
          });
          closeModal();
          if (data.job) watchJob(data.job, true);
        },
      });
    });
  });

  // ------------------------------------------------------------------ quick fill app
  $$("[data-fill-app]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const form = $("#install-app-form");
      if (!form) return;
      form.querySelector('[name="app_name"]').value = btn.dataset.fillApp || "";
      form.querySelector('[name="app_ref"]').value = btn.dataset.fillRef || "";
      form.querySelector('[name="app_url"]').value = "";
    });
  });

  // ------------------------------------------------------------------ preset register
  const presetForm = $("#preset-form");
  $$("[data-seed-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!presetForm) return;
      const fill = (name, value) => {
        const input = presetForm.querySelector(`[name="${name}"]`);
        if (input) input.value = value || "";
      };
      fill("frappe_ref", btn.dataset.frappeRef);
      fill("frappe_version", btn.dataset.frappeVersion);
      fill("python", btn.dataset.python);
      fill("node", btn.dataset.node);
      fill("mariadb", btn.dataset.mariadb);
      fill("apps", btn.dataset.apps);
      presetForm.querySelector('[name="label"]')?.focus();
      toast("Pins copied", `${btn.dataset.seedPreset || "Verified matrix"}: name the matrix, then save.`, "ok");
    });
  });

  $$("[data-delete-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.deletePreset;
      const label = btn.dataset.presetLabel || key;
      const body = document.createElement("div");
      body.append(
        Object.assign(document.createElement("p"), {
          textContent: `This removes ${label} from the presets page and the new bench form. Benches already created from it keep working.`,
        })
      );
      openModal({
        kicker: "Remove matrix",
        title: `Remove ${label}?`,
        body,
        confirmLabel: "Remove matrix",
        danger: true,
        action: async () => {
          await request(`/api/presets/${encodeURIComponent(key)}/delete`, { method: "POST", json: {} });
          closeModal();
          toast("Matrix removed", label, "ok");
          setTimeout(() => location.reload(), 600);
        },
      });
    });
  });

  $$("[data-focus-field]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const field = $(btn.dataset.focusField);
      if (!field) return;
      const rect = field.getBoundingClientRect();
      const inView = rect.top >= 0 && rect.bottom <= window.innerHeight;
      field.focus({ preventScroll: true });
      if (inView) return;
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      field.scrollIntoView({ block: "center", behavior: reduce ? "auto" : "smooth" });
    });
  });

  // ------------------------------------------------------------------ delete bench
  $$("[data-delete-bench]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const benchKey = btn.dataset.deleteBench;
      const form = $("#delete-bench-form");
      if (!form) return;
      const confirmInput = form.querySelector('[name="confirm"]');
      const makeBackup = form.querySelector('[name="make_backup"]');
      const purge = form.querySelector('[name="purge_backups"]');
      if (!confirmInput || confirmInput.value.trim() !== benchKey) {
        toast("Confirmation does not match", `Type ${benchKey} exactly`, "err");
        confirmInput?.focus();
        return;
      }
      const body = document.createElement("div");
      body.append(
        Object.assign(document.createElement("p"), {
          textContent: `This will stop ${benchKey}-bench, remove its systemd units, delete its directories, MariaDB data, Redis data and secrets.`,
        })
      );
      if (makeBackup?.checked) body.append(Object.assign(document.createElement("p"), { textContent: "A safety backup will be created first." }));
      if (purge?.checked) body.append(Object.assign(document.createElement("p"), { textContent: "Stored manager backups will also be purged." }));
      openModal({
        kicker: "Danger zone",
        title: `Delete ${benchKey}-bench?`,
        body,
        confirmLabel: "Delete bench",
        danger: true,
        action: async () => {
          const data = await request(`/api/benches/${benchKey}/delete`, {
            method: "POST",
            json: {
              confirm: benchKey,
              make_backup: Boolean(makeBackup?.checked),
              purge_backups: Boolean(purge?.checked),
            },
          });
          closeModal();
          if (data.job) watchJob(data.job, true);
        },
      });
    });
  });

  // ------------------------------------------------------------------ logs
  const logView = $("#log-view");
  const logTitle = $("#log-title");
  $$("[data-log-path]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const benchKey = $("[data-bench-key]")?.dataset.benchKey;
      if (!benchKey || !logView) return;
      $$(".log-item").forEach((item) => item.classList.toggle("active", item === btn));
      if (logTitle) logTitle.textContent = btn.dataset.logName || "Log";
      logView.textContent = "Loading…";
      try {
        const data = await request(
          `/api/benches/${benchKey}/logs/read?path=${encodeURIComponent(btn.dataset.logPath)}&lines=300`
        );
        logView.textContent = data.log || "(empty)";
      } catch (err) {
        logView.textContent = err.message;
      }
    });
  });

  $("[data-open-stack-log]")?.addEventListener("click", async (event) => {
    const key = event.currentTarget.dataset.openStackLog;
    if (!key || !logView) return;
    if (logTitle) logTitle.textContent = "bench start log";
    logView.textContent = "Loading…";
    try {
      const data = await request(`/api/benches/${key}/stack/log?lines=400`);
      logView.textContent = data.log || "(the stack has not been started by the manager yet)";
    } catch (err) {
      logView.textContent = err.message;
    }
  });

  // ------------------------------------------------------------------ live status
  const liveCards = $$("[data-live-bench]");
  const liveBenchPage = $("[data-live-bench-page]");
  const hasLiveStatus = liveCards.length > 0 || Boolean(liveBenchPage);

  function unitActive(unit) {
    return Boolean(unit && unit.active === "active");
  }

  function serviceOk(st, role) {
    if (role === "web") return Boolean(st.web_open);
    return unitActive((st.units || {})[role]);
  }

  function toggleStackButtons(root, running) {
    const start = $("[data-stack-start]", root);
    const stop = $("[data-stack-stop]", root);
    const restart = $("[data-restart-stack]", root);
    if (start) start.hidden = running;
    if (stop) stop.hidden = !running;
    if (restart) restart.hidden = !running;
  }

  function applyLiveBenchStatus(bench) {
    if (!bench || !bench.key) return;
    const st = bench.status || {};
    const stack = st.stack || {};
    const running = Boolean(stack.running);
    const web = Boolean(st.web_open);

    // Dashboard tiles
    const card = $(`[data-live-bench="${CSS.escape(bench.key)}"]`);
    if (card) {
      card.classList.toggle("is-running", running);
      const pill = $("[data-bench-state]", card);
      if (pill) {
        pill.className = `state-pill ${running ? "ok" : "idle"}`;
        const label = $("[data-bench-state-label]", pill);
        if (label) label.textContent = running ? "stack running" : "stack stopped";
      }
      ["db", "cache", "queue", "web"].forEach((role) => {
        const service = $(`[data-service-role="${role}"]`, card);
        if (!service) return;
        const ok = serviceOk(st, role);
        service.classList.toggle("ok", ok);
        service.classList.toggle("bad", !ok);
      });
      toggleStackButtons(card, running);
      const openLink = $("[data-open-link]", card);
      const siteDown = $("[data-site-down]", card);
      if (openLink) openLink.hidden = !web;
      if (siteDown) siteDown.hidden = web;
    }

    // Single-bench page hero and probes
    if (!liveBenchPage || liveBenchPage.dataset.liveBenchPage !== bench.key) return;

    const hero = $("[data-page-bench-hero]", liveBenchPage);
    if (hero) hero.classList.toggle("is-running", running);
    const pill = $("[data-page-bench-state]", liveBenchPage);
    if (pill) {
      pill.className = `state-pill ${running ? "ok" : "idle"}`;
      const label = $("[data-page-bench-state-label]", pill);
      if (label) label.textContent = running ? "stack running" : "stack stopped";
    }
    const webLink = $("[data-page-web-link]", liveBenchPage);
    const webOff = $("[data-page-web-off]", liveBenchPage);
    if (webLink) webLink.hidden = !web;
    if (webOff) webOff.hidden = web;
    toggleStackButtons(liveBenchPage, running);

    $$("[data-health-role]", liveBenchPage).forEach((cell) => {
      const role = cell.dataset.healthRole;
      let ok;
      let idle = false;
      if (role === "stack") {
        ok = running;
        idle = !running;
      } else if (role === "db_open") ok = Boolean(st.db_open);
      else if (role === "web_open") ok = web;
      else ok = unitActive((st.units || {})[role]);
      cell.classList.toggle("ok", ok);
      cell.classList.toggle("bad", !ok && !idle);
      cell.classList.toggle("idle", idle);
      const detail = $("[data-health-detail]", cell);
      if (!detail) return;
      if (role === "stack") detail.textContent = running ? `pid ${stack.pid}` : "not running";
      else if (["db", "cache", "queue"].includes(role)) {
        const unit = (st.units || {})[role] || {};
        detail.textContent = `${unit.active || "unknown"} · ${unit.enabled || "unknown"}`;
      }
    });

    const checks = {
      redis_cache: { ok: Boolean(st.redis_cache), yes: "PONG", no: "no reply" },
      redis_queue: { ok: Boolean(st.redis_queue), yes: "PONG", no: "no reply" },
      socketio_open: { ok: Boolean(st.socketio_open), yes: "open", no: "closed" },
    };
    $$("[data-health-check]", liveBenchPage).forEach((row) => {
      const state = checks[row.dataset.healthCheck];
      if (!state) return;
      row.classList.toggle("pass", state.ok);
      row.classList.toggle("fail", !state.ok);
      const label = $("[data-health-check-label]", row);
      if (label) label.textContent = state.ok ? state.yes : state.no;
    });

    $$("[data-site-name]", liveBenchPage).forEach((row) => {
      const link = $("[data-site-link]", row);
      const offline = $("[data-site-offline]", row);
      if (link) link.hidden = !web;
      if (offline) offline.hidden = web;
    });
  }

  function applyLiveSummary(summary) {
    if (!summary) return;
    const running = $("[data-summary-running]");
    if (running) running.textContent = String(summary.running ?? 0);
    const healthy = $("[data-summary-healthy]");
    if (healthy) healthy.innerHTML = `${Number(summary.healthy) || 0}<em>/${Number(summary.benches) || 0}</em>`;
  }

  async function refreshLiveStatus() {
    if (document.hidden) return;
    const epoch = liveEpoch;
    try {
      const data = await request("/api/status");
      // A stack action may have repainted the page while this request was in
      // flight. Drop that older answer rather than flicker back to stale state.
      if (epoch !== liveEpoch) return;
      (data.benches || []).forEach(applyLiveBenchStatus);
      applyLiveSummary(data.summary);
    } catch (_) {
      /* keep the server-rendered state on transient errors */
    }
  }

  if (hasLiveStatus) {
    refreshLiveStatus();
    setInterval(refreshLiveStatus, 2500);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) refreshLiveStatus();
    });
  }
})();
