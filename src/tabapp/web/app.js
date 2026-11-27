// app.js — the page's behaviour: holds the latest view, wires the controls, runs
// commands, and redraws everything through render(view).
//
// Rules this file keeps (see the module sections below):
//   * The server decides everything shown; this file only formats what the view says.
//   * render(view) is the one function that redraws the page from a view. Only
//     transient things change the screen outside it: the note popover, the export
//     menu, the scanner and MuseScore dialogs, toasts, the busy indicator, the drop
//     hint, and the scan and MuseScore banners between two views (from polling).
//   * Commands run one at a time (a queue). Each returns a new view, which replaces
//     the old one and is rendered. A failed command keeps the old view and shows
//     the server's message in a toast that stays until dismissed.
//   * Text from the view (file names, messages) only ever goes into textContent.
//
// Sections: elements · state · commands · render · tab and popover · corrections ·
// problems · scanning · scanner dialog · editing in MuseScore · export menu · opening
// files · toasts · instrument form · panels · wiring · start.

import { bridge, exportUrl, externalStatus, getState, originalUrl, post, scanStatus, uploadFile } from "./api.js";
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
  externalBanner: byId("external-banner"),
  externalSpinner: byId("external-spinner"),
  externalMessage: byId("external-message"),
  externalWaiting: byId("external-waiting"),
  externalLoad: byId("external-load"),
  externalDone: byId("external-done"),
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
  musicPanel: byId("music-panel"),
  musicForm: byId("music-form"),
  editLocked: byId("edit-locked"),
  fixLocked: byId("fix-locked"),
  musescoreButton: byId("musescore-button"),
  clefSelect: byId("clef-select"),
  clefHint: byId("clef-hint"),
  keySelect: byId("key-select"),
  undoButton: byId("undo-button"),
  redoButton: byId("redo-button"),
  editCount: byId("edit-count"),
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
  fixNote: byId("fix-note"),
  fixUp: byId("fix-up"),
  fixDown: byId("fix-down"),
  fixOctaveUp: byId("fix-octave-up"),
  fixOctaveDown: byId("fix-octave-down"),
  fixSharp: byId("fix-sharp"),
  fixFlat: byId("fix-flat"),
  fixNatural: byId("fix-natural"),
  fixNone: byId("fix-none"),
  fixAddAbove: byId("fix-add-above"),
  fixAddBelow: byId("fix-add-below"),
  fixDelete: byId("fix-delete"),
  scannerDialog: byId("scanner-dialog"),
  scannerEngine: byId("scanner-engine"),
  scannerPrograms: byId("scanner-programs"),
  scannerDesktopOnly: byId("scanner-desktop-only"),
  scannerClose: byId("scanner-close"),
  musescoreDialog: byId("musescore-dialog"),
  musescoreDot: byId("musescore-dot"),
  musescoreFound: byId("musescore-found"),
  musescorePath: byId("musescore-path"),
  musescoreLink: byId("musescore-link"),
  musescoreLinkLine: byId("musescore-link-line"),
  musescoreChoose: byId("musescore-choose"),
  musescoreDesktopOnly: byId("musescore-desktop-only"),
  musescoreClose: byId("musescore-close"),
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
let externalPolling = false;   // the MuseScore hand-off is being followed
let externalTimer = null;      // the one timer of that polling (a chain of timeouts)
let externalStarting = false;  // "Edit in MuseScore…" was sent and has not answered yet
let focusBeforeBusy = null;    // where focus was when controls were disabled
let lastTabWidth = 0;          // the width the tab was last wrapped to

const BUSY_DELAY_MS = 150;     // fast commands never flash the busy indicator
const NOTICE_MS = 6000;
const SCAN_POLL_MS = 1000;
const EXTERNAL_POLL_MS = 2000;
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
      if (error.stale) {
        // The music changed since this view was drawn (a scan result arrived, say): draw
        // what is there now, so the next command names the right notes.
        try {
          applyView(await getState());
        } catch {
          if (view) render(view);
        }
      } else if (view) {
        render(view); // put back any control the player changed
      }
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
  els.barreReach, els.octave, els.part, els.clefSelect, els.keySelect];
