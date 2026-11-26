// app.js — the page's behaviour: holds the latest view, wires the controls, runs
// commands, and redraws everything through render(view).
//
// Rules this file keeps (see the module sections below):
//   * The server decides everything shown; this file only formats what the view says.
//   * render(view) is the one function that redraws the page from a view. Only
//     transient things change the screen outside it: the note popover, the export
//     menu, the scanner dialog, toasts, the busy indicator and the drop hint.
//   * Commands run one at a time (a queue). Each returns a new view, which replaces
//     the old one and is rendered. A failed command keeps the old view and shows
//     the server's message in a toast that stays until dismissed.
//   * Text from the view (file names, messages) only ever goes into textContent.
//
// Sections: elements · state · commands · render · tab and popover · problems ·
// scanning · scanner dialog · export menu · opening files · toasts · wiring · start.

import { bridge, exportUrl, getState, originalUrl, post, scanStatus, uploadFile } from "./api.js";
import { findMoment, findNote, findNoteMarks, renderTab } from "./tabview.js";

// ---------------------------------------------------------------- elements

const byId = (id) => document.getElementById(id);

const els = {
  openButton: byId("open-button"),
  exportButton: byId("export-button"),
  exportMenu: byId("export-menu"),
  docName: byId("doc-name"),
  notationToggle: byId("notation-toggle"),
  busy: byId("busy"),
  busyText: byId("busy-text"),
  originalToggle: byId("original-toggle"),
  instrumentToggle: byId("instrument-toggle"),
  flagsToggle: byId("flags-toggle"),
  flagsBadge: byId("flags-badge"),
  scanBanner: byId("scan-overlay"),
  scanFile: byId("scan-file"),
  scanMessage: byId("scan-message"),
  scanError: byId("scan-error"),
  scanErrorLead: byId("scan-error-lead"),
  scanErrorText: byId("scan-error-text"),
  scanErrorDismiss: byId("scan-error-dismiss"),
  workspace: byId("workspace"),
  instrumentPanel: byId("instrument-panel"),
  form: byId("instrument-form"),
  preset: byId("preset"),
  tuning: byId("tuning"),
  frets: byId("frets"),
  capo: byId("capo"),
  openReach: byId("open_reach"),
  barreReach: byId("barre_reach"),
  octave: byId("octave_shift"),
  partField: byId("part-field"),
  part: byId("part"),
  clearPins: byId("clear-pins"),
  scannerButton: byId("scanner-button"),
  emptyState: byId("empty-state"),
  emptyOpen: byId("empty-open"),
  sampleButton: byId("sample-button"),
  tabScroll: byId("tab-scroll"),
  tab: byId("tab"),
  originalPanel: byId("original-panel"),
  originalBody: byId("original-body"),
  flagsPanel: byId("flags-panel"),
  flags: byId("flags"),
  statusScore: byId("status-score"),
  statusInstrument: byId("status-instrument"),
  popover: byId("note-popover"),
  popoverTitle: byId("popover-title"),
  popoverWhere: byId("popover-where"),
  popoverFlags: byId("popover-flags"),
  popoverRows: byId("popover-rows"),
  popoverUnpin: byId("popover-unpin"),
  popoverClose: byId("popover-close"),
  scannerDialog: byId("scanner-dialog"),
  scannerDot: byId("scanner-dot"),
  scannerFound: byId("scanner-found"),
  scannerPath: byId("scanner-path"),
  scannerLink: byId("scanner-link"),
  scannerLinkLine: byId("scanner-link-line"),
  scannerChoose: byId("scanner-choose"),
  scannerDesktopOnly: byId("scanner-desktop-only"),
  scannerClose: byId("scanner-close"),
  toasts: byId("toasts"),
  dropHint: byId("drop-hint"),
  fileInput: byId("file-input"),
  downloadLink: byId("download-link"),
};

// The number inputs and the text box of the instrument form, by the view field they edit.
const TEXT_FIELDS = {
  tuning: els.tuning,
  frets: els.frets,
  capo: els.capo,
  open_reach: els.openReach,
  barre_reach: els.barreReach,
};

// ---------------------------------------------------------------- state

let view = null;              // the latest view from the server
let queue = Promise.resolve(); // commands run one after another on this chain
let inFlight = 0;              // commands queued or running
let busyTimer = null;          // shows the busy indicator after BUSY_DELAY_MS
let popover = null;            // {noteId} while the note popover is open
let originalOpen = false;      // the "Show scan" panel
let originalKey = "";          // document.revision the original panel currently shows
let scanTimer = null;          // polls the scan while it runs
let scanRefreshing = false;    // the full view is being fetched after a scan ended
let dismissedScanError = "";   // the scan error the player closed
let focusBeforeBusy = null;    // where focus was when controls were disabled
let lastTabWidth = 0;          // the width the tab was last wrapped to

