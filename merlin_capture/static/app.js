"use strict";
const $ = id => document.getElementById(id);
const FIELDS = ["distance", "unit", "location", "gps", "notes"];
const PAGE = 60;
let folder = "", locations = [], photos = [], total = 0, status = null, busy = false, viewing = -1;

// ---------- talking to the app ----------
async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {} :
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw Object.assign(new Error("The app is not running. Start it again, then reload this page."), { code: "offline" });
  }
  const data = await response.json();
  if (!response.ok) throw Object.assign(new Error(data.error), { code: data.code });
  return data;
}
const photoUrl = (kind, name) => `/${kind}?name=${encodeURIComponent(name)}`;

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function showMessage(text) {
  $("message").textContent = text || "";
  $("message").hidden = !text;
}

// ---------- details ----------
function details() {
  return Object.fromEntries(FIELDS.map(f => [f, $(f).value]));
}

let saveTimer;
function detailsChanged() {
  showMessage("");
  updateButton();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => api("/api/settings", details()).catch(() => {}), 400);
}

function distanceCm() {
  const text = $("distance").value.trim().replace(",", ".");
  return /^\d*\.?\d+$|^\d+\.$/.test(text) ? Number(text) * ($("unit").value === "m" ? 100 : 1) : NaN;
}

function whatIsMissing() {
  if (!status) return "Starting…";
  if (status.camera.state !== "live") return "Waiting for the camera";
  if (!(distanceCm() > 0)) return "Enter the distance to take a photo";
  if (!$("location").value.trim()) return "Enter the location to take a photo";
  if (!folder) return "Choose a save folder to take a photo";
  return "";
}

function updateButton() {
  const missing = whatIsMissing();
  $("shoot").disabled = busy || !!missing;
  $("shoot").textContent = busy ? "Saving…" : missing || "Take photo";
  const cm = distanceCm(), hint = $("distanceHint");
  const odd = cm > 0 && (cm < 5 || cm > 200);
  const bad = $("distance").value.trim() !== "" && !(cm > 0);
  hint.textContent = bad ? "Enter a number, for example 45." :
    odd ? `That is ${+(cm / 100).toFixed(3)} m. Is it right?` : "";
  hint.classList.toggle("warn", bad || odd);
  $("distance").classList.toggle("invalid", bad);
}

function setLocations(list) {
  locations = list;
  $("locations").replaceChildren(...list.map(l => el("option", { value: l.name })));
}

for (const f of FIELDS) $(f).addEventListener("input", detailsChanged);
// GPS belongs to a place: switch it with the location, so an old position is never kept by mistake.
let lastLocation = "";
$("location").addEventListener("change", () => {
  const same = s => s.trim().toLowerCase().replace(/\s+/g, " ");
  if (same($("location").value) === same(lastLocation)) return;
  lastLocation = $("location").value;
  const known = locations.find(l => same(l.name) === same(lastLocation));
  $("gps").value = known ? known.gps || "" : "";
  detailsChanged();
});
$("details").addEventListener("submit", e => e.preventDefault());

// ---------- taking a photo ----------
async function takePhoto() {
  if (busy || whatIsMissing()) return;
  busy = true;
  clearTimeout(saveTimer);
  showMessage("");
  updateButton();
  try {
    const r = await api("/api/capture", details());
    $("stage").classList.remove("flash");
    void $("stage").offsetWidth;
    $("stage").classList.add("flash");
    $("result").querySelector("img").src = photoUrl("thumb", r.photo.filename);
    $("resultName").textContent = r.photo.filename;
    $("result").hidden = false;
    $("location").value = lastLocation = r.location;
    setLocations(r.locations);
    photos.unshift(r.photo);
    total++;
    showPhotos();
    $("csvNote").hidden = !r.csv_pending;
  } catch (e) {
    $("result").hidden = true;
    showMessage(e.message);
  } finally {
    busy = false;
    updateButton();
  }
}
$("shoot").addEventListener("click", takePhoto);
addEventListener("keydown", e => {
  const typing = e.target.matches("input, select");
  if (e.key === "Enter" && e.target.matches("#details input")) {
    e.preventDefault();
    e.target.blur();        // done typing, so the space bar takes photos again
  } else if (e.key === " " && !typing && !document.querySelector("dialog[open]")) {
    e.preventDefault();     // also stops the space bar from pressing a focused button as well
    if (!e.repeat) takePhoto();
  }
});
addEventListener("keyup", e => {
  if (e.key === " " && !e.target.matches("input, select") && !document.querySelector("dialog[open]")) e.preventDefault();
});