const FIX_BUTTONS = [els.fixUp, els.fixDown, els.fixOctaveUp, els.fixOctaveDown, els.fixSharp, els.fixFlat,
  els.fixNatural, els.fixNone, els.fixAddAbove, els.fixAddBelow, els.fixDelete];
const ACCIDENTAL_BUTTONS = [els.fixSharp, els.fixFlat, els.fixNatural, els.fixNone];
const BUSY_BUTTONS = [els.openButton, els.exportButton, els.emptyOpen, els.sampleButton,
  els.clearPins, els.popoverUnpin, els.externalLoad, els.externalDone];
// Disabled while busy AND while MuseScore has the piece (edits.locked).
const LOCKED_SELECTS = [els.clefSelect, els.keySelect];

/** Enable or disable the controls from the busy state and the view (custom tuning, history). */
function syncDisabled() {
  const busy = isBusy();
  const custom = Boolean(view && view.instrument.preset === null);
  for (const control of BUSY_FORM_CONTROLS) {
    control.disabled = busy || (control === els.tuning && !custom);
  }
  els.tuning.classList.toggle("is-fixed", !custom);
  const buttons = [...BUSY_BUTTONS, ...els.popoverRows.querySelectorAll("button")];
  for (const button of buttons) button.setAttribute("aria-disabled", busy ? "true" : "false");
  const edits = view ? view.edits : null;
  // While MuseScore has the piece, the corrections wait (the view says why).
  const locked = editsLocked();
  const reason = locked ? edits.locked_reason : "";
  for (const control of LOCKED_SELECTS) {
    control.disabled = busy || locked;
    control.title = reason;
  }
  for (const button of FIX_BUTTONS) {
    button.setAttribute("aria-disabled", String(busy || locked));
    button.title = reason;
  }
  els.undoButton.setAttribute("aria-disabled", String(busy || locked || !(edits && edits.can_undo)));
  els.redoButton.setAttribute("aria-disabled", String(busy || locked || !(edits && edits.can_redo)));
  els.undoButton.title = els.redoButton.title = reason;
  for (const hint of [els.editLocked, els.fixLocked]) {
    hint.textContent = reason;
    hint.hidden = !locked;
  }
  const external = view ? view.external : null;
  const handOff = externalStarting || Boolean(external && external.state !== "idle");
  els.musescoreButton.setAttribute("aria-disabled", String(busy || handOff));
}

/** True while MuseScore has the piece: no corrections, undo or redo (the server refuses them too). */
function editsLocked() {
  return Boolean(view && view.edits && view.edits.locked);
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
  const before = view && view.document ? view.document.id : null;
  const after = next.document ? next.document.id : null;
  if (before !== after) {
    // Another piece: its note ids mean other notes. Keyboard corrections still waiting
    // were made for the old one (they check documentId when they run).
    closePopover(false);
  }
  view = next;
  // A scan that (re)starts may fail the same way as one the player dismissed: show it again.
  if (next.scan && next.scan.state === "running") dismissedScanError = "";
  render(view);
  if (next.focus_only && typeof next.focus_note === "number") {
    // After a delete: keyboard focus to the neighbour the server chose, popover closed.
    const neighbour = findNote(els.tab, next.focus_note);
    if (neighbour) neighbour.focus({ preventScroll: true });
  }
  for (const notice of next.notices || []) showToast(notice, "info");
  if (next.scan && next.scan.state === "running") startScanPolling();
  if (next.external && next.external.state !== "idle") startExternalPolling(EXTERNAL_POLL_MS);
  else stopExternalPolling();
}

// ---------------------------------------------------------------- render