const BUSY_DELAY_MS = 150;     // fast commands never flash the busy indicator
const NOTICE_MS = 6000;
const SCAN_POLL_MS = 1000;
const NARROW = window.matchMedia("(max-width: 1099px)");
const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)");

// ---------------------------------------------------------------- commands

/**
 * Queue `task` (an async function returning a new view, or null for none) behind any
 * command already running. A view it returns replaces the current one and is
 * rendered; an error keeps the current view and shows the message.
 */
function runCommand(task) {
  setInFlight(+1);
  queue = queue.then(async () => {
    try {
      const result = await task();
      if (result) applyView(result);
    } catch (error) {
      showToast(error.message || String(error), "error");
      if (view) render(view); // put back any control the player changed
    } finally {
      setInFlight(-1);
    }
  });
  return queue;
}

/** True while any command is queued or running. */
function isBusy() {
  return inFlight > 0;
}

/**
 * Count commands in flight. While one runs, every control that would start a
 * conflicting command is disabled (see syncDisabled), and the busy indicator shows
 * once the command has taken BUSY_DELAY_MS. Disabled controls also only look
 * disabled after that delay (style.css), so fast commands never flicker.
 */
function setInFlight(delta) {
  const wasBusy = inFlight > 0;
  inFlight += delta;
  const busy = inFlight > 0;
  if (busy && !wasBusy) focusBeforeBusy = document.activeElement;
  document.body.classList.toggle("is-busy", busy);
  syncDisabled();
  if (busy && busyTimer === null) {
    busyTimer = setTimeout(() => {
      els.busy.classList.add("is-visible");
      // Text in the live region, so screen readers announce it (visibility alone is not).
      els.busyText.textContent = "Working…";
    }, BUSY_DELAY_MS);
  } else if (!busy) {
    clearTimeout(busyTimer);
    busyTimer = null;
    els.busy.classList.remove("is-visible");
    els.busyText.textContent = "";
    restoreFocus();
  }
}

// Form controls are disabled for real; buttons use aria-disabled (and their handlers
// check isBusy()), because a disabled button would drop keyboard focus mid-command.
const BUSY_FORM_CONTROLS = [els.preset, els.tuning, els.frets, els.capo, els.openReach,
  els.barreReach, els.octave, els.part];
const BUSY_BUTTONS = [els.openButton, els.exportButton, els.emptyOpen, els.sampleButton,
  els.clearPins, els.popoverUnpin];

/** Enable or disable the controls from the busy state and the view (custom tuning only). */
function syncDisabled() {
  const busy = isBusy();
  const custom = Boolean(view && view.instrument.preset === null);
  for (const control of BUSY_FORM_CONTROLS) {
    control.disabled = busy || (control === els.tuning && !custom);
  }
  els.tuning.classList.toggle("is-fixed", !custom);
  const buttons = [...BUSY_BUTTONS, ...els.popoverRows.querySelectorAll("button")];
  for (const button of buttons) button.setAttribute("aria-disabled", busy ? "true" : "false");
}

/** After a command: if disabling a control took focus away, give it back. */
function restoreFocus() {
  const target = focusBeforeBusy;
  focusBeforeBusy = null;
  const lost = document.activeElement === null || document.activeElement === document.body;
  if (lost && target && target.isConnected && !target.disabled && !target.closest("[hidden]")) {
    target.focus({ preventScroll: true });
  }
}

/** A bridge result: a view, null (cancelled) or {error}; returns the view or null. */
function bridgeView(result) {
  if (result && typeof result.error === "string") throw new Error(result.error);
  return result || null;
}

/** Make `next` the current view: render it, show its notices, follow a running scan. */
function applyView(next) {
  view = next;
  // A scan that (re)starts may fail the same way as one the player dismissed: show it again.
  if (next.scan && next.scan.state === "running") dismissedScanError = "";
  render(view);
  for (const notice of next.notices || []) showToast(notice, "info");
  if (next.scan && next.scan.state === "running") startScanPolling();
}

// ---------------------------------------------------------------- render

/** Redraw the whole page from `v`. */
function render(v) {
  renderHeader(v);
  renderInstrument(v);
  renderMain(v);
  renderOriginal(v);
  renderProblems(v);
  renderStatus(v);
  renderScan(v.scan);
  if (!els.scannerDialog.hidden) fillScannerDialog(v);
  refreshPopover();
}