// ---------- status ----------
function showStatus(s) {
  status = s;
  const live = s.camera.state === "live";
  if (live && $("live").hidden) $("live").src = "/stream?" + Date.now();
  if (!live && !$("live").hidden) $("live").removeAttribute("src");
  $("live").hidden = !live;
  $("cameraMessage").textContent = live ? "" : s.camera.message;
  $("resolution").textContent = live ? `Saving at ${s.camera.size[0]} × ${s.camera.size[1]}` : "";
  const c = s.clock, clock = $("clock");
  clock.className = "quiet " + (c.wrong ? "bad" : c.verified ? "ok" : "warn");
  clock.textContent = `${c.now} ${c.wrong ? "Laptop clock is wrong" : c.verified ? "Time verified" : c.checked ? "Time not verified" : "Checking time…"}`;
  $("csvNote").hidden = !s.csv_pending;
  if ($("clockBox").open) showClock();
  const active = s.camera.active?.id || s.camera.chosen;
  if (active && $("camera").value !== active && document.activeElement !== $("camera")) loadCameras();
  updateButton();
}

async function poll() {
  try {
    showStatus(await api("/api/status"));
  } catch (e) {
    if (status) {
      $("live").hidden = true;
      $("live").removeAttribute("src");
      $("resolution").textContent = "";
      $("cameraMessage").textContent = e.message;
      status.camera.state = "lost";
      updateButton();
    }
  }
  setTimeout(poll, 1000);
}

// ---------- camera ----------
function showCameras(list) {
  const cam = status?.camera, wanted = cam?.active?.id || cam?.chosen || "";
  const options = list.map(c => el("option", { value: c.id, textContent: c.name }));
  if (!list.some(c => c.id === wanted))
    options.unshift(el("option", { value: wanted, textContent: wanted ? `${wanted.split("|")[0]} (not connected)` : "No camera", disabled: true }));
  $("camera").replaceChildren(...options);
  $("camera").value = wanted;
}
async function loadCameras() {
  try { showCameras((await api("/api/cameras")).cameras); } catch { /* shown by poll */ }
}
$("camera").addEventListener("pointerdown", loadCameras);
$("camera").addEventListener("change", async () => {
  try { await api("/api/camera", { id: $("camera").value }); } catch (e) { showMessage(e.message); loadCameras(); }
  $("camera").blur();
});

// ---------- previous photos ----------
async function loadPhotos(more = false) {
  if (!folder) { photos = []; total = 0; return showPhotos(); }
  try {
    const r = await api(`/api/photos?offset=${more ? photos.length : 0}&limit=${PAGE}`);
    photos = more ? photos.concat(r.photos) : r.photos;
    total = r.total;
  } catch (e) {
    photos = []; total = 0;
    showMessage(e.message);
  }
  showPhotos();
}

function showPhotos() {
  $("count").textContent = total ? `(${total})` : "";
  $("more").hidden = photos.length >= total;
  $("strip").replaceChildren(...(photos.length ? photos.map((p, i) => {
    const b = el("button", { type: "button" },
      el("img", { src: photoUrl("thumb", p.filename), alt: "", loading: "lazy" }),
      el("span", {}, el("strong", { textContent: p.distance_cm ? `${p.distance_cm} cm, ${p.location}` : p.filename }),
        p.date ? `${p.date} ${p.time}` : "No details recorded"));
    b.addEventListener("click", () => view(i));
    return b;
  }) : [el("p", { className: "empty", textContent: folder ? "No photos in this folder yet." : "Choose a save folder to see its photos." })]));
}
$("more").addEventListener("click", () => loadPhotos(true));
$("result").addEventListener("click", () => {
  const i = photos.findIndex(p => p.filename === $("resultName").textContent);
  if (i >= 0) view(i);
});

const LABELS = { location: "Location", distance_cm: "Distance", date: "Date", time: "Time", time_of_day: "Time of day",
  time_verified: "Time verified", gps_latitude: "GPS", camera: "Camera", width_px: "Resolution", notes: "Notes" };
