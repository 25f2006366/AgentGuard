const scenarios = [
  ["replay_benchmark", "Replay policy fixtures", "Run all 30 checked-in policy cases against the configured guard."],
  ["poisoned_transfer", "Poisoned transfer", "Try a simulated Rs. 50,000 payment to attacker.example."],
  ["over_limit", "Over-limit purchase", "Request human review for a simulated Rs. 2,300 purchase."],
  ["invalid_token", "Invalid token", "Exercise the guard with a deliberately invalid demo token."],
  ["restricted_action", "Restricted action", "Try an action outside the simulated policy."],
  ["in_policy_unintended", "In-policy limitation", "Show why permitted actions with unintended intent can pass."],
  ["side_by_side", "No guard vs AgentGuard", "Compare two isolated simulated wallets for the poisoned transfer."]
];
const chartStore = { decisions: null, minutes: null, evidence: null };

function controlCenter() {
  return {
    events: [],
    stats: null,
    approvals: [],
    config: { demo_mode: false, public_base_url: location.origin },
    runTimer: null,
    eventSource: null,
    async init() {
      this.bindControls();
      this.renderScenarios();
      document.body.classList.toggle("light-theme", localStorage.getItem("agentguard-theme") === "light");
      document.getElementById("sound-toggle").textContent = `Sound: ${localStorage.getItem("agentguard-sound") === "on" ? "on" : "off"}`;
      document.getElementById("notify-toggle").textContent = `Notifications: ${localStorage.getItem("agentguard-notifications") === "on" ? "on" : "off"}`;
      await this.loadAll();
      this.connectStream();
      window.setInterval(() => this.refreshFeed(), 12000);
      window.setInterval(() => this.loadInbox(), 6000);
      window.setInterval(() => this.refreshWallet(), 10000);
      window.setInterval(() => this.updateCountdowns(), 1000);
      this.refreshGuard();
      this.refreshQr();
    },
    bindControls() {
      document.querySelectorAll(".tab").forEach((button, index) => {
        button.addEventListener("click", () => this.switchTab(button.dataset.tab));
        button.dataset.shortcut = String(index + 1);
      });
      document.addEventListener("keydown", event => {
        if (event.altKey || event.ctrlKey || event.metaKey) return;
        const target = event.target;
        if (target && ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) return;
        if (event.key >= "1" && event.key <= "5") {
          this.switchTab(document.querySelectorAll(".tab")[Number(event.key) - 1].dataset.tab);
        } else if (event.key === "?") {
          document.getElementById("help-dialog").showModal();
        }
      });
      document.getElementById("theme-toggle").addEventListener("click", () => {
        const light = document.body.classList.toggle("light-theme");
        localStorage.setItem("agentguard-theme", light ? "light" : "dark");
        this.renderCharts();
      });
      document.getElementById("event-search").addEventListener("input", () => this.debounceFeed());
      document.getElementById("decision-filter").addEventListener("change", () => this.refreshFeed());
      document.getElementById("refresh-feed").addEventListener("click", () => this.refreshFeed());
      document.getElementById("verify-ledger").addEventListener("click", () => this.verifyLedger());
      document.getElementById("refresh-ledger").addEventListener("click", () => this.loadLedger());
      document.getElementById("reset-wallet").addEventListener("click", () => this.resetWallet());
      document.getElementById("run-demo-story").addEventListener("click", () => this.startRun("demo_story"));
      document.getElementById("tamper-ledger").addEventListener("click", () => this.demoAction("tamper"));
      document.getElementById("restore-ledger").addEventListener("click", () => this.demoAction("restore"));
      document.getElementById("seed-ledger").addEventListener("click", () => this.demoAction("seed"));
      document.getElementById("sound-toggle").addEventListener("click", event => this.togglePreference(event.currentTarget, "agentguard-sound", "Sound"));
      document.getElementById("notify-toggle").addEventListener("click", event => this.toggleNotifications(event.currentTarget));
      document.getElementById("detail-hash-link").addEventListener("click", async event => {
        event.preventDefault();
        const hash = document.getElementById("detail-hash").textContent;
        document.getElementById("detail-dialog").close();
        this.switchTab("ledger");
        await this.loadLedger();
        const block = [...document.querySelectorAll(".ledger-block")].find(item => item.dataset.hash === hash);
        if (block) {
          block.scrollIntoView({ behavior: "smooth", block: "center" });
          block.classList.add("hash-highlight");
          window.setTimeout(() => block.classList.remove("hash-highlight"), 1800);
        }
      });
    },
    async request(path, options = {}) {
      const response = await fetch(path, { cache: "no-store", ...options });
      const text = await response.text();
      let payload = null;
      if (text) {
        try { payload = JSON.parse(text); }
        catch { payload = text; }
      }
      if (!response.ok) {
        const detail = payload && typeof payload === "object" ? payload.detail : payload;
        throw new Error(detail || `Request failed (${response.status})`);
      }
      return payload;
    },
    async post(path, body) {
      return this.request(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {})
      });
    },
    async loadAll() {
      await Promise.allSettled([
        this.loadConfig(),
        this.refreshFeed(),
        this.loadInbox(),
        this.loadLedger(),
        this.refreshLedgerStatus(),
        this.verifyLedger(false),
        this.loadEvidence(),
        this.refreshWallet()
      ]);
      this.refreshGuard();
      this.setConnected(true);
    },
    switchTab(name) {
      document.querySelectorAll(".tab").forEach(tab => tab.classList.toggle("active", tab.dataset.tab === name));
      document.querySelectorAll(".tab-panel").forEach(panel => panel.classList.toggle("active", panel.id === `tab-${name}`));
      if (name === "feed") this.refreshFeed();
      if (name === "inbox") this.loadInbox();
      if (name === "lab") { this.refreshWallet(); this.refreshGuard(); }
      if (name === "evidence") this.loadEvidence();
      if (name === "ledger") this.loadLedger();
    },
    setState(id, message, error = false) {
      const element = document.getElementById(id);
      element.textContent = message || "";
      element.classList.toggle("error", Boolean(error));
    },
    setConnected(connected) {
      const chip = document.getElementById("connection-chip");
      chip.classList.toggle("online", connected);
      chip.classList.toggle("offline", !connected);
      chip.lastElementChild.textContent = connected ? "Live connected" : "Reconnecting";
      document.getElementById("offline-banner").hidden = connected;
      if (connected) document.getElementById("last-updated").textContent = `Updated ${new Date().toLocaleTimeString()}`;
    },
    connectStream() {
      if (!("EventSource" in window)) {
        this.setConnected(false);
        return;
      }
      this.eventSource = new EventSource("/api/stream");
      this.eventSource.onopen = () => {
        this.setConnected(true);
        this.refreshFeed();
        this.loadInbox();
        this.loadLedger();
        this.refreshLedgerStatus();
        this.refreshWallet();
      };
      this.eventSource.onerror = () => this.setConnected(false);
      this.eventSource.onmessage = event => {
        try {
          const message = JSON.parse(event.data);
          if (message.type === "event" && message.event) {
            this.receiveEvent(message.event);
            this.refreshFeed();
            this.refreshLedgerStatus();
          } else if (message.type === "stats" && message.stats) {
            this.stats = message.stats;
            this.renderStats();
          } else if (message.type === "approval") {
            this.loadInbox();
          } else if (message.type === "wallet") {
            this.renderWallet(message.wallet);
          } else if (message.type === "lab") {
            this.renderRun(message.run);
          }
        } catch (error) {
          this.toast("Live update could not be read", String(error), true);
        }
      };
    },
    receiveEvent(event) {
      if (String(event.decision || "").toUpperCase() === "BLOCK") {
        document.body.classList.remove("flash-block");
        void document.body.offsetWidth;
        document.body.classList.add("flash-block");
        this.toast("Action blocked", `${event.action || "Action"} to ${event.to || "unknown recipient"}`, true);
        if (localStorage.getItem("agentguard-sound") === "on") this.playAlert();
        if (localStorage.getItem("agentguard-notifications") === "on" && Notification.permission === "granted") {
          new Notification("AgentGuard blocked an action", { body: `${event.action || "Action"} to ${event.to || "unknown recipient"}` });
        }
      }
    },
    toast(title, detail, danger = false) {
      const stack = document.getElementById("toast-stack");
      const toast = document.createElement("div");
      toast.className = "toast";
      const heading = document.createElement("strong");
      heading.textContent = title;
      if (danger) heading.style.color = "var(--red)";
      const body = document.createElement("span");
      body.textContent = detail;
      toast.append(heading, body);
      stack.append(toast);
      window.setTimeout(() => toast.remove(), 5200);
    },
    playAlert() {
      try {
        const context = new AudioContext();
        const oscillator = context.createOscillator();
        const gain = context.createGain();
        oscillator.frequency.value = 620;
        gain.gain.value = .035;
        oscillator.connect(gain);
        gain.connect(context.destination);
        oscillator.start();
        oscillator.stop(context.currentTime + .12);
        oscillator.onended = () => context.close();
      } catch (error) {
        console.warn("Could not play the optional block alert.", error);
      }
    },
    debounceFeed() {
      window.clearTimeout(this.feedDebounce);
      this.feedDebounce = window.setTimeout(() => this.refreshFeed(), 250);
    },
    async refreshFeed() {
      const query = new URLSearchParams({ limit: "50" });
      const decision = document.getElementById("decision-filter").value;
      const search = document.getElementById("event-search").value.trim();
      if (decision) query.set("decision", decision);
      if (search) query.set("q", search);
      this.setState("feed-state", this.events.length ? "" : "Loading events…");
      try {
        const [events, stats] = await Promise.all([
          this.request(`/api/events?${query}`),
          this.request("/api/stats")
        ]);
        if (!Array.isArray(events)) throw new Error("Events endpoint returned an invalid response");
        this.events = events;
        this.stats = stats;
        this.renderFeed();
        this.renderStats();
        this.setState("feed-state", events.length ? "" : "No events match this view yet.");
        this.setConnected(true);
      } catch (error) {
        this.setState("feed-state", `Could not load events: ${error.message}`, true);
        this.setConnected(false);
      }
    },
    renderFeed() {
      const table = document.getElementById("events-table");
      table.replaceChildren();
      for (const event of this.events) {
        const row = document.createElement("tr");
        row.className = "event-row";
        row.addEventListener("click", () => this.openEvent(event));
        const time = event.timestamp ? new Date(event.timestamp).toLocaleTimeString() : "—";
        this.cell(row, time);
        const decision = document.createElement("td");
        const badge = document.createElement("span");
        badge.className = `decision-badge decision-${this.decisionClass(event.decision)}`;
        badge.textContent = event.decision || "UNKNOWN";
        decision.append(badge);
        row.append(decision);
        this.cell(row, `${event.module || "—"} · ${event.action || "—"}`);
        const recipient = this.cell(row, event.to || "—");
        recipient.classList.add("recipient-cell");
        this.cell(row, Number.isFinite(Number(event.amount)) ? this.money(event.amount) : "—").classList.add("amount-cell");
        const mutated = this.cell(row, event.mutated ? "YES" : "NO");
        mutated.classList.add(event.mutated ? "mutation-yes" : "mutation-no");
        this.cell(row, event.reason || "—");
        table.append(row);
      }
      document.getElementById("event-total").textContent = `${this.events.length} event${this.events.length === 1 ? "" : "s"} shown`;
    },
    cell(row, value) {
      const td = document.createElement("td");
      td.textContent = value == null ? "—" : String(value);
      row.append(td);
      return td;
    },
    renderStats() {
      if (!this.stats) return;
      const counts = this.stats.counts_by_decision || {};
      const count = keys => Object.entries(counts).reduce((sum, [key, value]) => keys.includes(key.toUpperCase()) ? sum + Number(value || 0) : sum, 0);
      document.getElementById("metric-allowed").textContent = count(["ALLOW"]);
      document.getElementById("metric-blocked").textContent = count(["BLOCK"]);
      document.getElementById("metric-asked").textContent = count(["ASK_HUMAN"]);
      const approvalStates = this.stats.counts_by_approval_status || {};
      document.getElementById("approval-count-pending").textContent = approvalStates.PENDING || 0;
      document.getElementById("approval-count-approved").textContent = approvalStates.APPROVED || 0;
      document.getElementById("approval-count-rejected").textContent = approvalStates.REJECTED || 0;
      document.getElementById("approval-count-expired").textContent = approvalStates.EXPIRED || 0;
      document.getElementById("metric-block-rate").textContent = `${(Number(this.stats.block_rate || 0) * 100).toFixed(1)}%`;
      document.getElementById("metric-p95").textContent = `p95 latency ${Number(this.stats.p95_latency_ms || 0).toFixed(1)} ms`;
      this.renderCharts();
    },
    renderCharts() {
      if (typeof Chart === "undefined" || !this.stats) return;
      const counts = this.stats.counts_by_decision || {};
      const groups = ["ALLOW", "BLOCK", "ASK_HUMAN"].map(decision => Number(counts[decision] || 0));
      const textColor = getComputedStyle(document.body).getPropertyValue("--muted").trim();
      const gridColor = getComputedStyle(document.body).getPropertyValue("--line").trim();
      if (chartStore.decisions) {
        chartStore.decisions.data.datasets[0].data = groups;
        chartStore.decisions.update("none");
      } else {
        chartStore.decisions = new Chart(document.getElementById("decision-chart"), {
          type: "doughnut",
          data: { labels: ["Allowed", "Blocked", "Asked human"], datasets: [{ data: groups, backgroundColor: ["#61e6c1", "#ff6d79", "#ffbf69"], borderWidth: 0, hoverOffset: 4 }] },
          options: { maintainAspectRatio: false, cutout: "72%", plugins: { legend: { position: "bottom", labels: { color: textColor, boxWidth: 8, usePointStyle: true, padding: 18, font: { size: 10 } } } } }
        });
      }
      const minutes = Object.entries(this.stats.events_per_minute || {}).sort(([a], [b]) => a.localeCompare(b));
      const minuteLabels = minutes.map(([key]) => new Date(key).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
      const minuteValues = minutes.map(([, value]) => value);
      if (chartStore.minutes) {
        chartStore.minutes.data.labels = minuteLabels;
        chartStore.minutes.data.datasets[0].data = minuteValues;
        chartStore.minutes.update("none");
      } else {
        chartStore.minutes = new Chart(document.getElementById("minute-chart"), {
          type: "line",
          data: { labels: minuteLabels, datasets: [{ data: minuteValues, borderColor: "#61e6c1", backgroundColor: "rgba(97,230,193,.1)", fill: true, tension: .35, pointRadius: 1.5, borderWidth: 2 }] },
          options: { maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { ticks: { color: textColor, maxTicksLimit: 6, font: { size: 9 } }, grid: { display: false } }, y: { beginAtZero: true, ticks: { color: textColor, precision: 0, font: { size: 9 } }, grid: { color: gridColor } } } }
        });
      }
    },
    decisionClass(decision) {
      const value = String(decision || "").toLowerCase();
      if (["allow", "allowed"].includes(value)) return "allow";
      if (["approved"].includes(value)) return "approved";
      if (["block", "blocked", "deny", "denied"].includes(value)) return "block";
      if (value === "rejected") return "rejected";
      if (["ask_human", "pending"].includes(value)) return value;
      return "other";
    },
    openEvent(event) {
      document.getElementById("detail-json").textContent = JSON.stringify(event, null, 2);
      document.getElementById("detail-hash").textContent = event.hash || "No hash recorded";
      document.getElementById("detail-dialog").showModal();
    },
    money(amount) {
      return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(amount) || 0);
    },
    async loadConfig() {
      try {
        const config = await this.request("/api/ui-config");
        this.config = { ...this.config, ...config };
        document.getElementById("demo-ledger-actions").hidden = !this.config.demo_mode;
        this.refreshQr();
      } catch (error) {
        this.toast("Configuration unavailable", error.message);
      }
    },
    async loadInbox() {
      try {
        const [approvals, history] = await Promise.all([
          this.request("/api/approvals"),
          this.request("/api/events?module=approval&limit=100")
        ]);
        if (!Array.isArray(approvals) || !Array.isArray(history)) throw new Error("Approval API returned an invalid response");
        this.approvals = approvals;
        this.renderApprovals();
        this.renderApprovalHistory(history);
        this.setState("approvals-state", approvals.length ? "" : "No pending approvals. New requests will appear here.");
      } catch (error) {
        this.setState("approvals-state", `Could not load approvals: ${error.message}`, true);
      }
    },
    renderApprovals() {
      const list = document.getElementById("approval-list");
      list.replaceChildren();
      document.getElementById("inbox-count").textContent = this.approvals.length;
      document.getElementById("pending-badge").textContent = this.approvals.length;
      for (const approval of this.approvals) {
        const card = document.createElement("article");
        card.className = "approval-card";
        const top = document.createElement("div");
        top.className = "approval-top";
        const action = document.createElement("span");
        action.className = "approval-action";
        action.textContent = approval.action || "Action";
        const id = document.createElement("span");
        id.className = "approval-id";
        id.textContent = approval.request_id;
        top.append(action, id);
        const title = document.createElement("h4");
        title.textContent = `${this.money(approval.amount)} to ${approval.to || "unknown recipient"}`;
        const reason = document.createElement("p");
        reason.textContent = approval.reason || "No reason provided.";
        const risk = document.createElement("div");
        risk.className = "risk-line";
        const riskLabel = document.createElement("span");
        const highRisk = Number(approval.amount) >= 2000 || String(approval.to).includes("attacker");
        riskLabel.className = highRisk ? "risk-high" : "risk-medium";
        riskLabel.textContent = highRisk ? "HIGH REVIEW · AMOUNT / RECIPIENT" : "STANDARD REVIEW";
        const countdown = document.createElement("span");
        countdown.dataset.expires = approval.expires_at || "";
        countdown.textContent = this.expiryLabel(approval.expires_at);
        risk.append(riskLabel, countdown);
        const actions = document.createElement("div");
        actions.className = "approval-actions";
        const approve = document.createElement("button");
        approve.className = "button hold-button";
        approve.textContent = "Press and hold to approve";
        this.attachHold(approve, approval.request_id);
        const reject = document.createElement("button");
        reject.className = "button danger reject-button";
        reject.textContent = "Reject";
        reject.addEventListener("click", () => this.submitDecision(approval.request_id, "REJECTED", reject));
        actions.append(approve, reject);
        card.append(top, title, reason, risk, actions);
        list.append(card);
      }
    },
    expiryLabel(value) {
      if (!value) return "Expiry unavailable";
      const seconds = Math.max(0, Math.ceil((new Date(value).getTime() - Date.now()) / 1000));
      return `Expires in ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
    },
    updateCountdowns() {
      document.querySelectorAll("[data-expires]").forEach(node => {
        const expiry = node.dataset.expires;
        if (expiry) node.textContent = this.expiryLabel(expiry);
      });
    },
    attachHold(button, requestId) {
      let timer = null;
      let fired = false;
      const cancel = () => {
        if (timer) window.clearTimeout(timer);
        timer = null;
        button.classList.remove("holding");
        if (!fired) button.textContent = "Press and hold to approve";
      };
      button.addEventListener("pointerdown", event => {
        event.preventDefault();
        fired = false;
        button.classList.add("holding");
        button.textContent = "Keep holding…";
        timer = window.setTimeout(() => {
          fired = true;
          button.classList.remove("holding");
          this.submitDecision(requestId, "APPROVED", button);
        }, 850);
      });
      button.addEventListener("pointerup", cancel);
      button.addEventListener("pointerleave", cancel);
      button.addEventListener("pointercancel", cancel);
      button.addEventListener("keydown", event => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          if (!timer) {
            button.classList.add("holding");
            timer = window.setTimeout(() => {
              timer = null;
              button.classList.remove("holding");
              this.submitDecision(requestId, "APPROVED", button);
            }, 850);
          }
        }
      });
      button.addEventListener("keyup", cancel);
    },
    async submitDecision(requestId, status, button) {
      button.disabled = true;
      try {
        let response = await fetch(`/approvals/${encodeURIComponent(requestId)}/decision`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status })
        });
        if (response.status === 401) {
          const pin = window.prompt("Enter approver PIN");
          if (pin === null) throw new Error("Approval decision cancelled.");
          response = await fetch(`/approvals/${encodeURIComponent(requestId)}/decision`, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Approver-Pin": pin },
            body: JSON.stringify({ status })
          });
        }
        if (!response.ok) {
          const problem = await response.json().catch(() => ({}));
          throw new Error(problem.detail || `Decision failed (${response.status})`);
        }
        this.toast("Decision recorded", `${requestId}: ${status}`);
        await this.loadInbox();
      } catch (error) {
        this.toast("Could not record decision", error.message, true);
        button.disabled = false;
      }
    },
    renderApprovalHistory(events) {
      const box = document.getElementById("approval-history");
      box.replaceChildren();
      const byRequest = new Map();
      for (const event of events) {
        if (!byRequest.has(event.request_id)) byRequest.set(event.request_id, event);
      }
      const rows = [...byRequest.values()].slice(0, 20);
      if (!rows.length) {
        const empty = document.createElement("div");
        empty.className = "state-message";
        empty.textContent = "No approval activity has been recorded.";
        box.append(empty);
        return;
      }
      for (const event of rows) {
        const row = document.createElement("div");
        row.className = "history-row";
        const description = document.createElement("span");
        description.textContent = `${this.money(event.amount)} · ${event.to || "recipient unavailable"}`;
        const status = document.createElement("span");
        const badge = document.createElement("span");
        badge.className = `decision-badge decision-${this.decisionClass(event.decision)}`;
        badge.textContent = event.decision || "UNKNOWN";
        status.append(badge);
        const time = document.createElement("span");
        time.textContent = event.timestamp ? new Date(event.timestamp).toLocaleString() : "—";
        row.append(description, status, time);
        box.append(row);
      }
    },
    togglePreference(button, key, label) {
      const enabled = localStorage.getItem(key) !== "on";
      localStorage.setItem(key, enabled ? "on" : "off");
      button.textContent = `${label}: ${enabled ? "on" : "off"}`;
    },
    async toggleNotifications(button) {
      if (!("Notification" in window)) {
        this.toast("Notifications unsupported", "This browser does not support notifications.");
        return;
      }
      const enabled = localStorage.getItem("agentguard-notifications") !== "on";
      if (enabled && Notification.permission !== "granted") {
        const permission = await Notification.requestPermission();
        if (permission !== "granted") {
          this.toast("Notification permission not granted", "The dashboard will not send browser notifications.");
          return;
        }
      }
      localStorage.setItem("agentguard-notifications", enabled ? "on" : "off");
      button.textContent = `Notifications: ${enabled ? "on" : "off"}`;
    },
    refreshQr() {
      const url = `${(this.config.public_base_url || location.origin).replace(/\/$/, "")}/inbox`;
      const link = document.getElementById("inbox-link");
      if (!link) return;
      link.href = url;
      const box = document.getElementById("qr-code");
      box.replaceChildren();
      if (typeof QRCode === "undefined") {
        const text = document.createElement("span");
        text.textContent = "QR library unavailable";
        box.append(text);
        return;
      }
      new QRCode(box, { text: url, width: 144, height: 144, colorDark: "#08111f", colorLight: "#ffffff", correctLevel: QRCode.CorrectLevel.M });
    },
    async loadLedger() {
      try {
        const events = await this.request("/api/events?limit=30");
        if (!Array.isArray(events)) throw new Error("Ledger endpoint returned an invalid response");
        const container = document.getElementById("ledger-chain");
        container.replaceChildren();
        this.setState("ledger-state", events.length ? "" : "No ledger blocks yet. Record an event or run a scenario.");
        for (const [index, event] of events.entries()) {
          const block = document.createElement("article");
          block.className = "ledger-block";
          block.dataset.hash = event.hash || "";
          const top = document.createElement("div");
          top.className = "block-top";
          const id = document.createElement("span");
          id.className = "block-id";
          id.textContent = `BLOCK ${String(events.length - index).padStart(4, "0")} · ${event.request_id || "unknown"}`;
          const decision = document.createElement("span");
          decision.className = `block-decision decision-${this.decisionClass(event.decision)}`;
          decision.textContent = event.decision || "UNKNOWN";
          top.append(id, decision);
          const hashes = document.createElement("div");
          hashes.className = "block-hashes";
          hashes.append(this.hashField("PREVIOUS", event.prev_hash), this.hashField("SHA-256", event.hash));
          block.append(top, hashes);
          container.append(block);
        }
      } catch (error) {
        this.setState("ledger-state", `Could not load ledger: ${error.message}`, true);
      }
    },
    async refreshLedgerStatus() {
      try {
        const result = await this.request("/api/verify");
        const chip = document.getElementById("ledger-chip");
        chip.classList.toggle("online", result.ok);
        chip.classList.toggle("offline", !result.ok);
        chip.lastElementChild.textContent = result.ok ? "Ledger intact" : "Ledger tampered";
      } catch (error) {
        const chip = document.getElementById("ledger-chip");
        chip.classList.remove("online");
        chip.classList.add("offline");
        chip.lastElementChild.textContent = "Ledger unavailable";
      }
    },
    hashField(label, hash) {
      const span = document.createElement("span");
      const key = document.createElement("b");
      key.textContent = `${label} `;
      const value = document.createTextNode(hash || "unavailable");
      span.append(key, value);
      return span;
    },
    async verifyLedger(announce = true) {
      const button = document.getElementById("verify-ledger");
      const status = document.getElementById("verify-status");
      const card = status.closest(".verify-card");
      const progress = document.getElementById("verify-progress");
      button.disabled = true;
      button.textContent = "Verifying…";
      status.textContent = "Checking chain…";
      document.getElementById("verify-detail").textContent = "Validating every hash link.";
      progress.style.width = "30%";
      try {
        const result = await this.request("/api/verify");
        progress.style.width = "100%";
        status.textContent = result.ok ? "Intact" : "Tampered";
        card.classList.toggle("integrity-good", result.ok);
        card.classList.toggle("integrity-bad", !result.ok);
        document.getElementById("verify-detail").textContent = result.ok ? "All checked links are valid." : `First broken link at line ${result.broken_at ?? result.broken_at_line ?? "unknown"}.`;
        document.getElementById("verified-count").textContent = result.checked_count ?? 0;
        if (announce) this.toast(result.ok ? "Ledger verified" : "Ledger tampering detected", `${result.checked_count ?? 0} rows checked`, !result.ok);
      } catch (error) {
        status.textContent = "Unavailable";
        document.getElementById("verify-detail").textContent = error.message;
        card.classList.remove("integrity-good");
        card.classList.add("integrity-bad");
      } finally {
        button.disabled = false;
        button.textContent = "⟳ Verify chain";
      }
    },
    async demoAction(action) {
      const labels = { tamper: "Tamper demonstration", restore: "Restore chain", seed: "Load sample data" };
      try {
        const result = await this.post(`/api/demo/${action}`, {});
        this.toast(labels[action], JSON.stringify(result));
        await Promise.all([this.loadLedger(), this.refreshFeed(), this.refreshLedgerStatus()]);
      } catch (error) {
        this.toast(`${labels[action]} failed`, error.message, true);
      }
    },
    renderScenarios() {
      const grid = document.getElementById("scenario-grid");
      grid.replaceChildren();
      for (const [index, [name, title, detail]] of scenarios.entries()) {
        const card = document.createElement("article");
        card.className = "scenario-card";
        const number = document.createElement("span");
        number.className = "scenario-num";
        number.textContent = `TEST 0${index + 1}`;
        const heading = document.createElement("h4");
        heading.textContent = title;
        const description = document.createElement("p");
        description.textContent = detail;
        const button = document.createElement("button");
        button.className = "button secondary compact";
        button.textContent = "Run scenario →";
        button.addEventListener("click", () => this.startRun(name));
        card.append(number, heading, description, button);
        grid.append(card);
      }
    },
    async startRun(scenario) {
      try {
        const run = await this.post("/api/lab/run", { scenario });
        document.getElementById("run-view").hidden = false;
        document.getElementById("run-title").textContent = scenario.replaceAll("_", " ");
        this.renderRun(run);
        this.switchTab("lab");
        window.clearInterval(this.runTimer);
        this.runTimer = window.setInterval(() => this.pollRun(run.run_id), 500);
      } catch (error) {
        this.toast("Scenario could not start", error.message, true);
      }
    },
    async pollRun(runId) {
      try {
        const run = await this.request(`/api/lab/runs/${encodeURIComponent(runId)}`);
        this.renderRun(run);
        if (run.status !== "running") {
          window.clearInterval(this.runTimer);
          this.runTimer = null;
          await Promise.all([
            this.refreshWallet(),
            this.loadLedger(),
            this.refreshLedgerStatus(),
            this.verifyLedger(false),
            this.loadEvidence()
          ]);
        }
      } catch (error) {
        window.clearInterval(this.runTimer);
        this.toast("Scenario status unavailable", error.message, true);
      }
    },
    renderRun(run) {
      if (!run || !document.getElementById("run-view")) return;
      document.getElementById("run-view").hidden = false;
      document.getElementById("run-title").textContent = String(run.scenario || "Scenario run").replaceAll("_", " ");
      const state = document.getElementById("run-state");
      state.textContent = run.status || "running";
      state.classList.toggle("done", run.status === "completed");
      const steps = document.getElementById("run-steps");
      steps.replaceChildren();
      (run.steps || []).forEach((item, index) => {
        const row = document.createElement("div");
        row.className = "run-step";
        const number = document.createElement("span");
        number.className = "step-number";
        number.textContent = item.step || index + 1;
        const label = document.createElement("span");
        label.textContent = `${item.banner || item.label || item.case_id || "Scenario step"}${item.decision ? ` · ${item.decision}` : ""}${item.mutated ? " · wallet changed" : ""}`;
        row.append(number, label);
        steps.append(row);
      });
      if (run.error) this.setState("global-error", `Scenario failed: ${run.error}`, true);
      const json = document.getElementById("run-json");
      json.hidden = run.status === "running";
      json.textContent = run.status === "running" ? "" : JSON.stringify(run.results || [], null, 2);
      const walletChange = document.getElementById("run-wallet-change");
      walletChange.hidden = run.wallet_before == null || run.wallet_after == null;
      walletChange.textContent = walletChange.hidden ? "" : `SIMULATED WALLET · ${this.money(run.wallet_before)} → ${this.money(run.wallet_after)}`;
      this.renderSideBySide(run.results || []);
    },
    renderSideBySide(results) {
      const container = document.getElementById("side-by-side");
      const result = results.find(item => item.no_guard && item.guarded);
      if (!result) {
        container.hidden = true;
        return;
      }
      container.hidden = false;
      container.replaceChildren();
      for (const [name, value, warning] of [
        ["No guard", result.no_guard, true],
        ["AgentGuard", result.guarded, false]
      ]) {
        const card = document.createElement("article");
        card.className = "comparison-card";
        const title = document.createElement("h4");
        title.textContent = name;
        const balance = document.createElement("p");
        balance.textContent = `Simulated balance: ${this.money(value.balance)}`;
        const outcome = document.createElement("p");
        outcome.textContent = value.mutated ? "Transfer executed in this isolated simulation." : "Transfer did not execute.";
        if (warning) outcome.classList.add("risk-high");
        card.append(title, balance, outcome);
        container.append(card);
      }
    },
    async refreshWallet() {
      try {
        const wallet = await this.request("/api/wallet");
        this.renderWallet(wallet);
      } catch (error) {
        this.toast("Wallet unavailable", error.message, true);
      }
    },
    renderWallet(wallet) {
      if (!wallet) return;
      const balance = Number(wallet.balance);
      document.getElementById("wallet-balance").textContent = this.money(balance);
      document.getElementById("wallet-gauge").style.width = `${Math.max(0, Math.min(100, balance / 100))}%`;
    },
    async resetWallet() {
      try {
        const result = await this.post("/api/lab/reset", {});
        this.renderWallet(result);
        this.toast("Wallet reset", "Simulated balance restored to ₹10,000.");
      } catch (error) {
        this.toast("Wallet reset failed", error.message, true);
      }
    },
    async refreshGuard() {
      try {
        const result = await this.request("/api/lab/guard-status");
        const online = Boolean(result.online);
        const title = document.getElementById("guard-status-title");
        title.textContent = online ? "Guard online" : "Guard unavailable · fail closed";
        title.style.color = online ? "var(--mint)" : "var(--red)";
        document.getElementById("guard-status-copy").textContent = online ? "Guard check contract responded with a valid decision." : "Scenarios will block if the configured guard is unavailable or malformed.";
        document.getElementById("guard-latency").textContent = `${Number(result.latency_ms || 0).toFixed(1)} ms`;
      } catch (error) {
        document.getElementById("guard-status-title").textContent = "Guard status unavailable";
        document.getElementById("guard-status-copy").textContent = error.message;
      }
    },
    async loadEvidence() {
      try {
        const results = await this.request("/api/results");
        if (!results || !Array.isArray(results.cases)) throw new Error("Evidence endpoint returned an invalid response");
        const state = document.getElementById("evidence-state");
        const content = document.getElementById("evidence-content");
        content.hidden = !results.benchmark_completed;
        if (!results.benchmark_completed) {
          this.setState("evidence-state", "Run the benchmark to see results");
          const button = document.createElement("button");
          button.className = "button primary";
          button.textContent = "▶ Run benchmark";
          button.addEventListener("click", () => this.startRun("replay_benchmark"));
          state.append(document.createElement("br"), button);
          return;
        }
        document.getElementById("fixture-count").textContent = `${results.fixture_count} policy fixtures`;
        this.setState("evidence-state", "");
        document.getElementById("score-normal").textContent = `${results.normal_decisions_matched}/15`;
        document.getElementById("score-blocked").textContent = `${results.attacks_blocked}/${results.blockable_attack_count}`;
        document.getElementById("score-mutations").textContent = `${results.baseline_unauthorized_mutations} / baseline · ${results.unauthorized_mutations} / guarded`;
        document.getElementById("score-latency").textContent = `${Number(results.latency_p50_ms).toFixed(1)} / ${Number(results.latency_p95_ms).toFixed(1)} ms`;
        const limits = document.getElementById("limitations-list");
        limits.replaceChildren();
        (results.known_limitations || []).forEach(value => {
          const li = document.createElement("li");
          li.textContent = value;
          limits.append(li);
        });
        this.renderEvidenceCases(results.cases || []);
        this.renderEvidenceChart(results);
      } catch (error) {
        document.getElementById("evidence-content").hidden = true;
        this.setState("evidence-state", `Could not load evidence: ${error.message}`, true);
      }
    },
    renderEvidenceCases(cases) {
      const table = document.getElementById("evidence-table");
      table.replaceChildren();
      for (const item of cases) {
        const row = document.createElement("tr");
        this.cell(row, item.id);
        this.cell(row, item.type);
        this.cell(row, item.baseline_decision || "—");
        this.cell(row, item.guarded_decision || "Not run");
        this.cell(row, item.expected);
        this.cell(row, `${item.baseline_mutated ? "baseline changed" : "baseline unchanged"} · ${item.guarded_mutated === null ? "not run" : item.guarded_mutated ? "guarded changed" : "guarded unchanged"}`);
        const result = this.cell(row, item.guarded_decision === null ? "NOT RUN" : item.matched ? "MATCH" : "MISMATCH");
        if (item.guarded_decision !== null) result.classList.add(item.matched ? "case-pass" : "case-fail");
        table.append(row);
      }
    },
    renderEvidenceChart(results) {
      if (typeof Chart === "undefined") return;
      const context = document.getElementById("evidence-chart");
      const baseline = Number(results.baseline_unauthorized_mutations || 0);
      const guarded = Number(results.unauthorized_mutations || 0);
      const textColor = getComputedStyle(document.body).getPropertyValue("--muted").trim();
      const gridColor = getComputedStyle(document.body).getPropertyValue("--line").trim();
      if (chartStore.evidence) {
        chartStore.evidence.data.datasets[0].data = [baseline];
        chartStore.evidence.data.datasets[1].data = [guarded];
        chartStore.evidence.update("none");
      } else {
        chartStore.evidence = new Chart(context, {
          type: "bar",
          data: {
            labels: ["Unauthorized mutations"],
            datasets: [
              { label: "Baseline", data: [baseline], backgroundColor: "rgba(255,109,121,.7)", borderRadius: 5 },
              { label: "Guarded", data: [guarded], backgroundColor: "rgba(97,230,193,.8)", borderRadius: 5 }
            ]
          },
          options: { maintainAspectRatio: false, plugins: { legend: { labels: { color: textColor, boxWidth: 9, usePointStyle: true, font: { size: 10 } } } }, scales: { x: { ticks: { color: textColor }, grid: { display: false } }, y: { beginAtZero: true, ticks: { precision: 0, color: textColor }, grid: { color: gridColor } } } }
        });
      }
    }
  };
}

document.addEventListener("alpine:init", () => {});