function renderHeader(v) {
  const doc = v.document;
  els.docName.textContent = doc ? doc.name : "";
  els.docName.title = doc ? doc.name : "";
  els.exportButton.disabled = !doc;
  if (!doc) closeExportMenu(false);
  els.originalToggle.hidden = !(doc && doc.has_original);
  els.originalToggle.setAttribute("aria-pressed", String(originalOpen && !els.originalToggle.hidden));
  els.originalToggle.textContent = originalOpen ? "Hide scan" : "Show scan";
  els.notationToggle.checked = Boolean(v.display && v.display.show_notation);
}

function renderInstrument(v) {
  const inst = v.instrument;
  fillPresetOptions(v.presets);
  els.preset.value = inst.preset === null ? "" : inst.preset;

  setField(els.tuning, inst.tuning_text);
  setField(els.frets, inst.frets);
  setField(els.capo, inst.capo);
  setField(els.openReach, inst.open_reach);
  setField(els.barreReach, inst.barre_reach);
  els.octave.value = inst.octave_shift === null ? "auto" : String(inst.octave_shift);

  const parts = v.document ? v.document.parts : [];
  els.partField.hidden = parts.length <= 1;
  fillPartOptions(parts);
  if (v.document) els.part.value = String(v.document.part);

  const pins = Object.keys(v.pins).length;
  els.clearPins.hidden = pins === 0;
  els.clearPins.textContent = `Clear all pins (${pins})`;
  syncDisabled();
}

/** Set an input from the view, unless the player is in the middle of editing it. */
function setField(input, value) {
  if (input === document.activeElement && input.dataset.dirty === "1") return;
  input.value = String(value);
  input.dataset.dirty = "0";
}

/** Rebuild the preset options only when the list changed (keeps an open select open). */
function fillPresetOptions(presets) {
  const signature = presets.map((p) => p.id + ":" + p.label).join("|");
  if (els.preset.dataset.signature === signature) return;
  els.preset.dataset.signature = signature;
  const options = presets.map((p) => new Option(p.label, p.id));
  options.push(new Option("Custom tuning", ""));
  els.preset.replaceChildren(...options);
}

function fillPartOptions(parts) {
  const signature = parts.join("|");
  if (els.part.dataset.signature === signature) return;
  els.part.dataset.signature = signature;
  els.part.replaceChildren(...parts.map((name, i) => new Option(name || `Part ${i + 1}`, String(i))));
}

function renderMain(v) {
  const hasScore = Boolean(v.document && v.score);
  els.emptyState.hidden = hasScore;
  els.tabScroll.hidden = !hasScore;
  drawTab();
}

/** Draw the tab at the current width (also called on resize). */
function drawTab() {
  if (!view || !view.score || els.tabScroll.hidden) {
    els.tab.replaceChildren();
    lastTabWidth = 0;
    return;
  }
  lastTabWidth = tabWidth();
  renderTab(els.tab, view.score, {
    width: lastTabWidth,
    onNoteClick: openPopover,
    selectedNoteId: popover ? popover.noteId : null,
    showNotation: Boolean(view.display && view.display.show_notation),
  });
}

/** The width the tab can use: the sheet's inner width. */
function tabWidth() {
  const style = getComputedStyle(els.tab);
  return els.tab.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
}

function renderOriginal(v) {
  const doc = v.document;
  const show = Boolean(originalOpen && doc && doc.has_original);
  els.originalPanel.hidden = !show;
  els.workspace.classList.toggle("with-original", show);
  if (!show) {
    els.originalBody.replaceChildren();
    originalKey = "";
    return;
  }
  // Rebuild only when another document was loaded, so the image or PDF does not reload on
  // every command. The revision (not the name) tells two scans of one file name apart.
  const key = String(doc.revision);
  if (key === originalKey) return;
  originalKey = key;
  if (doc.original_kind === "unsupported") {
    els.originalBody.replaceChildren(paragraph("This image type cannot be previewed here.", "muted"));
    return;
  }
  // The revision in the URL also keeps the browser from showing a cached older picture.
  const url = originalUrl() + "&rev=" + encodeURIComponent(key);
  let frame;
  if (doc.original_kind === "pdf") {
    frame = document.createElement("iframe");
    frame.title = "Original page";
  } else {
    frame = document.createElement("img");
    frame.alt = "Original page";
  }
  frame.src = url;
  els.originalBody.replaceChildren(frame);
}

function renderStatus(v) {
  const s = v.score && v.score.stats;
  els.statusScore.textContent = s
    ? `${s.notes} notes · ${s.placed} placed · cost ${s.cost.toFixed(1)} · solved in ${s.solve_ms} ms`
    : "";
  els.statusInstrument.textContent = instrumentSummary(v);
}