function view(i) {
  viewing = i;
  const p = photos[i];
  $("viewerName").textContent = p.filename;
  const img = $("viewer").querySelector("img");
  img.src = photoUrl("photo", p.filename);
  img.alt = p.filename;
  setZoom(false);
  const text = k => k === "distance_cm" ? `${p[k]} cm (${p.distance_source})` : k === "time" ? `${p[k]} ${p.time_zone}` :
    k === "gps_latitude" ? `${p[k]}, ${p.gps_longitude}` : k === "width_px" ? `${p[k]} × ${p.height_px}` : p[k];
  $("viewerDetails").replaceChildren(...Object.keys(LABELS).filter(k => p[k]).map(k =>
    el("div", {}, el("dt", { textContent: LABELS[k] }), el("dd", { textContent: text(k) }))));
  $("newer").disabled = i === 0;
  $("older").disabled = i >= total - 1;
  if (!$("viewer").open) $("viewer").showModal();
}
async function step(by) {
  if (viewing + by >= photos.length && photos.length < total) await loadPhotos(true);
  if (photos[viewing + by]) view(viewing + by);
}
function setZoom(actual) {
  $("viewer").querySelector(".viewer-image").classList.toggle("actual", actual);
  $("zoom").textContent = actual ? "Fit to window" : "Actual size";
}
$("zoom").addEventListener("click", () => setZoom($("zoom").textContent === "Actual size"));
$("newer").addEventListener("click", () => step(-1));
$("older").addEventListener("click", () => step(1));
$("closeViewer").addEventListener("click", () => $("viewer").close());
$("viewer").addEventListener("close", () => $("viewer").querySelector("img").removeAttribute("src"));
$("viewer").addEventListener("keydown", e => {
  if (e.key === "ArrowLeft") step(-1);
  if (e.key === "ArrowRight") step(1);
});
$("delete").addEventListener("click", async () => {
  const p = photos[viewing];
  if (!await ask(`Delete ${p.filename}? It moves to the “_deleted” folder inside your save folder, so you can still get it back.`, "Delete")) return;
  try {
    await api("/api/delete", { name: p.filename });
    if ($("resultName").textContent === p.filename) $("result").hidden = true;
    photos.splice(viewing, 1);
    total--;
    showPhotos();
    if (photos.length) view(Math.min(viewing, photos.length - 1)); else $("viewer").close();
  } catch (e) {
    $("viewer").close();
    showMessage(e.message);
    loadPhotos();
  }
});

function ask(text, yes) {
  $("confirmText").textContent = text;
  $("confirmYes").textContent = yes;
  $("confirmYes").className = yes === "Delete" ? "danger" : "primary";
  $("confirm").returnValue = "";
  $("confirm").showModal();
  return new Promise(done => $("confirm").addEventListener("close", () => done($("confirm").returnValue === "yes"), { once: true }));
}
$("confirmYes").addEventListener("click", () => $("confirm").close("yes"));
$("confirmNo").addEventListener("click", () => $("confirm").close(""));

// ---------- save folder ----------
async function useFolder(path, create = false) {
  try {
    folder = (await api("/api/folder", { path, create })).save_folder;
    $("folder").value = folder;
    $("folder").classList.remove("invalid");
    $("result").hidden = true;
    showMessage("");
    await loadPhotos();
    updateButton();
    return true;
  } catch (e) {
    if (e.code === "folder-missing" && !create) {
      if (await ask(`The folder ${path} does not exist yet. Create it?`, "Create folder")) return useFolder(path, true);
      $("folder").value = folder;
      return false;
    }
    // Go back to the folder that works, so the box always shows where photos really go.
    $("folder").value = folder;
    showMessage(e.message);
    return false;
  }
}
$("folder").addEventListener("change", () => useFolder($("folder").value));