/** Redraw the whole page from `v`. */
function render(v) {
  renderHeader(v);
  renderInstrument(v);
  renderMusic(v);
  renderMain(v);
  renderOriginal(v);
  renderProblems(v);
  renderStatus(v);
  renderScan(v.scan);
  renderExternal(v.external);
  if (!els.scannerDialog.hidden) fillScannerDialog(v);
  if (!els.musescoreDialog.hidden) fillMuseScoreDialog(v);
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

/**
 * The Music section, shown with a document: clef and key signature as the view says (only
 * when the piece can be corrected here), undo/redo and the count, and Edit in MuseScore.
 */
function renderMusic(v) {
  const notation = v.document && v.score ? v.score.notation : null;
  els.musicPanel.hidden = !v.document;
  els.musicForm.hidden = notation === null;
  els.musescoreButton.disabled = !v.document;
  if (notation !== null) {
    fillChoices(els.clefSelect, notation.clef_choices.map((c) => [c.id, c.label]), notation.clef_choice);
    fillChoices(els.keySelect, notation.key_choices.map((c) => [String(c.fifths), c.label]), String(notation.key));
  }
  els.clefHint.textContent = notation && notation.clef_hint ? notation.clef_hint : "";
  els.clefHint.hidden = !els.clefHint.textContent;
  const count = v.edits ? v.edits.count : 0;
  els.editCount.textContent = count > 0 ? plural(count, "correction", "corrections") : "";
  syncDisabled();
}

/**
 * Fill a select with `choices` ([value, label]) and select `current`. When `current` is
 * none of them (a clef the choices do not have, or none in the file), a disabled first
 * option "As in the file" stands for it. Rebuilt only when something changed.
 */
function fillChoices(select, choices, current) {
  const known = choices.some(([value]) => value === current);
  const signature = choices.map(([value, label]) => value + ":" + label).join("|") + (known ? "" : "|other");
  if (select.dataset.signature !== signature) {
    select.dataset.signature = signature;
    const options = choices.map(([value, label]) => new Option(label, value));
    if (!known) {
      const other = new Option("As in the file", current);
      other.disabled = true;
      options.unshift(other);
    }
    select.replaceChildren(...options);
  }
  select.value = current;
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
  // every command (corrections included). The revision the document was opened at (not
  // the name) tells two scans of one file name apart.
  const key = String(doc.original_revision);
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
  const active = document.activeElement;
  const hadFocus = els.popover.contains(active);
  fillPopover();
  if (!hadFocus) return;
  // The "Fix this note" buttons stay in place, so focus stays on the one just used (the
  // keyboard keeps working); a rebuilt alternative row hands focus to the current spot.
  if (active.isConnected && els.popover.contains(active) && !active.closest("[hidden]")) {
    active.focus({ preventScroll: true });
    return;
  }
  const current = els.popoverRows.querySelector('[aria-current="true"]') || els.popoverClose;
  current.focus({ preventScroll: true });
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
  fillFixNote(note);
  placePopover();
}

/** "Fix this note": shown when the piece can be corrected; the printed accidental is pressed. */
function fillFixNote(note) {
  els.fixNote.hidden = !view.score.notation;
  const printed = note.notation ? note.notation.accidental : null;
  for (const button of ACCIDENTAL_BUTTONS) {
    const value = button.dataset.accidental || null;
    button.setAttribute("aria-pressed", String(value === printed));
  }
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
    runCommand(() => post("/api/pin", withRevision({ note_id: note.id, string: alt.string, fret: alt.fret })));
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

// ---------------------------------------------------------------- corrections

/**
 * Send one correction ({op, ...}, see POST /api/edit) through the command queue. The
 * reply's focus_note says which note the popover follows; the server decides the rest.
 */
function correct(body) {
  if (!view || !view.document || isBusy() || editsLocked()) return;
  runCommand(async () => followFocus(await post("/api/edit", withRevision(body))));
}

/** `body` with the revision of the music this view shows, so a stale command is refused. */
function withRevision(body = {}) {
  return view && view.document ? { ...body, revision: view.document.revision } : body;
}

/** The id of the open document (another piece means other notes), or null. */
function documentId() {
  return view && view.document ? view.document.id : null;
}

let keyWaiting = false; // a keyboard command is queued and has not started yet

/**
 * Queue a command typed on the keyboard. At most one waits behind a running command
 * (extras are dropped, so a held key cannot pile up edits); it is dropped when another
 * document opened meanwhile, and `task` runs with the view as it is by then.
 */
function queueKey(task) {
  if (keyWaiting) return;
  keyWaiting = true;
  const forDocument = documentId();
  runCommand(async () => {
    keyWaiting = false;
    if (documentId() !== forDocument) return null;
    return task();
  });
}

/**
 * A correction of the note whose popover is open. From a button it is refused while a
 * command runs (the button looks disabled); from the keyboard (`queued`) it waits its
 * turn (see queueKey) and names the note the popover shows by then.
 */
function correctNote(body, queued = false) {
  if (!popover || !view || editsLocked()) return;
  const send = async () => {
    if (!popover) return null; // closed while waiting
    return followFocus(await post("/api/edit", withRevision({ ...body, note_id: popover.noteId })));
  };
  if (queued) queueKey(send);
  else if (!isBusy()) runCommand(send);
}

/**
 * Undo (or redo, `which` = "redo"). A click on the disabled button does nothing; from the
 * keyboard (`queued`) it waits its turn and is checked when it runs.
 */
function stepHistory(which, queued = false) {
  if (editsLocked()) return;
  const possible = () => Boolean(view && (which === "undo" ? view.edits.can_undo : view.edits.can_redo));
  const send = async () => {
    if (!possible()) return null;
    return followFocus(await (which === "undo" ? post("/api/undo", withRevision()) : post("/api/redo", withRevision())));
  };
  if (queued) {
    queueKey(send);
    return;
  }
  if (isBusy() || !possible()) return;
  runCommand(send);
}

const undo = (queued) => stepHistory("undo", queued === true);
const redo = (queued) => stepHistory("redo", queued === true);

/**
 * Before `next` is rendered: the open popover moves to the note `next.focus_note` names
 * (ids can change when a note is added or deleted), or closes when it names none. If focus
 * was in the closing popover, it goes to the tab, so the keyboard is not lost.
 */
function followFocus(next) {
  if (!popover) return next;
  if (typeof next.focus_note === "number" && !next.focus_only) {
    setSelected(popover.noteId, false);
    popover.noteId = next.focus_note;
    return next;
  }
  const hadFocus = els.popover.contains(document.activeElement);
  closePopover(false);
  if (hadFocus) els.tab.focus({ preventScroll: true });
  return next;
}

/** True when keys typed now belong to a text box (so shortcuts must leave them alone). */
function inTextField(element) {
  if (!element) return false;
  if (element.isContentEditable || element.tagName === "TEXTAREA") return true;
  return element.tagName === "INPUT" && !["checkbox", "radio", "button", "submit", "reset"].includes(element.type);
}

/** In the open popover: ArrowUp/ArrowDown move the note a step (with Shift an octave), Delete deletes it. */
function onPopoverKey(event) {
  if (!popover || els.fixNote.hidden || editsLocked() || inTextField(event.target)) return;
  if (event.ctrlKey || event.altKey || event.metaKey) return;
  if (event.key === "ArrowUp" || event.key === "ArrowDown") {
    event.preventDefault();
    if (event.repeat) return; // a held key moves the note once, not once per repeat
    const step = event.key === "ArrowUp" ? 1 : -1;
    correctNote({ op: "move", steps: event.shiftKey ? step * 7 : step }, true);
  } else if (event.key === "Delete") {
    event.preventDefault();
    if (event.repeat) return;
    correctNote({ op: "delete" }, true);
  }
}

/** Ctrl+Z undoes; Ctrl+Y and Ctrl+Shift+Z redo; not while typing in a text field. */
function onHistoryKey(event) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey || inTextField(document.activeElement)) return;
  if (editsLocked()) return; // the browser's own Ctrl+Z is left alone too
  const key = event.key.toLowerCase();
  if (key === "z" && !event.shiftKey) {
    event.preventDefault();
    if (!event.repeat) undo(true);
  } else if (key === "y" || (key === "z" && event.shiftKey)) {
    event.preventDefault();
    if (!event.repeat) redo(true);
  }
}