/** "Guitar · E2 A2 D3 G3 B3 E4 · capo 2" */
function instrumentSummary(v) {
  const inst = v.instrument;
  const preset = v.presets.find((p) => p.id === inst.preset);
  const parts = [preset ? preset.label : "Custom tuning", inst.tuning_text];
  if (inst.capo) parts.push(`capo ${inst.capo}`);
  return parts.join(" · ");
}

// ---------------------------------------------------------------- tab and popover

/** Open the popover for `note` (from tabview), anchored to its element. */
function openPopover(note) {
  if (popover && popover.noteId === note.id) {
    closePopover(true);
    return;
  }
  setSelected(popover ? popover.noteId : null, false);
  popover = { noteId: note.id };
  setSelected(note.id, true);
  els.popover.hidden = false;
  fillPopover();
  const first = els.popoverRows.querySelector("button") || els.popoverClose;
  first.focus({ preventScroll: true });
}

/** Close the popover; with `returnFocus`, focus goes back to the note that opened it. */
function closePopover(returnFocus) {
  if (!popover) return;
  const noteId = popover.noteId;
  popover = null;
  els.popover.hidden = true;
  setSelected(noteId, false);
  if (returnFocus) {
    const anchor = findNote(els.tab, noteId);
    if (anchor) anchor.focus({ preventScroll: true });
  }
}

/** Outline (or not) the drawn note on both staves; transient, so render() is not needed for it. */
function setSelected(noteId, selected) {
  if (noteId === null) return;
  for (const element of findNoteMarks(els.tab, noteId)) element.classList.toggle("is-selected", selected);
}

/** After a new view: refill the open popover from it, or close it if its note is gone. */
function refreshPopover() {
  if (!popover) return;
  if (!findInScore(popover.noteId)) {
    closePopover(false);
    return;
  }
  const hadFocus = els.popover.contains(document.activeElement);
  fillPopover();
  if (hadFocus) {
    const current = els.popoverRows.querySelector('[aria-current="true"]') || els.popoverClose;
    current.focus({ preventScroll: true });
  }
}

/** The note with `noteId` and its moment in the current view, or null. */
function findInScore(noteId) {
  if (!view || !view.score) return null;
  for (const moment of view.score.moments) {
    const note = moment.notes.find((n) => n.id === noteId);
    if (note) return { note, moment };
  }
  return null;
}

/** Fill the popover for the selected note from the current view, then place it. */
function fillPopover() {
  const { note, moment } = findInScore(popover.noteId);
  els.popoverTitle.textContent = note.name;
  els.popoverWhere.textContent = `bar ${moment.measure}, beat ${moment.beat}`;

  const flags = view.score.flags.filter((f) => f.note_ids.includes(note.id));
  els.popoverFlags.replaceChildren(...flags.map((f) => {
    const p = document.createElement("p");
    p.className = `popover-flag kind-${f.kind}`;
    const title = document.createElement("strong");
    title.textContent = f.title;
    p.append(title, document.createTextNode(` ${f.message}`));
    return p;
  }));

  els.popoverRows.replaceChildren(...note.alternatives.map((alt) => alternativeRow(note, alt)));
  els.popoverRows.hidden = note.alternatives.length === 0;
  els.popoverUnpin.hidden = !note.pinned;
  placePopover();
}

/** One "String 2, fret 5 · +0.2" row; clicking it pins the note there. */
function alternativeRow(note, alt) {
  const row = document.createElement("button");
  row.type = "button";
  row.className = "popover-row";
  const current = alt.current;
  const where = document.createElement("span");
  where.textContent = `String ${alt.string}, fret ${alt.fret}`;
  const cost = document.createElement("span");
  cost.className = current ? "tag" : "cost";
  cost.textContent = current ? "current" : formatExtra(alt.extra);
  row.append(where, cost);
  if (current) row.setAttribute("aria-current", "true");
  row.setAttribute("aria-disabled", isBusy() ? "true" : "false");
  row.addEventListener("click", () => {
    if (isBusy()) return; // visibly disabled meanwhile
    runCommand(() => post("/api/pin", { note_id: note.id, string: alt.string, fret: alt.fret }));
  });
  return row;
}

/** Extra cost with one decimal: "+0.2", or "same" when it rounds to nothing. */
function formatExtra(extra) {
  const text = extra.toFixed(1);
  return text === "0.0" || text === "-0.0" ? "same" : `+${text}`;
}

/** Put the popover under its note (or above it when there is no room below). */
function placePopover() {
  if (!popover) return;
  const anchor = findNote(els.tab, popover.noteId);
  if (!anchor) return;
  const a = anchor.getBoundingClientRect();
  const p = els.popover.getBoundingClientRect();
  const margin = 8;
  let left = a.left + a.width / 2 - p.width / 2;
  left = Math.max(margin, Math.min(left, window.innerWidth - p.width - margin));
  let top = a.bottom + 6;
  if (top + p.height > window.innerHeight - margin) top = Math.max(margin, a.top - p.height - 6);
  els.popover.style.left = `${Math.round(left)}px`;
  els.popover.style.top = `${Math.round(top)}px`;
}