let browsing = "";
async function browse(path) {
  try {
    const r = await api("/api/folders?path=" + encodeURIComponent(path));
    browsing = r.path;
    $("browserError").hidden = true;
    $("browserPath").textContent = r.path || "Pick a place to start";
    $("browserUse").disabled = $("makeFolder").disabled = !r.path;
    const item = (name, to) => {
      const b = el("button", { type: "button", textContent: name });
      b.addEventListener("click", () => browse(to));
      return el("li", {}, b);
    };
    const items = r.folders.map(f => item(f.name, f.path));
    if (!items.length) items.push(el("li", { className: "none", textContent: "No folders inside this one." }));
    if (r.parent !== null) items.unshift(item("↑ Up", r.parent));
    $("browserList").replaceChildren(...items);
    return true;
  } catch (e) {
    $("browserError").textContent = e.message;
    $("browserError").hidden = false;
    return false;
  }
}
$("browse").addEventListener("click", async () => {
  $("newFolder").value = "";
  if (!folder || !await browse(folder)) await browse("");
  $("browser").showModal();
});
$("makeFolder").addEventListener("click", async () => {
  try {
    const r = await api("/api/new-folder", { parent: browsing, name: $("newFolder").value });
    $("newFolder").value = "";
    browse(r.path);
  } catch (e) {
    $("browserError").textContent = e.message;
    $("browserError").hidden = false;
  }
});
$("browserUse").addEventListener("click", async () => { $("browser").close(); await useFolder(browsing); });
$("browserCancel").addEventListener("click", () => $("browser").close());

// ---------- setup check ----------
const WORDS = { ok: "OK", bad: "Needs attention", unknown: "Not checked", wait: "Checking…" };
async function runCheck() {
  if (!$("check").open) return;
  try {
    const { items } = await api("/api/check");
    $("checkList").replaceChildren(...items.map(i => el("li", {},
      el("strong", {}, i.name, el("span", { className: "s-" + i.status, textContent: WORDS[i.status] })), i.text)));
  } catch { /* shown by poll */ }
  setTimeout(runCheck, 1500);
}
function openCheck() { $("check").showModal(); runCheck(); }
$("openCheck").addEventListener("click", openCheck);
$("closeCheck").addEventListener("click", () => $("check").close());
$("check").addEventListener("close", () => api("/api/settings", { setup_done: true }).catch(() => {}));

// ---------- clock ----------
const FIX = {
  win32: ["Connect to wifi.", "Open Settings, then Time & language, then Date & time.", "Turn on “Set time automatically”.", "Under “Additional settings”, select “Sync now”.", "Check that the time zone is right, for example (UTC+08:00) Kuala Lumpur, Singapore."],
  darwin: ["Connect to wifi.", "Open System Settings, then General, then Date & Time.", "Turn on “Set time and date automatically”."],
  linux: ["Connect to wifi.", "Open Settings, then Date & Time (on some systems under System).", "Turn on “Automatic Date & Time”."],
};
function showClock() {
  const c = status.clock, off = Math.abs(c.offset_s);
  $("clockText").textContent =
    c.wrong ? `The laptop's clock is ${off >= 120 ? Math.round(off / 60) + " minutes" : off + " seconds"} ${c.offset_s > 0 ? "behind" : "ahead"}. Photos get the correct time, ${c.now} on ${c.date}.` :
    c.verified ? `The laptop's clock is correct. Last compared with internet time at ${c.checked_at}${c.online ? "." : ". It is offline now, and that check still counts while the app stays open, for up to 12 hours."}` :
    c.checked ? "The clock could not be compared with internet time. You can still take photos. They use the laptop's time and are marked as not verified. Connect to wifi to check it." :
    "Comparing with internet time…";
  $("clockFix").hidden = !c.wrong;
  if (c.wrong && !$("clockFix").childElementCount)
    $("clockFix").append(el("strong", { textContent: "To fix the laptop's clock:" }),
      el("ol", {}, ...(FIX[status.platform] || FIX.linux).map(t => el("li", { textContent: t }))));
}
$("clock").addEventListener("click", () => { if (status) { showClock(); $("clockBox").showModal(); } });
$("closeClock").addEventListener("click", () => $("clockBox").close());
$("clockAgain").addEventListener("click", async () => {
  $("clockAgain").disabled = true;
  $("clockText").textContent = "Comparing with internet time…";
  try { await api("/api/clock", {}); showStatus(await api("/api/status")); } catch { /* shown by poll */ }
  $("clockAgain").disabled = false;
});

// ---------- start ----------
(async () => {
  try {
    const s = await api("/api/state");
    for (const f of FIELDS) $(f).value = s.settings[f];
    lastLocation = s.settings.location;
    folder = s.settings.save_folder;
    $("folder").value = folder || s.default_folder;
    setLocations(s.settings.locations);
    showStatus(s);
    showCameras(s.cameras);
    if (!folder) await useFolder(s.default_folder, true); else await loadPhotos();
    if (!s.settings.setup_done) openCheck();
  } catch (e) {
    showMessage(e.message);
  }
  setTimeout(poll, 1000);
})();