function wireCorrections() {
  const moves = [[els.fixUp, 1], [els.fixDown, -1], [els.fixOctaveUp, 7], [els.fixOctaveDown, -7]];
  for (const [button, steps] of moves) {
    button.addEventListener("click", () => correctNote({ op: "move", steps }));
  }
  for (const button of ACCIDENTAL_BUTTONS) {
    button.addEventListener("click", () => correctNote({ op: "accidental", accidental: button.dataset.accidental || null }));
  }
  els.fixAddAbove.addEventListener("click", () => correctNote({ op: "add", direction: "above" }));
  els.fixAddBelow.addEventListener("click", () => correctNote({ op: "add", direction: "below" }));
  els.fixDelete.addEventListener("click", () => correctNote({ op: "delete" }));
  els.popover.addEventListener("keydown", onPopoverKey);

  els.clefSelect.addEventListener("change", () => correct({ op: "clef", clef: els.clefSelect.value }));
  els.keySelect.addEventListener("change", () => correct({ op: "key", fifths: Number(els.keySelect.value) }));
  els.undoButton.addEventListener("click", undo);
  els.redoButton.addEventListener("click", redo);
  document.addEventListener("keydown", onHistoryKey);
}

// ---------------------------------------------------------------- problems

function renderProblems(v) {
  const score = v.score;
  // Hints alone (bars of a scan that do not add up, say) show the badge too, as "!".
  els.flagsBadge.hidden = !(score && (score.flags.length || score.hints.length));
  els.flagsBadge.textContent = score ? (score.flags.length ? String(score.flags.length) : "!") : "";
  // Red only when a note has no tab; a released held note is placed, so it is a warning.
  els.flagsBadge.classList.toggle("is-warning", Boolean(score && score.stats.unplaced === 0));
  if (!score) {
    els.flags.replaceChildren(paragraph("Open a piece to see its problems here.", "muted"));
    return;
  }
  const nodes = score.hints.map((hint) => paragraph(hint, "callout"));
  if (score.flags.length === 0) {
    // After a hint, "No problems found." would contradict it: the hint IS a problem.
    nodes.push(paragraph(score.hints.length ? "No fingering problems found." : "No problems found.", "muted"));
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
  closeMuseScoreDialog(false); // one dialog at a time
  els.scannerDialog.hidden = false;
  fillScannerDialog(view);
  els.scannerClose.focus();
}

/** Close the scanner dialog; with `returnFocus` (the default) focus goes back to its button. */
function closeScannerDialog(returnFocus = true) {
  if (els.scannerDialog.hidden) return;
  els.scannerDialog.hidden = true;
  if (returnFocus) els.scannerButton.focus();
}

/** The setting and one block per scanning program, all from the view (texts included). */
function fillScannerDialog(v) {
  const scanner = v.scanner;
  fillChoices(els.scannerEngine, scanner.choices.map((c) => [c.id, c.label]), scanner.engine);
  const hasBridge = bridge() !== null;
  // Rebuilt on every view: keep the keyboard focus on the same program's button.
  const focused = document.activeElement && els.scannerPrograms.contains(document.activeElement)
    ? document.activeElement.dataset.engine : null;
  els.scannerPrograms.replaceChildren(...scanner.programs.map((p) => scannerProgram(p, hasBridge)));
  if (focused) {
    const again = els.scannerPrograms.querySelector(`button[data-engine="${CSS.escape(focused)}"]`);
    if (again) again.focus();
  }
  els.scannerDesktopOnly.hidden = hasBridge;
}

/** One program of the Scanner dialog: found or not, where, what it is for, its link and button. */
function scannerProgram(program, hasBridge) {
  const block = document.createElement("section");
  block.className = "scanner-program";
  const status = paragraph("", "scanner-status");
  const dot = document.createElement("span");
  dot.className = program.found ? "dot is-found" : "dot";
  dot.setAttribute("aria-hidden", "true");
  const found = document.createElement("span");
  found.textContent = program.status;
  status.append(dot, found);
  block.append(status);
  if (program.location) {
    block.append(paragraph(program.location, program.path ? "scanner-path is-path" : "scanner-path"));
  }
  block.append(paragraph(program.about, "help"));
  const actions = paragraph("", "scanner-actions");
  const url = httpsUrl(program.download_url);
  if (url !== null) {
    const link = document.createElement("a");
    link.className = "link";
    link.target = "_blank";
    link.rel = "noopener";
    link.href = url;
    link.textContent = program.link_label;
    link.addEventListener("click", openDownloadLink);
    actions.append(link);
  }
  if (hasBridge) {
    const choose = document.createElement("button");
    choose.type = "button";
    choose.className = "button";
    choose.dataset.engine = program.id;
    choose.textContent = "Choose location…";
    choose.setAttribute("aria-label", `Choose where ${program.name} is`);
    choose.addEventListener("click", () => chooseScanner(program.id));
    actions.append(choose);
  }
  if (actions.childNodes.length) block.append(actions);
  return block;
}

function chooseScanner(engine) {
  const api = bridge();
  if (!api) return;
  runCommand(async () => bridgeView(await api.choose_scanner(engine)));
}

function changeScannerEngine() {
  runCommand(() => post("/api/scan-engine", { engine: els.scannerEngine.value }));
}

/** Fill a program dialog's "Get …" link from the view: https only, else no link at all. */
function setDownloadLink(line, link, value) {
  const url = httpsUrl(value);
  line.hidden = url === null;
  if (url !== null) link.href = url;
  else link.removeAttribute("href");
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
  const url = httpsUrl(event.currentTarget.getAttribute("href"));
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

// ---------------------------------------------------------------- editing in MuseScore

/**
 * The MuseScore banner for `external` ({state, changed, message, done_label, ...}); hidden
 * while idle. While the page's own start command is in flight (externalStarting) it shows
 * the view's starting_message at once, before the server could be asked.
 */
function renderExternal(external) {
  if (!external) return;
  const starting = externalStarting && external.state === "idle";
  const active = starting || external.state !== "idle";
  els.externalBanner.hidden = !active;
  if (!active) return;
  const open = external.state === "open";
  els.externalMessage.textContent = starting ? external.starting_message : external.message;
  els.externalSpinner.hidden = open;
  els.externalLoad.hidden = !open;
  els.externalDone.hidden = !open;
  els.externalDone.textContent = external.done_label;
  els.externalWaiting.hidden = !(open && external.changed);
}

/** Edit in MuseScore…: start the hand-off, or explain where to get MuseScore when it is missing. */
function editInMuseScore() {
  if (!view || !view.document || isBusy() || externalStarting || view.external.state !== "idle") return;
  if (!view.external.found) {
    openMuseScoreDialog();
    return;
  }
  closePopover(false);
  // The conversion takes seconds: the banner shows at once from this in-flight state, and
  // polling starts from the reply (applyView), so a poll can never race the start.
  externalStarting = true;
  renderExternal(view.external);
  syncDisabled();
  runCommand(async () => {
    try {
      return await post("/api/external/start");
    } finally {
      externalStarting = false;
    }
  });
}

function loadExternalChanges() {
  if (!view || isBusy()) return;
  closePopover(false); // note ids may all change
  runCommand(() => post("/api/external/load", withRevision()));
}

function endExternalEdit() {
  if (!view || isBusy()) return;
  runCommand(() => post("/api/external/end"));
}

/**
 * Follow the hand-off with GET /api/external while it is not idle: one timer (a chain of
 * timeouts, so a slow reply never overlaps the next poll), stopped when the state is
 * idle and when the page goes away; a failed fetch is retried quietly on the next tick.
 */
function startExternalPolling(delay) {
  if (externalPolling) return;
  externalPolling = true;
  scheduleExternalPoll(delay);
}

function scheduleExternalPoll(delay) {
  clearTimeout(externalTimer);
  externalTimer = setTimeout(pollExternal, delay);
}

function stopExternalPolling() {
  externalPolling = false;
  clearTimeout(externalTimer);
  externalTimer = null;
}

async function pollExternal() {
  externalTimer = null;
  let status = null;
  try {
    status = await externalStatus();
  } catch {
    status = null; // retried on the next tick
  }
  if (!externalPolling) return; // stopped while waiting
  if (status && view) {
    // The status is the newest word on the hand-off; the rest of the view is unchanged.
    const wasActive = view.external.state !== "idle";
    view.external = { ...view.external, ...status };
    renderExternal(view.external);
    if (status.state === "idle") {
      stopExternalPolling();
      // Ended elsewhere (another window): the rest of the view (the lock) is stale too.
      if (wasActive) runCommand(() => getState());
      return;
    }
  }
  scheduleExternalPoll(EXTERNAL_POLL_MS);
}

function openMuseScoreDialog() {
  closePopover(false);
  closeScannerDialog(false); // one dialog at a time
  els.musescoreDialog.hidden = false;
  fillMuseScoreDialog(view);
  els.musescoreClose.focus();
}

/** Close the MuseScore dialog; with `returnFocus` (the default) focus goes back to its button. */
function closeMuseScoreDialog(returnFocus = true) {
  if (els.musescoreDialog.hidden) return;
  els.musescoreDialog.hidden = true;
  if (returnFocus) els.musescoreButton.focus();
}

function fillMuseScoreDialog(v) {
  const external = v.external;
  els.musescoreDot.classList.toggle("is-found", external.found);
  els.musescoreFound.textContent = external.found ? "MuseScore found" : "MuseScore not found";
  els.musescorePath.textContent = external.path || (external.found ? "Found automatically" : "");
  els.musescorePath.hidden = !els.musescorePath.textContent;
  els.musescorePath.classList.toggle("is-path", Boolean(external.path));
  setDownloadLink(els.musescoreLinkLine, els.musescoreLink, external.download_url);
  const hasBridge = bridge() !== null;
  els.musescoreChoose.hidden = !hasBridge;
  els.musescoreDesktopOnly.hidden = hasBridge;
}

function chooseMuseScore() {
  const api = bridge();
  if (!api) return;
  runCommand(async () => bridgeView(await api.choose_musescore()));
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
    if (!isBusy()) runCommand(() => post("/api/clear-pins", withRevision()));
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
  } else if (!els.musescoreDialog.hidden) {
    closeMuseScoreDialog();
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
  wireCorrections();

  els.popoverClose.addEventListener("click", () => closePopover(true));
  els.popoverUnpin.addEventListener("click", () => {
    if (popover && !isBusy()) runCommand(() => post("/api/unpin", withRevision({ note_id: popover.noteId })));
  });

  els.scannerButton.addEventListener("click", openScannerDialog);
  els.scannerClose.addEventListener("click", closeScannerDialog);
  els.scannerEngine.addEventListener("change", changeScannerEngine);

  els.musescoreButton.addEventListener("click", editInMuseScore);
  els.musescoreClose.addEventListener("click", closeMuseScoreDialog);
  els.musescoreChoose.addEventListener("click", chooseMuseScore);
  els.musescoreLink.addEventListener("click", openDownloadLink);
  els.externalLoad.addEventListener("click", loadExternalChanges);
  els.externalDone.addEventListener("click", endExternalEdit);
  // No polling outlives the page (a reload starts it again from the first view).
  window.addEventListener("pagehide", () => {
    stopExternalPolling();
    stopScanPolling();
  });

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
