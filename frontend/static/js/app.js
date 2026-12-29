(() => {
  "use strict";
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const state = { view: "home", category: "all", query: "", sort: "newest", items: [], playlists: [], timer: null, audioQueue: [], audioIndex: -1, shuffle: false, repeat: false };
  const names = { video: "Movies & videos", audio: "Music", documents: "Documents", images: "Photos", archives: "Archives", all: "All files", favorites: "Favorites", recent: "Recently played", playlists: "Playlists" };
  const categoryIcons = { video: "▶", audio: "♫", documents: "▤", images: "▧", archives: "▣" };
  const remoteExtensions = {
    video: [".mp4", ".mkv", ".avi", ".mov", ".webm"],
    audio: [".mp3", ".wav", ".aac", ".flac", ".ogg"],
    documents: [".pdf", ".txt"],
    images: [".jpg", ".jpeg", ".png", ".webp"],
    archives: [".zip"]
  };
  let mediaCounts = null;
  const streamUrl = id => `/api/media/${id}/stream`;
  const fmtSize = bytes => {
    if (!bytes) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
    return `${(bytes / (1024 ** index)).toFixed(index ? 1 : 0)} ${units[index]}`;
  };
  const fmtTime = seconds => {
    if (!Number.isFinite(seconds) || seconds <= 0) return "";
    const mins = Math.floor(seconds / 60);
    return `${Math.floor(mins / 60)}h ${mins % 60}m`;
  };
  function toast(message, type = "success", detail = "") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    if (detail) { const small = document.createElement("small"); small.textContent = detail; el.append(small); }
    $("#toastRegion").append(el);
    setTimeout(() => el.remove(), 4800);
  }
  async function api(url, options = {}) {
    const response = await fetch(url, { ...options, headers: { ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }), ...options.headers } });
    const type = response.headers.get("content-type") || "";
    const body = type.includes("application/json") ? await response.json() : null;
    if (!response.ok) throw new Error(body?.error || `Request failed (${response.status})`);
    return body;
  }
  function activateView(view, category = "all") {
    state.view = view;
    state.category = category;
    $$(".view").forEach(el => el.classList.remove("active"));
    if (view === "home") $("#homeView").classList.add("active");
    else if (view === "server") $("#serverView").classList.add("active");
    else if (view === "settings") $("#settingsView").classList.add("active");
    else $("#libraryView").classList.add("active");
    const title = view === "home" ? "Home" : view === "server" ? "Server dashboard" : view === "settings" ? "Settings" : view === "added" ? "Recently added" : names[view] || names[category] || "Library";
    $("#pageTitle").textContent = title;
    $$(".nav-item").forEach(el => el.classList.toggle("active", el.dataset.view === view || (view === "library" && el.dataset.category === category)));
    $("#playlistCreate").hidden = view !== "playlists";
    if (view === "home") loadHome();
    if (view === "library") loadLibrary();
    if (view === "server") loadServer();
    if (view === "settings") loadSettings();
    $("#sidebar").classList.remove("mobile-open");
  }
  function safeText(value) { return String(value ?? ""); }
  function card(item) {
    const article = document.createElement("article");
    article.className = "media-card";
    article.dataset.category = item.category;
    const art = document.createElement("div"); art.className = "card-art";
    if (item.category === "images") {
      const img = document.createElement("img"); img.loading = "lazy"; img.src = streamUrl(item.id); img.alt = item.name; art.append(img);
    } else {
      const glyph = document.createElement("span"); glyph.className = "file-glyph"; glyph.textContent = categoryIcons[item.category] || "▤"; art.append(glyph);
    }
    const ext = document.createElement("span"); ext.className = "file-ext"; ext.textContent = item.extension.replace(".", "").toUpperCase(); art.append(ext);
    const actions = document.createElement("div"); actions.className = "card-buttons";
    const fav = document.createElement("button"); fav.className = `tiny-action ${item.favorite ? "fav" : ""}`; fav.title = "Toggle favorite"; fav.textContent = item.favorite ? "♥" : "♡";
    fav.addEventListener("click", async event => { event.stopPropagation(); try { const result = await api(`/api/media/${item.id}/favorite`, { method: "POST", body: "{}" }); item.favorite = result.favorite; fav.textContent = result.favorite ? "♥" : "♡"; fav.classList.toggle("fav", result.favorite); } catch (error) { toast(error.message, "error"); } });
    const del = document.createElement("button"); del.className = "tiny-action"; del.title = "Delete file"; del.textContent = "⌫";
    del.addEventListener("click", async event => { event.stopPropagation(); if (!confirm(`Delete "${item.filename}" from this server? This also removes the stored file.`)) return; try { await api(`/api/media/${item.id}`, { method: "DELETE" }); toast("File removed from library"); loadLibrary(); loadHome(); } catch (error) { toast(error.message, "error"); } });
    const rename = document.createElement("button"); rename.className = "tiny-action"; rename.title = "Rename file"; rename.textContent = "✎";
    rename.addEventListener("click", async event => {
      event.stopPropagation();
      const requested = prompt("Rename this file (keep or omit the extension):", item.name);
      if (requested === null || !requested.trim()) return;
      try { await api(`/api/media/${item.id}`, { method: "PATCH", body: JSON.stringify({ name: requested.trim() }) }); toast("File renamed"); loadLibrary(); loadHome(); }
      catch (error) { toast(error.message, "error"); }
    });
    actions.append(fav);
    if (item.category === "audio") {
      const add = document.createElement("button"); add.className = "tiny-action"; add.title = "Add to playlist"; add.textContent = "＋";
      add.addEventListener("click", async event => {
        event.stopPropagation();
        try {
          const playlists = (await api("/api/playlists")).items;
          if (!playlists.length) { toast("Create a playlist first", "error", "Open Playlists in the sidebar."); return; }
          const choice = prompt(`Add track to playlist (enter a number):\n${playlists.map((list, index) => `${index + 1}. ${list.name}`).join("\n")}`);
          if (choice === null) return;
          const playlist = playlists[Number(choice) - 1];
          if (!playlist) { toast("That playlist number is not valid", "error"); return; }
          await api(`/api/playlists/${playlist.id}/items`, { method: "POST", body: JSON.stringify({ media_id: item.id }) });
          toast(`Added to ${playlist.name}`);
        } catch (error) { toast(error.message, "error"); }
      });
      actions.append(add);
    }
    actions.append(rename, del); art.append(actions);
    const overlay = document.createElement("div"); overlay.className = "card-overlay";
    const play = document.createElement("button"); play.className = "card-play"; play.textContent = "▶"; play.title = "Open media"; play.addEventListener("click", () => openMedia(item));
    overlay.append(play); art.append(overlay);
    art.addEventListener("dblclick", () => openMedia(item));
    const info = document.createElement("div"); info.className = "card-info";
    const heading = document.createElement("h3"); heading.title = item.filename; heading.textContent = item.name;
    const meta = document.createElement("div"); meta.className = "card-meta";
    const category = document.createElement("span"); category.textContent = item.category === "video" && item.duration ? fmtTime(item.duration) : item.category;
    const size = document.createElement("span"); size.textContent = fmtSize(item.size);
    meta.append(category, size); info.append(heading, meta);
    article.append(art, info);
    return article;
  }
  async function loadHome() {
    try {
      const [all, played, status] = await Promise.all([
        api("/api/media?sort=newest"), api("/api/recently-played"), api("/api/server/status")
      ]);
      const items = all.items;
      const continueItems = played.items.filter(item => item.position > 0 && !item.completed).slice(0, 3);
      $("#continueSection").hidden = continueItems.length === 0;
      $("#continueGrid").replaceChildren(...continueItems.map(card));
      $("#recentGrid").replaceChildren(...items.slice(0, 8).map(card));
      const counts = Object.fromEntries(["video", "audio", "documents", "images"].map(key => [key, items.filter(item => item.category === key).length]));
      for (const [key, count] of Object.entries(counts)) $(`#count-${key}`).textContent = `${count} ${key === "video" ? "titles" : key === "audio" ? "tracks" : key === "images" ? "photos" : "documents"}`;
      $("#homeStats").innerHTML = `
        <div class="stat-item"><span class="stat-symbol">▦</span><span><b>${status.file_count}</b><small>Items in library</small></span></div>
        <div class="stat-item"><span class="stat-symbol">◫</span><span><b>${fmtSize(status.storage_used)}</b><small>Storage used</small></span></div>
        <div class="stat-item"><span class="stat-symbol">⌁</span><span><b>${status.active_requests}</b><small>Active requests</small></span></div>
        <div class="stat-item"><span class="stat-symbol">⌖</span><span><b>Online</b><small>${status.lan_ip}:${status.port}</small></span></div>`;
      $("#sidebarAddress").textContent = `${status.lan_ip}:${status.port}`;
    } catch (error) { toast(error.message, "error"); }
  }
  async function loadLibrary() {
    const view = state.view;
    const title = view === "favorites" ? names.favorites : view === "recent" ? names.recent : view === "playlists" ? "Playlists" : view === "added" ? "Recently added" : names[state.category] || names.all;
    $("#libraryTitle").textContent = title;
    $("#libraryEyebrow").textContent = view === "favorites" ? "YOUR SAVED MEDIA" : view === "recent" ? "WHAT YOU HAVE BEEN WATCHING" : view === "playlists" ? "CURATED BY YOU" : "YOUR COLLECTION";
    $("#libraryDescription").textContent = view === "favorites" ? "Your most-loved items, all in one place." : view === "recent" ? "Continue your recently played media." : view === "playlists" ? "Build a collection for your next listening session." : "Browse and play your personal media.";
    try {
      let items = [];
      if (view === "recent") items = (await api("/api/recently-played")).items;
      else if (view === "playlists") {
        const lists = (await api("/api/playlists")).items;
        $("#libraryGrid").replaceChildren(...lists.map(list => playlistCard(list)));
        $("#libraryMessage").hidden = lists.length > 0;
        if (!lists.length) $("#libraryMessage").innerHTML = "<b>No playlists yet</b>Create a playlist above, then add tracks from your library.";
        return;
      } else {
        const category = view === "added" ? "all" : state.category;
        const params = new URLSearchParams({ category, sort: view === "added" ? "newest" : state.sort, q: state.query });
        if (view === "favorites") params.set("favorite", "1");
        items = (await api(`/api/media?${params}`)).items;
      }
      $("#libraryGrid").replaceChildren(...items.map(card));
      $("#libraryMessage").hidden = items.length > 0;
      if (!items.length) $("#libraryMessage").innerHTML = `<b>Your library is waiting</b>Upload files here, or drag and drop them anywhere on the page.`;
    } catch (error) { toast(error.message, "error"); }
  }
  function playlistCard(list) {
    const el = document.createElement("article"); el.className = "dashboard-card";
    const eyebrow = document.createElement("small"); eyebrow.textContent = "PLAYLIST";
    const name = document.createElement("strong"); name.textContent = list.name;
    const open = document.createElement("button"); open.className = "secondary-button"; open.textContent = "View tracks";
    open.addEventListener("click", async () => {
      try { const data = await api(`/api/playlists/${list.id}/items`); $("#libraryTitle").textContent = list.name; $("#libraryGrid").replaceChildren(...data.items.map(card)); }
      catch (error) { toast(error.message, "error"); }
    });
    const del = document.createElement("button"); del.className = "text-button"; del.textContent = "Delete playlist";
    del.addEventListener("click", async () => { if (!confirm(`Delete playlist "${list.name}"?`)) return; try { await api(`/api/playlists/${list.id}`, { method: "DELETE" }); loadLibrary(); } catch (error) { toast(error.message, "error"); } });
    el.append(eyebrow, name, open, del); return el;
  }
  async function loadServer() {
    try {
      const s = await api("/api/server/status");
      const values = [
        ["SERVER STATUS", "● Running", "Listening on every network interface"],
        ["NETWORK ADDRESS", s.lan_url, `Local access: ${s.local_url}`],
        ["SERVER PORT", s.port, "TCP port currently in use"],
        ["LIBRARY STORAGE", fmtSize(s.storage_used), `${s.file_count} files · ${s.storage_dir}`],
        ["UPTIME", fmtTime(s.uptime_seconds) || `${s.uptime_seconds}s`, "Since this server process started"],
        ["CURRENT ACTIVITY", s.active_requests, "Requests currently being handled (not unique clients)"]
      ];
      $("#serverDashboard").replaceChildren(...values.map(([label, value, note]) => {
        const el = document.createElement("div"); el.className = "dashboard-card";
        const l = document.createElement("small"); l.textContent = label;
        const v = document.createElement("strong"); v.textContent = value;
        const n = document.createElement("p"); n.textContent = note;
        el.append(l, v, n); return el;
      }));
      const logs = await api("/api/server/logs");
      $("#logOutput").textContent = logs.lines.join("\n") || "No log entries yet.";
    } catch (error) { toast(error.message, "error"); }
  }
  async function loadSettings() {
    try {
      const [settings, counts] = await Promise.all([api("/api/settings"), api("/api/media/counts")]);
      $("#settingPort").value = settings.port;
      $("#settingStorage").value = settings.storage_dir;
      $("#settingAutostart").checked = settings.autostart;
      mediaCounts = counts;
      updateBulkDeleteCount();
    }
    catch (error) { toast(error.message, "error"); }
  }
  function updateBulkDeleteCount() {
    if (!mediaCounts) return;
    const scope = $("#bulkDeleteScope").value;
    let summary;
    if (scope === "all") summary = mediaCounts.total;
    else {
      const [kind, value] = scope.split(":", 2);
      summary = kind === "category" ? mediaCounts.categories[value]?.count || 0 : mediaCounts.extensions[value]?.count || 0;
    }
    $("#bulkDeleteCount").textContent = `${summary} file${summary === 1 ? "" : "s"} selected`;
    $("#bulkDeleteButton").disabled = summary === 0;
  }
  async function bulkDelete() {
    const scope = $("#bulkDeleteScope").value;
    const label = $("#bulkDeleteScope").selectedOptions[0].textContent;
    const total = scope === "all" ? mediaCounts?.total || 0 : Number.parseInt($("#bulkDeleteCount").textContent, 10) || 0;
    if (!total) { toast("There are no files in this selection", "error"); return; }
    let password;
    if (scope === "all") {
      password = prompt("Enter the delete-all PIN to remove every media file:");
      if (password === null) return;
      if (!confirm(`Permanently delete all ${total} media files, playlists and playback history? Server settings will be kept.`)) return;
    } else if (!confirm(`Permanently delete ${total} file${total === 1 ? "" : "s"} from "${label}"?`)) return;
    const button = $("#bulkDeleteButton");
    button.disabled = true;
    try {
      const result = await api("/api/media/bulk-delete", { method: "POST", body: JSON.stringify({ scope, password }) });
      if (result.cleanup_errors.length) {
        toast(`${result.deleted_count} library entries removed`, "error", `Some stored files could not be cleaned up: ${result.cleanup_errors.join(", ")}`);
      } else {
        toast(`${result.deleted_count} file${result.deleted_count === 1 ? "" : "s"} deleted`, "success", fmtSize(result.deleted_size));
      }
      await Promise.all([loadSettings(), loadHome()]);
      if (state.view === "library") loadLibrary();
    } catch (error) { toast(error.message, "error"); }
    finally { updateBulkDeleteCount(); }
  }
  async function openMedia(item) {
    const modal = $("#playerModal"), stage = $("#playerStage");
    $("#playerTitle").textContent = item.name;
    $("#playerCategory").textContent = `${item.remote ? "REMOTE · " : ""}${item.category.toUpperCase()} · ${item.extension.toUpperCase()}`;
    $("#playerDownload").hidden = Boolean(item.remote);
    $("#playerDownload").href = item.remote ? "#" : `/api/media/${item.id}/download`;
    stage.replaceChildren();
    $("#playerCaption").textContent = "";
    modal.classList.add("open"); modal.setAttribute("aria-hidden", "false");
    const url = item.remote ? item.stream_url : streamUrl(item.id);
    if (item.category === "video" || item.category === "audio") {
      const player = document.createElement(item.category);
      player.controls = true; player.autoplay = true; player.preload = "metadata"; player.src = url;
      player.setAttribute("playsinline", "");
      if (item.category === "audio") {
        if (!item.remote) api("/api/media?category=audio&sort=name").then(data => {
          state.audioQueue = data.items;
          state.audioIndex = state.audioQueue.findIndex(track => track.id === item.id);
        }).catch(() => {});
        if (item.remote) stage.append(player);
        else {
          const controls = document.createElement("div"); controls.className = "audio-tools";
          const previous = document.createElement("button"); previous.textContent = "⏮"; previous.title = "Previous track";
          const shuffle = document.createElement("button"); shuffle.textContent = "⤨"; shuffle.title = "Toggle shuffle";
          const repeat = document.createElement("button"); repeat.textContent = "↻"; repeat.title = "Toggle repeat";
          const next = document.createElement("button"); next.textContent = "⏭"; next.title = "Next track";
          const playTrack = offset => {
            if (!state.audioQueue.length) return;
            if (state.shuffle && offset > 0) state.audioIndex = Math.floor(Math.random() * state.audioQueue.length);
            else state.audioIndex = (state.audioIndex + offset + state.audioQueue.length) % state.audioQueue.length;
            const track = state.audioQueue[state.audioIndex];
            closePlayer();
            openMedia(track);
          };
          previous.addEventListener("click", () => playTrack(-1));
          next.addEventListener("click", () => playTrack(1));
          shuffle.addEventListener("click", () => { state.shuffle = !state.shuffle; shuffle.classList.toggle("selected", state.shuffle); });
          repeat.addEventListener("click", () => { state.repeat = !state.repeat; repeat.classList.toggle("selected", state.repeat); });
          controls.append(previous, shuffle, repeat, next);
          player.addEventListener("ended", () => {
            if (state.repeat) { player.currentTime = 0; player.play(); }
            else if (state.audioQueue.length > 1) playTrack(1);
          });
          stage.append(player, controls);
        }
      } else {
        const speed = document.createElement("select"); speed.className = "video-speed"; speed.setAttribute("aria-label", "Playback speed");
        [0.5, 0.75, 1, 1.25, 1.5, 2].forEach(value => { const option = document.createElement("option"); option.value = value; option.textContent = `${value}×`; option.selected = value === 1; speed.append(option); });
        speed.addEventListener("change", () => { player.playbackRate = Number(speed.value); });
        stage.append(player, speed);
      }
      if (!item.remote && item.position > 5 && !item.completed) player.addEventListener("loadedmetadata", () => { player.currentTime = Math.min(item.position, Math.max(0, player.duration - 5)); }, { once: true });
      player.addEventListener("error", () => toast("This browser could not play the file. Its codec may not be supported.", "error", "MP4/H.264 and MP3 have the broadest browser support."));
      if (!item.remote) {
        player.addEventListener("play", () => saveProgress(item.id, player));
        player.addEventListener("pause", () => saveProgress(item.id, player));
        clearInterval(state.timer);
        state.timer = setInterval(() => { if (!player.paused && Number.isFinite(player.duration)) saveProgress(item.id, player); }, 10000);
        player.addEventListener("ended", () => { saveProgress(item.id, player); clearInterval(state.timer); });
      }
    } else if (item.category === "documents" && item.extension === ".pdf") {
      const viewer = document.createElement("div"); viewer.className = "pdf-viewer";
      const toolbar = document.createElement("div"); toolbar.className = "pdf-toolbar";
      const previous = document.createElement("button"); previous.textContent = "‹"; previous.title = "Previous page";
      const pageInfo = document.createElement("span"); pageInfo.textContent = "Loading PDF…";
      const next = document.createElement("button"); next.textContent = "›"; next.title = "Next page";
      const zoomOut = document.createElement("button"); zoomOut.textContent = "−"; zoomOut.title = "Zoom out";
      const zoomIn = document.createElement("button"); zoomIn.textContent = "+"; zoomIn.title = "Zoom in";
      const fullscreen = document.createElement("button"); fullscreen.textContent = "⛶"; fullscreen.title = "Fullscreen";
      toolbar.append(previous, pageInfo, next, zoomOut, zoomIn, fullscreen);
      const canvasWrap = document.createElement("div"); canvasWrap.className = "pdf-canvas-wrap";
      const canvas = document.createElement("canvas"); canvasWrap.append(canvas);
      viewer.append(toolbar, canvasWrap); stage.append(viewer);
      let documentHandle, pageNumber = 1, scale = 1;
      const renderPage = async () => {
        const page = await documentHandle.getPage(pageNumber);
        const base = page.getViewport({ scale: 1 });
        const fit = Math.max(0.35, (canvasWrap.clientWidth - 36) / base.width);
        const viewport = page.getViewport({ scale: fit * scale });
        const ratio = window.devicePixelRatio || 1;
        const context = canvas.getContext("2d");
        canvas.width = Math.floor(viewport.width * ratio); canvas.height = Math.floor(viewport.height * ratio);
        canvas.style.width = `${Math.floor(viewport.width)}px`; canvas.style.height = `${Math.floor(viewport.height)}px`;
        await page.render({ canvasContext: context, viewport, transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : null }).promise;
        pageInfo.textContent = `${pageNumber} / ${documentHandle.numPages}`;
        previous.disabled = pageNumber <= 1; next.disabled = pageNumber >= documentHandle.numPages;
      };
      previous.addEventListener("click", () => { if (pageNumber > 1) { pageNumber--; renderPage().catch(error => toast(error.message, "error")); } });
      next.addEventListener("click", () => { if (pageNumber < documentHandle.numPages) { pageNumber++; renderPage().catch(error => toast(error.message, "error")); } });
      zoomOut.addEventListener("click", () => { scale = Math.max(0.5, scale - 0.2); renderPage().catch(error => toast(error.message, "error")); });
      zoomIn.addEventListener("click", () => { scale = Math.min(3, scale + 0.2); renderPage().catch(error => toast(error.message, "error")); });
      fullscreen.addEventListener("click", () => viewer.requestFullscreen?.());
      import("/static/vendor/pdfjs/pdf.min.mjs").then(pdfjs => {
        pdfjs.GlobalWorkerOptions.workerSrc = "/static/vendor/pdfjs/pdf.worker.min.mjs";
        return pdfjs.getDocument({ url, rangeChunkSize: 65536, disableStream: true, disableAutoFetch: true }).promise;
      }).then(pdf => { documentHandle = pdf; return renderPage(); })
        .catch(error => { pageInfo.textContent = "Unable to open PDF"; toast(`PDF viewer: ${error.message}`, "error"); });
      $("#playerCaption").textContent = "PDF.js is bundled locally. Page data is fetched on demand with byte-range requests.";
    } else if (item.category === "documents") {
      const pre = document.createElement("pre"); stage.append(pre);
      try { const response = await fetch(url); if (!response.ok) throw new Error("File could not be opened."); pre.textContent = await response.text(); }
      catch (error) { pre.textContent = error.message; }
    } else if (item.category === "images") {
      const img = document.createElement("img"); img.src = url; img.alt = item.name; stage.append(img);
    } else {
      $("#playerCaption").textContent = "This file type is stored in your library and can be downloaded, but has no in-browser preview.";
      const link = document.createElement("a"); link.className = "primary-button"; link.href = url; link.textContent = item.remote ? "Fetch archive through server" : "Download archive"; link.style.margin = "24px"; stage.append(link);
    }
    if (item.remote) $("#playerCaption").textContent = "Streaming directly from the public source; the file is not saved in this library. Playback depends on the source server and browser codec support.";
  }
  function makeRemoteItem(rawUrl) {
    const parsed = new URL(rawUrl);
    if (!["http:", "https:"].includes(parsed.protocol)) throw new Error("Use a direct HTTP or HTTPS file URL.");
    let filename;
    try { filename = decodeURIComponent(parsed.pathname.split("/").pop() || ""); }
    catch { throw new Error("The link has an invalid filename."); }
    const extension = `.${filename.split(".").pop().toLowerCase()}`;
    const category = Object.keys(remoteExtensions).find(key => remoteExtensions[key].includes(extension));
    if (!category || !filename.includes(".")) throw new Error("Streaming needs a direct link ending in a supported file extension.");
    const stem = filename.slice(0, -(extension.length));
    return { remote: true, source_url: parsed.href, name: stem || filename, filename, extension, category };
  }
  function saveProgress(id, player) {
    if (!Number.isFinite(player.currentTime) || !Number.isFinite(player.duration)) return;
    api(`/api/media/${id}/progress`, { method: "PUT", body: JSON.stringify({ position: player.currentTime, duration: player.duration }) }).catch(() => {});
  }
  function closePlayer() {
    clearInterval(state.timer);
    $("#playerStage").querySelectorAll("video,audio").forEach(player => { player.pause(); player.removeAttribute("src"); player.load(); });
    $("#playerModal").classList.remove("open"); $("#playerModal").setAttribute("aria-hidden", "true");
  }
  function upload(files) {
    const accepted = [...files];
    if (!accepted.length) return;
    const form = new FormData(); accepted.forEach(file => form.append("files", file));
    const box = document.createElement("div"); box.className = "toast";
    const text = document.createElement("span"); text.textContent = `Uploading ${accepted.length} file${accepted.length === 1 ? "" : "s"}…`;
    const progress = document.createElement("div"); progress.className = "upload-progress";
    const bar = document.createElement("i"); progress.append(bar);
    const cancel = document.createElement("button"); cancel.className = "text-button"; cancel.textContent = "Cancel";
    box.append(text, progress, cancel); $("#toastRegion").append(box);
    const xhr = new XMLHttpRequest();
    cancel.addEventListener("click", () => { xhr.abort(); box.remove(); toast("Upload cancelled", "error"); });
    xhr.open("POST", "/api/upload");
    xhr.upload.onprogress = event => { if (event.lengthComputable) bar.style.width = `${Math.round(event.loaded / event.total * 100)}%`; };
    xhr.onload = () => {
      box.remove();
      let result; try { result = JSON.parse(xhr.responseText); } catch { result = { error: "Unexpected server response." }; }
      if (xhr.status >= 200 && xhr.status < 300) {
        const errors = result.errors || [];
        toast(`${result.uploaded.length} file${result.uploaded.length === 1 ? "" : "s"} uploaded`, errors.length ? "error" : "success", errors.map(item => `${item.filename}: ${item.error}`).join(" · "));
        loadHome(); if (state.view === "library") loadLibrary();
      } else toast(result.error || result.errors?.[0]?.error || "Upload failed.", "error");
    };
    xhr.onerror = () => { box.remove(); toast("Upload failed. Check the server connection.", "error"); };
    xhr.onabort = () => {};
    xhr.send(form);
  }
  document.addEventListener("click", event => {
    const nav = event.target.closest("[data-view]");
    if (nav) activateView(nav.dataset.view);
    const category = event.target.closest("[data-category]");
    if (category) activateView("library", category.dataset.category);
  });
  $("#uploadTrigger").addEventListener("click", () => $("#fileInput").click());
  $("#linkTrigger").addEventListener("click", () => { $("#linkModal").classList.add("open"); $("#linkModal").setAttribute("aria-hidden", "false"); $("#remoteUrl").focus(); });
  $$("[data-close-link]").forEach(button => button.addEventListener("click", () => {
    $("#linkModal").classList.remove("open"); $("#linkModal").setAttribute("aria-hidden", "true");
  }));
  $("#linkModal").addEventListener("click", event => {
    if (event.target === $("#linkModal")) { $("#linkModal").classList.remove("open"); $("#linkModal").setAttribute("aria-hidden", "true"); }
  });
  $("#downloadRemote").addEventListener("click", async () => {
    const rawUrl = $("#remoteUrl").value.trim();
    let url;
    try {
      const parsed = new URL(rawUrl);
      if (!["http:", "https:"].includes(parsed.protocol)) throw new Error("Use a direct public HTTP or HTTPS file URL.");
      url = parsed.href;
    } catch (error) { toast(error.message || "Enter a valid file URL.", "error"); return; }
    const dialog = $(".link-dialog");
    dialog.classList.add("busy");
    $("#linkProgress").textContent = "The server is downloading the file. Large files may take a while…";
    try {
      const result = await api("/api/remote/download", { method: "POST", body: JSON.stringify({ url }) });
      $("#linkModal").classList.remove("open"); $("#linkModal").setAttribute("aria-hidden", "true");
      $("#remoteUrl").value = "";
      toast(`Saved ${result.filename} to your library`, "success", fmtSize(result.size));
      loadHome();
      if (state.view === "library") loadLibrary();
    } catch (error) { toast(error.message, "error"); }
    finally { dialog.classList.remove("busy"); $("#linkProgress").textContent = ""; }
  });
  $("#streamRemote").addEventListener("click", async () => {
    const button = $("#streamRemote");
    button.disabled = true;
    try {
      const item = makeRemoteItem($("#remoteUrl").value.trim());
      $("#linkProgress").textContent = "Checking the public source…";
      const session = await api("/api/remote/stream-token", { method: "POST", body: JSON.stringify({ url: item.source_url }) });
      item.stream_url = session.stream_url;
      delete item.source_url;
      $("#linkModal").classList.remove("open"); $("#linkModal").setAttribute("aria-hidden", "true");
      openMedia(item);
    } catch (error) { toast(error.message || "Enter a valid file URL.", "error"); }
    finally { button.disabled = false; $("#linkProgress").textContent = ""; }
  });
  $("#libraryUpload").addEventListener("click", () => $("#fileInput").click());
  $("#fileInput").addEventListener("change", event => { upload(event.target.files); event.target.value = ""; });
  $("#browseButton").addEventListener("click", () => activateView("all"));
  $("#serverShortcut").addEventListener("click", () => activateView("server"));
  $("#mobileMenu").addEventListener("click", () => $("#sidebar").classList.toggle("mobile-open"));
  $("#collapseSidebar").addEventListener("click", () => { $("#sidebar").classList.toggle("collapsed"); $(".main-content").classList.toggle("wide"); });
  $("#sortSelect").addEventListener("change", event => { state.sort = event.target.value; loadLibrary(); });
  $("#searchInput").addEventListener("input", event => { state.query = event.target.value.trim(); if (state.view !== "library") activateView("library", "all"); else loadLibrary(); });
  $("#createPlaylist").addEventListener("click", async () => { try { await api("/api/playlists", { method: "POST", body: JSON.stringify({ name: $("#playlistName").value }) }); $("#playlistName").value = ""; toast("Playlist created"); loadLibrary(); } catch (error) { toast(error.message, "error"); } });
  $("#saveSettings").addEventListener("click", async () => {
    try { const result = await api("/api/settings", { method: "PUT", body: JSON.stringify({ port: $("#settingPort").value, storage_dir: $("#settingStorage").value, autostart: $("#settingAutostart").checked }) }); toast("Settings saved", "success", result.restart_required ? "Restart the server to apply its new port." : "Storage path applies to future uploads."); }
    catch (error) { toast(error.message, "error"); }
  });
  $("#bulkDeleteScope").addEventListener("change", updateBulkDeleteCount);
  $("#bulkDeleteButton").addEventListener("click", bulkDelete);
  $("#restartServer").addEventListener("click", async () => {
    if (!confirm("Restart the server now? This briefly disconnects all devices.")) return;
    try { await api("/api/server/restart", { method: "POST", body: "{}" }); toast("Restart requested", "success", "The host server is restarting."); }
    catch (error) { toast(error.message, "error", "Restart can only be triggered from the host computer."); }
  });
  $("#refreshLogs").addEventListener("click", loadServer);
  $$("[data-close-player]").forEach(button => button.addEventListener("click", closePlayer));
  $("#playerModal").addEventListener("click", event => { if (event.target === $("#playerModal")) closePlayer(); });
  $$("[data-close-image]").forEach(button => button.addEventListener("click", () => $("#imageModal").classList.remove("open")));
  let dragDepth = 0;
  window.addEventListener("dragenter", event => { if (event.dataTransfer?.types.includes("Files")) { event.preventDefault(); dragDepth++; $("#dropOverlay").classList.add("visible"); } });
  window.addEventListener("dragover", event => { if (event.dataTransfer?.types.includes("Files")) event.preventDefault(); });
  window.addEventListener("dragleave", event => { if (event.dataTransfer?.types.includes("Files")) { dragDepth--; if (dragDepth <= 0) { dragDepth = 0; $("#dropOverlay").classList.remove("visible"); } } });
  window.addEventListener("drop", event => { if (event.dataTransfer?.files.length) { event.preventDefault(); dragDepth = 0; $("#dropOverlay").classList.remove("visible"); upload(event.dataTransfer.files); } });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape") { closePlayer(); $("#imageModal").classList.remove("open"); $("#linkModal").classList.remove("open"); $("#sidebar").classList.remove("mobile-open"); }
    const player = $("#playerStage video, #playerStage audio");
    if (!player || !$("#playerModal").classList.contains("open") || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
    if (event.code === "Space") { event.preventDefault(); player.paused ? player.play() : player.pause(); }
    else if (event.key === "ArrowRight") player.currentTime += 10;
    else if (event.key === "ArrowLeft") player.currentTime = Math.max(0, player.currentTime - 10);
    else if (event.key.toLowerCase() === "m") player.muted = !player.muted;
    else if (event.key.toLowerCase() === "f" && player.requestFullscreen) player.requestFullscreen();
  });
  loadHome();
})();
