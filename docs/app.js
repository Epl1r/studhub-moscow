const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) {
  tg.ready();
  tg.expand();
}

const KIND_LABELS = {
  internship: "Стажировка",
  practice: "Практика",
  event: "Мероприятие",
};

const state = {
  kind: "all",
  track: "all",
  city: "all",
  q: "",
  allItems: [],
  saved: new Set(JSON.parse(localStorage.getItem("studhub_saved") || "[]")),
};

function syncCloudFavorites() {
  if (tg && tg.CloudStorage) {
    tg.CloudStorage.getItem("studhub_saved", (err, value) => {
      if (!err && value) {
        try {
          const parsed = JSON.parse(value);
          if (Array.isArray(parsed)) {
            parsed.forEach((fp) => state.saved.add(fp));
            localStorage.setItem("studhub_saved", JSON.stringify(Array.from(state.saved)));
            renderCards();
          }
        } catch (_) {}
      }
    });
  }
}

function saveFavorites() {
  const arr = Array.from(state.saved);
  localStorage.setItem("studhub_saved", JSON.stringify(arr));
  if (tg && tg.CloudStorage) {
    try {
      tg.CloudStorage.setItem("studhub_saved", JSON.stringify(arr.slice(0, 80)));
    } catch (_) {}
  }
}

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function formatUpdated(iso) {
  if (!iso) return "Ожидает первый сбор";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Обновлено";
  return `Обновлено ${d.toLocaleDateString("ru-RU", { day: "2-digit", month: "short" })}, ${d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })}`;
}

async function loadFeed() {
  const container = document.getElementById("cardsContainer");
  try {
    const res = await fetch(`./data/items.json?v=${Date.now()}`);
    const data = await res.json();
    state.allItems = data.items || [];

    const stats = data.stats || {};
    document.getElementById("statInternships").textContent = stats.internship ?? 0;
    document.getElementById("statPractices").textContent = stats.practice ?? 0;
    document.getElementById("statEvents").textContent = stats.event ?? 0;
    document.getElementById("updatedBadge").textContent = formatUpdated(data.updated_at);

    renderCards();
  } catch (_) {
    container.replaceChildren(
      el("div", "empty-state", "Не удалось загрузить базу docs/data/items.json. Запусти GitHub Actions workflow для первого сбора.")
    );
  }
}

function filterItems() {
  const q = state.q.trim().toLowerCase();
  return state.allItems.filter((it) => {
    if (state.kind === "saved") {
      if (!state.saved.has(it.fingerprint)) return false;
    } else if (state.kind !== "all" && it.kind !== state.kind) {
      return false;
    }

    if (state.track !== "all" && !(it.tracks || []).includes(state.track)) {
      return false;
    }

    if (state.city !== "all" && !(it.city || "").includes(state.city)) {
      return false;
    }

    if (q) {
      const hay = `${it.title || ""} ${it.summary || ""} ${it.organization || ""} ${(it.tags || []).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function renderCards() {
  const container = document.getElementById("cardsContainer");
  const list = filterItems();

  if (!list.length) {
    const msg = state.allItems.length
      ? "Ничего не найдено по текущим фильтрам. Попробуй сбросить фильтр."
      : "База пока пуста. Перейди в GitHub -> Actions -> Collect Student Opportunities и нажми Run workflow.";
    container.replaceChildren(el("div", "empty-state", msg));
    return;
  }

  const nodes = list.map((it) => {
    const isSaved = state.saved.has(it.fingerprint);
    const card = el("article", "card");

    const top = el("div", "card-top");
    top.appendChild(el("span", `badge badge-${it.kind}`, KIND_LABELS[it.kind] || it.kind));

    const favBtn = el("button", `fav-btn ${isSaved ? "saved" : ""}`, isSaved ? "★" : "☆");
    favBtn.addEventListener("click", () => {
      if (state.saved.has(it.fingerprint)) state.saved.delete(it.fingerprint);
      else state.saved.add(it.fingerprint);
      saveFavorites();
      if (tg && tg.HapticFeedback) tg.HapticFeedback.impactOccurred("light");
      renderCards();
    });
    top.appendChild(favBtn);
    card.appendChild(top);

    card.appendChild(el("div", "card-title", it.title));
    if (it.organization) card.appendChild(el("div", "card-org", it.organization));
    card.appendChild(el("div", "card-summary", it.summary));

    const meta = el("div", "meta-row");
    meta.appendChild(el("span", "meta-pill", `${it.city} · ${it.format}`));
    if (it.deadline) meta.appendChild(el("span", "meta-pill deadline", `Дедлайн: ${it.deadline}`));
    if (it.compensation) meta.appendChild(el("span", "meta-pill money", it.compensation));
    (it.tracks || []).forEach((t) => meta.appendChild(el("span", "meta-pill", t)));
    card.appendChild(meta);

    const footer = el("div", "card-footer");
    footer.appendChild(el("span", "source-label", it.source_name));
    const link = el("a", "open-link", "Открыть");
    link.href = it.source_url;
    link.target = "_blank";
    link.rel = "noopener";
    footer.appendChild(link);
    card.appendChild(footer);

    return card;
  });

  container.replaceChildren(...nodes);
}

function bindChipGroup(containerId, key, attr) {
  const root = document.getElementById(containerId);
  root.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      root.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      state[key] = chip.dataset[attr];
      renderCards();
    });
  });
}

bindChipGroup("kindTabs", "kind", "kind");
bindChipGroup("trackTabs", "track", "track");
bindChipGroup("cityTabs", "city", "city");

document.getElementById("searchInput").addEventListener("input", (e) => {
  state.q = e.target.value;
  renderCards();
});

syncCloudFavorites();
loadFeed();