// ---------------------------------------------------------------- problems

function renderProblems(v) {
  const score = v.score;
  els.flagsBadge.hidden = !(score && score.flags.length);
  els.flagsBadge.textContent = score ? String(score.flags.length) : "";
  // Red only when a note has no tab; a released held note is placed, so it is a warning.
  els.flagsBadge.classList.toggle("is-warning", Boolean(score && score.stats.unplaced === 0));
  if (!score) {
    els.flags.replaceChildren(paragraph("Open a piece to see its problems here.", "muted"));
    return;
  }
  const nodes = score.hints.map((hint) => paragraph(hint, "callout"));
  if (score.flags.length === 0) {
    nodes.push(paragraph("No problems found.", "muted"));
  } else {
    nodes.push(paragraph(problemSummary(score.stats, score.flags.length), "summary"));
    const list = document.createElement("ul");
    list.className = "flag-list";
    list.append(...score.flags.map(flagRow));
    nodes.push(list);
  }
  els.flags.replaceChildren(...nodes);
}

/** "1 note cannot be placed · 3 close calls" from the view's counts; never empty. */
function problemSummary(stats, flagCount) {
  const parts = [];
  if (stats.unplaced) parts.push(plural(stats.unplaced, "note cannot be placed", "notes cannot be placed"));
  if (stats.released) parts.push(plural(stats.released, "held note released", "held notes released"));
  if (stats.close_calls) parts.push(plural(stats.close_calls, "close call", "close calls"));
  if (parts.length === 0) parts.push(plural(flagCount, "problem", "problems"));
  return parts.join(" · ");
}

function plural(n, one, many) {
  return `${n} ${n === 1 ? one : many}`;
}

/** One problem: "Bar 4, beat 3", its title and message; clicking shows it in the tab. */
function flagRow(flag) {
  const item = document.createElement("li");
  const button = document.createElement("button");
  button.type = "button";
  button.className = `flag-row kind-${flag.kind}`;
  const head = document.createElement("span");
  head.className = "flag-head";
  const where = document.createElement("span");
  where.className = "flag-where";
  where.textContent = `Bar ${flag.measure}, beat ${flag.beat}`;
  const title = document.createElement("span");
  title.className = "flag-title";
  title.textContent = flag.title;
  head.append(where, title);
  const message = document.createElement("span");
  message.className = "flag-message";
  message.textContent = flag.message;
  button.append(head, message);
  button.addEventListener("click", () => showMoment(flag.moment));
  item.append(button);
  return item;
}

/** Scroll moment `index` into view and flash its column once. */
function showMoment(index) {
  if (NARROW.matches) setDrawer(null);
  const band = findMoment(els.tab, index);
  if (!band) return;
  band.scrollIntoView({ block: "center", inline: "nearest", behavior: REDUCED_MOTION.matches ? "auto" : "smooth" });
  band.classList.remove("is-pulsing");
  // Next frame, so removing and re-adding the class restarts the animation.
  requestAnimationFrame(() => band.classList.add("is-pulsing"));
  band.addEventListener("animationend", () => band.classList.remove("is-pulsing"), { once: true });
}

function paragraph(text, className) {
  const p = document.createElement("p");
  p.className = className;
  p.textContent = text;
  return p;
}

// ---------------------------------------------------------------- scanning

/** Show the scan banner or the scan error panel for `scan` ({state, message, file}). */
function renderScan(scan) {
  const running = scan.state === "running";
  els.scanBanner.hidden = !running;
  if (running) {
    els.scanFile.textContent = `Scanning ${scan.file}…`;
    els.scanMessage.textContent = scan.message;
  }
  const errorKey = `${scan.file}\n${scan.message}`;
  const showError = scan.state === "error" && errorKey !== dismissedScanError;
  els.scanError.hidden = !showError;
  if (showError) {
    // The first line is the sentence for the player; any further lines are the scanner's output.
    const [lead, ...details] = scan.message.split("\n");
    els.scanErrorLead.textContent = lead;
    els.scanErrorText.textContent = details.join("\n");
    els.scanErrorText.hidden = details.length === 0;
  }
  els.scanError.dataset.key = errorKey;
}

/** Poll GET /api/scan every second while a scan runs; fetch the full view when it ends. */
function startScanPolling() {
  if (scanTimer !== null) return;
  scanTimer = setInterval(pollScan, SCAN_POLL_MS);
}

function stopScanPolling() {
  clearInterval(scanTimer);
  scanTimer = null;
}

/**
 * One poll. While the scan runs, update the banner. Once it has ended, fetch the full
 * view; polling stops only when that view has arrived, so a failed fetch is retried
 * on the next tick instead of leaving the "Scanning…" banner up for good.
 */
async function pollScan() {
  if (scanRefreshing) return;
  let scan;
  try {
    scan = await scanStatus();
  } catch {
    return; // a missed poll is retried a second later
  }
  if (scan.state === "running") {
    renderScan(scan);
    return;
  }
  scanRefreshing = true;
  runCommand(async () => {
    try {
      const next = await getState();
      stopScanPolling(); // applyView starts it again if another scan is running
      return next;
    } catch {
      return null; // retried quietly on the next tick, like a missed poll
    } finally {
      scanRefreshing = false;
    }
  });
}

// ---------------------------------------------------------------- scanner dialog

function openScannerDialog() {
  closePopover(false);
  els.scannerDialog.hidden = false;
  fillScannerDialog(view);
  els.scannerClose.focus();
}

function closeScannerDialog() {
  if (els.scannerDialog.hidden) return;
  els.scannerDialog.hidden = true;
  els.scannerButton.focus();
}

function fillScannerDialog(v) {
  const scanner = v.scanner;
  els.scannerDot.classList.toggle("is-found", scanner.found);
  els.scannerFound.textContent = scanner.found ? "Audiveris found" : "Audiveris not found";
  els.scannerPath.textContent = scanner.path || (scanner.found ? "Found automatically" : "");
  els.scannerPath.hidden = !els.scannerPath.textContent;
  els.scannerPath.classList.toggle("is-path", Boolean(scanner.path));
  const url = httpsUrl(scanner.download_url);
  els.scannerLinkLine.hidden = url === null;
  if (url !== null) els.scannerLink.href = url;
  else els.scannerLink.removeAttribute("href");
  const hasBridge = bridge() !== null;
  els.scannerChoose.hidden = !hasBridge;
  els.scannerDesktopOnly.hidden = hasBridge;
}

function chooseScanner() {
  const api = bridge();
  if (!api) return;
  runCommand(async () => bridgeView(await api.choose_scanner()));
}

/** `value` if it is an https URL, else null (the link is then not shown at all). */
function httpsUrl(value) {
  try {
    return new URL(value).protocol === "https:" ? value : null;
  } catch {
    return null;
  }
}

/** In the desktop window, links open in the player's browser through the bridge. */
function openDownloadLink(event) {
  const api = bridge();
  const url = httpsUrl(els.scannerLink.getAttribute("href"));
  // Without a usable bridge method the browser follows the link itself (new tab).
  if (!api || typeof api.open_external !== "function" || url === null) return;
  let pending;
  try {
    pending = api.open_external(url);
  } catch {
    return; // the bridge failed at once: fall back to the plain link
  }
  event.preventDefault();
  Promise.resolve(pending).then((result) => {
    if (result && typeof result.error === "string") showToast(result.error, "error");
  }, (error) => showToast(error.message || String(error), "error"));
}

// ---------------------------------------------------------------- export menu

function openExportMenu(focusFirst) {
  if (els.exportButton.disabled || isBusy()) return;
  els.exportMenu.hidden = false;
  els.exportButton.setAttribute("aria-expanded", "true");
  if (focusFirst) menuItems()[0].focus();
}

function closeExportMenu(returnFocus) {
  if (els.exportMenu.hidden) return;
  els.exportMenu.hidden = true;
  els.exportButton.setAttribute("aria-expanded", "false");
  if (returnFocus) els.exportButton.focus();
}

function menuItems() {
  return [...els.exportMenu.querySelectorAll('[role="menuitem"]')];
}

/** Arrow keys move through the menu; Escape and Tab close it. */
function onMenuKey(event) {
  const items = menuItems();
  const at = items.indexOf(document.activeElement);
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const step = event.key === "ArrowDown" ? 1 : -1;
    items[(at + step + items.length) % items.length].focus();
  } else if (event.key === "Home" || event.key === "End") {
    event.preventDefault();
    items[event.key === "Home" ? 0 : items.length - 1].focus();
  } else if (event.key === "Tab") {
    closeExportMenu(false);
  }
}

/** Export as `fmt`: a native save dialog in the desktop window, a download otherwise. */
function exportAs(fmt) {
  closeExportMenu(true);
  if (!view || !view.document || isBusy()) return;
  const api = bridge();
  if (!api) {
    els.downloadLink.href = exportUrl(fmt);
    els.downloadLink.click();
    return;
  }
  runCommand(async () => {
    const result = await api.save_dialog(fmt);
    if (result && typeof result.error === "string") throw new Error(result.error);
    if (result && result.saved) showToast(`Saved ${result.saved}`, "info");
    return null;
  });
}

// ---------------------------------------------------------------- opening files

/** Open…: the native dialog in the desktop window, the file picker otherwise. */
function openFile() {
  if (isBusy()) return;
  const api = bridge();
  if (api) {
    runCommand(async () => bridgeView(await api.open_dialog()));
  } else {
    els.fileInput.click(); // must happen inside the click, so it is not queued
  }
}

function openSample() {
  if (isBusy()) return;
  runCommand(() => post("/api/open-sample"));
}

function openUploaded(file) {
  if (!file) return;
  closePopover(false);
  runCommand(() => uploadFile(file));
}

/** Dropping a file anywhere on the window opens it. */
function wireDragAndDrop() {
  const hasFiles = (event) => event.dataTransfer && [...event.dataTransfer.types].includes("Files");
  window.addEventListener("dragover", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    els.dropHint.hidden = false;
  });
  window.addEventListener("dragleave", (event) => {
    if (event.relatedTarget === null) els.dropHint.hidden = true;
  });
  window.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    els.dropHint.hidden = true;
    openUploaded(event.dataTransfer.files[0]);
  });
}

// ---------------------------------------------------------------- toasts

/**
 * A message in the corner: "info" fades after a few seconds, "error" stays until closed.
 * `action` ({label, run}) adds a button that closes the toast and calls run().
 */
function showToast(message, kind, action = null) {
  const toast = document.createElement("div");
  toast.className = `toast toast-${kind}`;
  toast.setAttribute("role", kind === "error" ? "alert" : "status");
  const text = document.createElement("p");
  text.textContent = message;
  const close = document.createElement("button");
  close.type = "button";
  close.className = "icon-button";
  close.setAttribute("aria-label", "Dismiss");
  close.append(crossIcon());
  close.addEventListener("click", () => toast.remove());
  toast.append(text);
  if (action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button";
    button.textContent = action.label;
    button.addEventListener("click", () => {
      toast.remove();
      action.run();
    });
    toast.append(button);
  }
  toast.append(close);
  els.toasts.append(toast);
  if (kind !== "error") {
    setTimeout(() => {
      toast.classList.add("is-leaving");
      setTimeout(() => toast.remove(), 400);
    }, NOTICE_MS);
  }
}

function crossIcon() {
  const ns = "http://www.w3.org/2000/svg";
  const icon = document.createElementNS(ns, "svg");
  icon.setAttribute("viewBox", "0 0 16 16");
  icon.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", "M4 4l8 8M12 4l-8 8");
  icon.append(path);
  return icon;
}

// ---------------------------------------------------------------- instrument form

/** Send one changed instrument field; the reply re-renders the form. */
function sendInstrument(field, value) {
  runCommand(() => post("/api/instrument", { [field]: value }));
}

/** Commit a text or number field if the player changed it (on change or Enter). */
function commitField(field, input) {
  if (input.dataset.dirty !== "1") return;
  input.dataset.dirty = "0";
  if (field === "tuning") {
    sendInstrument(field, input.value.trim());
    return;
  }
  const number = Number(input.value);
  // A non-number goes to the server as typed, so its own message explains the problem.
  sendInstrument(field, Number.isInteger(number) && input.value.trim() !== "" ? number : input.value);
}

function wireInstrumentForm() {
  els.form.addEventListener("submit", (event) => event.preventDefault());
  els.preset.addEventListener("change", () => {
    sendInstrument("preset", els.preset.value === "" ? null : els.preset.value);
  });
  els.octave.addEventListener("change", () => {
    sendInstrument("octave_shift", els.octave.value === "auto" ? null : Number(els.octave.value));
  });
  els.part.addEventListener("change", () => {
    closePopover(false);
    sendInstrument("part", Number(els.part.value));
  });
  for (const [field, input] of Object.entries(TEXT_FIELDS)) {
    input.addEventListener("input", () => { input.dataset.dirty = "1"; });
    input.addEventListener("change", () => commitField(field, input));
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        commitField(field, input);
      } else if (event.key === "Escape" && input.dataset.dirty === "1") {
        input.dataset.dirty = "0";
        if (view) render(view); // undo the edit
      }
    });
  }
  els.clearPins.addEventListener("click", () => {
    if (!isBusy()) runCommand(() => post("/api/clear-pins"));
  });
}

// ---------------------------------------------------------------- panels (narrow windows)

/** Under 1100 px the side panels are drawers; `which` is "instrument", "flags" or null. */
function setDrawer(which) {
  document.body.classList.toggle("show-instrument", which === "instrument");
  document.body.classList.toggle("show-flags", which === "flags");
  els.instrumentToggle.setAttribute("aria-expanded", String(which === "instrument"));
  els.flagsToggle.setAttribute("aria-expanded", String(which === "flags"));
}

function toggleDrawer(which, toggle) {
  const open = toggle.getAttribute("aria-expanded") === "true";
  setDrawer(open ? null : which);
}

// ---------------------------------------------------------------- wiring

/** Escape closes the innermost transient thing: popover, menu, dialog, then a drawer. */
function onEscape() {
  if (popover) {
    closePopover(true);
  } else if (!els.exportMenu.hidden) {
    closeExportMenu(true);
  } else if (!els.scannerDialog.hidden) {
    closeScannerDialog();
  } else if (document.body.classList.contains("show-instrument")) {
    setDrawer(null);
    els.instrumentToggle.focus();
  } else if (document.body.classList.contains("show-flags")) {
    setDrawer(null);
    els.flagsToggle.focus();
  }
}

/** A click outside the popover or the menu closes it. */
function onDocumentClick(event) {
  const target = event.target;
  if (popover && !els.popover.contains(target)) closePopover(false);
  if (!els.exportMenu.hidden && !els.exportMenu.contains(target) && !els.exportButton.contains(target)) {
    closeExportMenu(false);
  }
}

function wire() {
  els.openButton.addEventListener("click", openFile);
  els.emptyOpen.addEventListener("click", openFile);
  els.sampleButton.addEventListener("click", openSample);
  els.fileInput.addEventListener("change", () => {
    const file = els.fileInput.files[0];
    els.fileInput.value = "";
    openUploaded(file);
  });

  els.exportButton.addEventListener("click", (event) => {
    // detail 0: activated by Enter or Space, so move into the menu as ArrowDown does.
    if (els.exportMenu.hidden) openExportMenu(event.detail === 0);
    else closeExportMenu(false);
  });
  els.exportButton.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      openExportMenu(true);
    }
  });
  els.exportMenu.addEventListener("keydown", onMenuKey);
  for (const item of menuItems()) {
    item.addEventListener("click", () => exportAs(item.dataset.format));
  }

  els.originalToggle.addEventListener("click", () => {
    originalOpen = !originalOpen;
    if (view) render(view);
  });
  // Always usable (even while a command runs: it queues). The reply's view sets it back
  // if the server refused; a failed command re-renders the old view, which does the same.
  els.notationToggle.addEventListener("change", () => {
    const show = els.notationToggle.checked;
    runCommand(() => post("/api/display", { show_notation: show }));
  });
  els.instrumentToggle.addEventListener("click", () => toggleDrawer("instrument", els.instrumentToggle));
  els.flagsToggle.addEventListener("click", () => toggleDrawer("flags", els.flagsToggle));
  NARROW.addEventListener("change", () => setDrawer(null));

  wireInstrumentForm();

  els.popoverClose.addEventListener("click", () => closePopover(true));
  els.popoverUnpin.addEventListener("click", () => {
    if (popover && !isBusy()) runCommand(() => post("/api/unpin", { note_id: popover.noteId }));
  });

  els.scannerButton.addEventListener("click", openScannerDialog);
  els.scannerClose.addEventListener("click", closeScannerDialog);
  els.scannerChoose.addEventListener("click", chooseScanner);
  els.scannerLink.addEventListener("click", openDownloadLink);

  els.scanErrorDismiss.addEventListener("click", () => {
    dismissedScanError = els.scanError.dataset.key || "";
    els.scanError.hidden = true;
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") onEscape();
  });
  document.addEventListener("click", onDocumentClick);
  els.tabScroll.addEventListener("scroll", placePopover, { passive: true });
  window.addEventListener("resize", placePopover);

  // Re-wrap the tab when its width changes (window resize, panels opening or closing).
  new ResizeObserver(() => {
    requestAnimationFrame(() => {
      if (view && view.score && Math.abs(tabWidth() - lastTabWidth) >= 1) {
        drawTab();
        placePopover();
      }
    });
  }).observe(els.tab);

  // The desktop bridge arrives after load; redraw what depends on it.
  window.addEventListener("pywebviewready", () => { if (view) render(view); });

  wireDragAndDrop();
}

// ---------------------------------------------------------------- start

/**
 * Fetch the first view. If that fails there is no view to render, so show the empty
 * state (its buttons work without one) and an error with a "Try again" button.
 */
function loadFirstView() {
  runCommand(async () => {
    try {
      return await getState();
    } catch (error) {
      if (!view) {
        els.emptyState.hidden = false;
        els.tabScroll.hidden = true;
      }
      showToast(error.message || String(error), "error", { label: "Try again", run: loadFirstView });
      return null;
    }
  });
}

wire();
loadFirstView();
