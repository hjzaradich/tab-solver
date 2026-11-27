// tabview.js — draws the tab. Pure drawing: input is a container, the score part of
// the view and a few options; output is SVG in the container. No fetches, no
// global state, no decisions about the music: every number, name and flag drawn
// here comes from the view. This module only works out pixel positions.
//
// Layout in short:
//   * Moments are grouped into measures (consecutive moments with the same measure).
//   * Each moment is a column. A column's width is the space from its note to the
//     next one, growing with the time until the next moment (see columnWidth).
//   * Measures are packed into systems (lines of tab) that fit the given width.
//     A measure is never split; one wider than the whole width gets a system to
//     itself, which scrolls sideways on its own (the page never does).
//   * Every system but the last is stretched a little to fill the line.
//   * With the sheet music shown (options.showNotation and view.score.notation), each
//     system gets a notation staff above the tab, drawn by notationview.js on the same
//     columns; "extra" moments (rest or tie-only columns) are laid out too, and the
//     gutter and bar leads widen for clef, key and time signatures. Without it, extra
//     moments are dropped before layout and the tab is drawn exactly as before.
//
// Entry points: renderTab (draw), findNote / findNoteMarks / findMoment (look up drawn
// elements).

import {
  columnExtra, drawNotation, inkExtent, keyWidth, leadExtra, minMeasureWidth, prefixWidth, timeWidth,
} from "./notationview.js";

const SVG_NS = "http://www.w3.org/2000/svg";

// Geometry, in CSS pixels.
const STRING_GAP = 18;          // between two string lines
const FRET_FONT = 13;           // fret numbers
const GRACE_FONT = 10.5;        // fret numbers of grace notes
const SMALL_FONT = 11;          // measure numbers and unplaced notes
const LABEL_FONT = 12;          // string labels
const CHAR_WIDTH = 0.6;         // width of one monospace character, in ems
const SYSTEM_GAP = 44;          // between systems
const MEASURE_ROW = 16;         // room for the measure numbers above everything else
const FLAG_ROW = 12;            // room for the "cannot be played" marks, when a system has one
const UNPLACED_ROW = 13;        // one stacked unplaced note
const ABOVE_LINES = 12;         // between the lowest unplaced note and the top string
const BELOW_LINES = 16;         // under the bottom string (room for the close-call tick)
const MEASURE_LEAD = 18;        // from a bar line to the first note of the measure
const RIGHT_PAD = 2;            // after the last bar line, so it is not clipped
const MIN_COLUMN = 26;
const MAX_COLUMN = 84;
const TWO_DIGIT_COLUMN = 34;    // keeps two-digit frets from touching a neighbour
const GRACE_COLUMN = 18;
const GRACE_TWO_DIGIT_COLUMN = 24;
const MAX_STRETCH = 1.6;        // a nearly empty line is not stretched across the page
const HIT_SIZE = 24;            // smallest clickable area around a fret number
// With the sheet music shown:
const STAFF_HEIGHT = 40;        // the notation staff, bottom line to top line
const MIN_ABOVE_STAFF = 18;     // room over the staff for measure numbers and the clef
const STAFF_TO_TAB = 34;        // least space from the staff's bottom line to the top string
const LEDGER_TO_TAB = 26;       // least space from the lowest ledger line to the top string
const INK_TO_TAB = 14;          // least space from any other notation ink to the top string

// ---------------------------------------------------------------- entry points

/**
 * Draw `scoreView` (the view's "score") into `container`, replacing what was there.
 * options.width          — width to wrap to (default: the container's client width)
 * options.onNoteClick    — called as (note, moment, element) on click or Enter/Space
 * options.selectedNoteId — id of the note to outline (its popover is open), or null
 * options.showNotation   — draw the sheet music above the tab (when the view has it)
 */
export function renderTab(container, scoreView, options = {}) {
  const width = Math.max(200, Math.floor(options.width || container.clientWidth || 800));
  const labels = scoreView.string_labels;
  const gutter = gutterWidth(labels);
  const notation = options.showNotation && scoreView.notation ? scoreView.notation : null;
  // Extra moments hold only rests and tie continuations: without the staff they are not drawn.
  const moments = notation ? scoreView.moments : scoreView.moments.filter((m) => !m.extra);
  const measures = groupMeasures(moments).map((m) => measureLayout(m, notation !== null));
  const systems = packSystems(measures, width - gutter - RIGHT_PAD);
  const lastIndex = systems.length - 1;
  const nodes = systems.map((system, i) =>
    drawSystem(system, {
      labels,
      gutter,
      width,
      justify: i < lastIndex,
      isLast: i === lastIndex,
      onNoteClick: options.onNoteClick,
      selectedNoteId: options.selectedNoteId ?? null,
      notation,
    }));
  container.replaceChildren(...nodes);
}

/** The drawn element of note `noteId` (fret number or unplaced name), or null. */
export function findNote(container, noteId) {
  return container.querySelector(`[data-note-id="${Number(noteId)}"]`);
}

/** Every drawn mark of note `noteId`: its fret number (or name) and its notehead. */
export function findNoteMarks(container, noteId) {
  const id = Number(noteId);
  return [...container.querySelectorAll(`[data-note-id="${id}"], [data-head-id="${id}"]`)];
}

/** The highlight band of moment `index` (used to scroll to it and flash it), or null. */
export function findMoment(container, index) {
  return container.querySelector(`.tab-pulse[data-moment="${Number(index)}"]`);
}

// ---------------------------------------------------------------- layout

/** Consecutive moments with the same measure label, as [{label, moments}]. */
function groupMeasures(moments) {
  const measures = [];
  for (const moment of moments) {
    const current = measures[measures.length - 1];
    if (current && current.label === moment.measure) {
      current.moments.push(moment);
    } else {
      measures.push({ label: moment.measure, moments: [moment] });
    }
  }
  return measures;
}

/** True when any placed note of the moment has a fret of 10 or more. */
function hasTwoDigitFret(moment) {
  return moment.notes.some((n) => n.placed && n.fret >= 10);
}

/** True when the moment has notes and every one is a grace note (an extra moment has none). */
function isGrace(moment) {
  return moment.notes.length > 0 && moment.notes.every((n) => n.grace);
}

/**
 * Width of the column at `i`: clamp(26, 26 + 18·log2(1 + 2·gap), 84), where gap is the
 * time in quarter notes to the next moment of the measure (the last moment reuses the
 * previous gap, or 1). Grace columns are narrow. Two-digit frets widen the column. With
 * the sheet music shown, dots and the next column's accidentals add room.
 */
function columnWidth(moments, i, notation) {
  const extra = notation ? columnExtra(moments[i], moments[i + 1]) : 0;
  return baseColumnWidth(moments, i) + extra;
}

function baseColumnWidth(moments, i) {
  const moment = moments[i];
  const next = moments[i + 1];
  const wide = hasTwoDigitFret(moment) || (next !== undefined && hasTwoDigitFret(next));
  if (isGrace(moment)) {
    return wide ? GRACE_TWO_DIGIT_COLUMN : GRACE_COLUMN;
  }
  let gap = 1;
  if (next !== undefined) {
    gap = next.onset - moment.onset;
  } else if (i > 0 && moment.onset > moments[i - 1].onset) {
    // The previous gap; a grace note before this one shares its onset, so it gives none.
    gap = moment.onset - moments[i - 1].onset;
  }
  const natural = MIN_COLUMN + 18 * Math.log2(1 + 2 * Math.max(0, gap));
  const width = Math.min(MAX_COLUMN, Math.max(MIN_COLUMN, natural));
  return wide ? Math.max(width, TWO_DIGIT_COLUMN) : width;
}

/**
 * A measure with its column widths, lead (bar line to first column) and natural width.
 * With the sheet music: `lead` also holds a time signature and room for a first-column
 * accidental; `keyWidth` is a key change's width, used only when the measure does not
 * start a system (a system's opening key is in its prefix, `prefix` wide).
 */
function measureLayout(measure, notation) {
  const widths = measure.moments.map((_, i) => columnWidth(measure.moments, i, notation));
  let lead = MEASURE_LEAD;
  let keyChange = 0;
  let prefix = 0;
  if (notation) {
    const first = measure.moments[0];
    if (widths.length === 1) widths[0] = Math.max(widths[0], minMeasureWidth(measure.moments));
    lead += timeWidth(first.time) + leadExtra(first);
    keyChange = first.key_change ? keyWidth(first.key) : 0;
    prefix = prefixWidth(first.key);
  }
  const columns = widths.reduce((sum, w) => sum + w, 0);
  return { ...measure, widths, columns, lead, keyChange, prefix, width: lead + columns };
}

/**
 * Pack measures into systems no wider than `available` (less the system's prefix);
 * never split a measure. A measure that does not start its system also needs room
 * for its key change.
 */
function packSystems(measures, available) {
  const systems = [];
  let current = null;
  for (const measure of measures) {
    const inside = measure.width + measure.keyChange;
    if (current && current.width + inside <= current.available) {
      current.measures.push(measure);
      current.width += inside;
      current.leads += measure.lead + measure.keyChange;
      continue;
    }
    current = { measures: [measure], width: measure.width, available: available - measure.prefix,
      leads: measure.lead };
    systems.push(current);
  }
  return systems;
}

/** Factor by which the columns of `system` are stretched to fill the line. */
function stretchFactor(system, justify) {
  if (!justify) return 1;
  const leads = system.leads;
  const columns = system.width - leads;
  if (columns <= 0 || system.width >= system.available) return 1;
  return Math.min(MAX_STRETCH, (system.available - leads) / columns);
}

/** Width of the string-label gutter: the widest label plus some air. */
function gutterWidth(labels) {
  const longest = labels.reduce((n, label) => Math.max(n, String(label).length), 1);
  return Math.ceil(longest * LABEL_FONT * CHAR_WIDTH) + 16;
}

/** Most unplaced notes any column of the system holds (they stack upward). */
function maxUnplaced(system) {
  let most = 0;
  for (const measure of system.measures) {
    for (const moment of measure.moments) {
      most = Math.max(most, moment.notes.filter((n) => !n.placed).length);
    }
  }
  return most;
}

// ---------------------------------------------------------------- drawing

/** Create an SVG element with attributes. */
function svg(tag, attrs = {}, className) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attrs)) {
    el.setAttribute(name, String(value));
  }
  if (className) el.setAttribute("class", className);
  return el;
}

/** Create an SVG <text> element. */
function svgText(content, attrs, className) {
  const el = svg("text", attrs, className);
  el.textContent = content;
  return el;
}

/** One system: a <div> holding its own <svg>, so a too-wide system scrolls by itself. */
function drawSystem(system, ctx) {
  const stringCount = ctx.labels.length;
  const flagRow = hasUnplayable(system) ? FLAG_ROW : 0;
  const staff = ctx.notation ? staffGeometry(system, flagRow) : null;
  const top = staff ? staff.tabTop : MEASURE_ROW + flagRow + maxUnplaced(system) * UNPLACED_ROW + ABOVE_LINES;
  const bottom = top + (stringCount - 1) * STRING_GAP;
  const height = bottom + BELOW_LINES;
  const factor = stretchFactor(system, ctx.justify);

  // x of every column, measure by measure. With the sheet music, the system opens with
  // the clef and key (the prefix) and a measure's lead may hold a key or time change.
  const placed = [];
  let x = ctx.gutter;
  const barXs = [x];
  const notationMeasures = [];
  const leads = new Map();
  system.measures.forEach((measure, m) => {
    const barX = x;
    let startX = x;
    let lead = MEASURE_LEAD;
    if (staff) {
      const keyChange = m === 0 ? 0 : measure.keyChange;
      if (m === 0) startX += measure.prefix;
      lead = measure.lead + keyChange;
      const first = measure.moments[0];
      leads.set(first, {
        key: keyChange > 0 ? first.key : null, keyX: startX,
        time: first.time, timeX: startX + keyChange,
      });
    }
    let colX = startX + lead;
    measure.moments.forEach((moment, i) => {
      const width = measure.widths[i] * factor;
      placed.push({ moment, x: colX, width, firstOfMeasure: i === 0, label: measure.label });
      colX += width;
    });
    x = colX;
    barXs.push(x);
    notationMeasures.push({ x0: barX, contentX0: colX - measure.columns * factor - MEASURE_LEAD / 2,
      x1: x, moments: measure.moments });
  });
  // The small tolerance keeps rounding errors of a justified line from adding a scrollbar.
  const contentWidth = Math.ceil(x + RIGHT_PAD - 0.01);
  const svgWidth = Math.max(ctx.width, contentWidth);

  const root = svg("svg", {
    width: svgWidth,
    height,
    viewBox: `0 0 ${svgWidth} ${height}`,
    role: "group",
    "aria-label": `Bars ${system.measures[0].label} to ${system.measures[system.measures.length - 1].label}`,
  }, "tab-svg");
  const geometry = { top, bottom, stringCount, bandTop: staff ? staff.staffTop - 10 : top - 8 };

  const bands = svg("g", {}, "tab-bands");
  const lines = svg("g", {}, "tab-lines");
  const marks = svg("g", {}, "tab-marks");
  const notes = svg("g", {}, "tab-notes");
  root.append(bands, lines, marks, notes);

  for (const col of placed) drawBands(bands, col, geometry);
  drawStrings(lines, ctx, geometry, x);
  drawBarLines(lines, barXs, geometry, ctx.isLast);
  if (staff) {
    drawNotation({ lines, marks, notes }, placed, {
      staffTop: staff.staffTop,
      staffBottom: staff.staffTop + STAFF_HEIGHT,
      startX: ctx.gutter,
      endX: x,
      barXs,
      tabBottom: bottom,
      isLast: ctx.isLast,
      prefixX: ctx.gutter,
      prefixKey: system.measures[0].moments[0].key,
      measures: notationMeasures,
      leads,
    }, {
      notation: ctx.notation,
      selectedNoteId: ctx.selectedNoteId,
      labelFor: noteLabel,
      activate: (element, note, moment) => attachActivation(element, note, moment, ctx.onNoteClick),
    });
  }
  for (const col of placed) {
    if (col.firstOfMeasure) drawMeasureNumber(marks, col);
    if (col.moment.flag === "close_call") drawCloseCall(marks, col, geometry);
    if (col.moment.flag === "unplayable") drawUnplayableMark(marks, col);
    drawColumnNotes(notes, col, geometry, ctx);
  }

  const wrapper = document.createElement("div");
  wrapper.className = "tab-system";
  wrapper.style.marginBottom = `${SYSTEM_GAP}px`;
  wrapper.append(root);
  return wrapper;
}

/**
 * Where the notation staff and the tab go in a system with the sheet music:
 * {staffTop, tabTop}. The staff sits under the measure numbers (and flag marks), as
 * high as its highest note needs; the tab starts below the staff's lowest ink, its
 * lowest ledger line and any stacked unplaced notes.
 */
function staffGeometry(system, flagRow) {
  const moments = system.measures.flatMap((m) => m.moments);
  const ink = inkExtent(moments);
  const staffTop = MEASURE_ROW + flagRow + Math.max(MIN_ABOVE_STAFF, ink.above + 8);
  const unplaced = maxUnplaced(system);
  const unplacedRoom = unplaced > 0 ? ink.below + 6 + unplaced * UNPLACED_ROW + ABOVE_LINES : 0;
  const gap = Math.max(STAFF_TO_TAB, ink.ledgerBelow + LEDGER_TO_TAB, ink.below + INK_TO_TAB, unplacedRoom);
  return { staffTop, tabTop: staffTop + STAFF_HEIGHT + gap };
}

/** The pulse band every column has (for the Problems panel), and the unplayable tint. */
function drawBands(group, col, g) {
  const half = isGrace(col.moment) ? 8 : 12;
  const attrs = {
    x: col.x - half,
    y: g.bandTop,
    width: half * 2,
    height: g.bottom + 8 - g.bandTop,
    rx: 4,
  };
  if (col.moment.flag === "unplayable") {
    group.append(svg("rect", attrs, "tab-band-unplayable"));
  }
  group.append(svg("rect", { ...attrs, "data-moment": col.moment.index }, "tab-pulse"));
}

/** One horizontal line per string, string 1 on top, with its label in the gutter. */
function drawStrings(group, ctx, g, endX) {
  ctx.labels.forEach((label, i) => {
    const y = g.top + i * STRING_GAP;
    group.append(svg("line", { x1: ctx.gutter, y1: y, x2: endX, y2: y }, "tab-string"));
    group.append(svgText(label, {
      x: ctx.gutter - 8,
      y: y + LABEL_FONT * 0.35,
      "text-anchor": "end",
    }, "tab-label"));
  });
}

/** Bar lines at the start of the system and after each measure; the piece ends on a heavy one. */
function drawBarLines(group, xs, g, isLast) {
  xs.forEach((x, i) => {
    const final = isLast && i === xs.length - 1;
    group.append(svg("line", { x1: x, y1: g.top, x2: x, y2: g.bottom },
      final ? "tab-bar tab-bar-final" : "tab-bar"));
  });
}

/**
 * The measure number, small and muted, above the first column of the measure. A bar the
 * view says does not add up (`bar_check`, a sentence) gets "≠" after its number, in the
 * warning colour, with the sentence as its tooltip.
 */
function drawMeasureNumber(group, col) {
  const uneven = col.moment.bar_check;
  const number = svgText(uneven ? `${col.label} ≠` : col.label, {
    x: col.x,
    y: SMALL_FONT,
    "text-anchor": "middle",
  }, uneven ? "tab-measure is-uneven" : "tab-measure");
  if (uneven) {
    const tip = svg("title");
    tip.textContent = uneven;
    number.append(tip);
  }
  group.append(number);
}

/** True when any column of the system is flagged "unplayable". */
function hasUnplayable(system) {
  return system.measures.some((m) => m.moments.some((moment) => moment.flag === "unplayable"));
}

/**
 * A small downward triangle above an "unplayable" column, under the measure numbers:
 * a shape, so the flag does not rely on the red tint alone. Its tooltip lists the
 * flag titles; screen readers get them from the notes' labels instead.
 */
function drawUnplayableMark(group, col) {
  const y = MEASURE_ROW + 2;
  const mark = svg("path", {
    d: `M ${col.x - 4} ${y} L ${col.x + 4} ${y} L ${col.x} ${y + 7} Z`,
    "aria-hidden": "true",
  }, "tab-flag-mark");
  const tip = svg("title");
  tip.textContent = col.moment.flag_titles.join(" · ");
  mark.append(tip);
  group.append(mark);
}

/** The moment's flag titles as a suffix: ", Held note released, Close call" (or ""). */
function flagSuffix(moment, separator) {
  return moment.flag_titles.map((title) => separator + title).join("");
}

/** A short warning tick under the bottom string. */
function drawCloseCall(group, col, g) {
  const y = g.bottom + 8;
  group.append(svg("line", { x1: col.x - 7, y1: y, x2: col.x + 7, y2: y }, "tab-close-call"));
}

/** Every note of a column: placed ones on their string, unplaced ones stacked above. */
function drawColumnNotes(group, col, g, ctx) {
  let stacked = 0;
  for (const note of col.moment.notes) {
    if (note.placed) {
      group.append(placedNote(note, col, g, ctx));
    } else {
      group.append(unplacedNote(note, col, g, stacked, ctx));
      stacked += 1;
    }
  }
}

/** Width of `text` set in a monospace font of `size` px. */
function textWidth(text, size) {
  return String(text).length * size * CHAR_WIDTH;
}

/** A placed note: its fret number on a halo, as a focusable button. */
function placedNote(note, col, g, ctx) {
  const fret = String(note.fret);
  const size = note.grace ? GRACE_FONT : FRET_FONT;
  const y = g.top + (note.string - 1) * STRING_GAP;
  const glyph = textWidth(fret, size);
  const haloW = glyph + 5;
  const haloH = size + 2;
  const hitW = Math.max(HIT_SIZE, glyph + 8);

  const classes = ["tab-note"];
  if (note.grace) classes.push("is-grace");
  if (note.pinned) classes.push("is-pinned");
  if (note.id === ctx.selectedNoteId) classes.push("is-selected");

  const where = `string ${note.string} fret ${note.fret}`;
  const button = svg("g", {
    role: "button",
    tabindex: 0,
    "aria-label": noteLabel(note, col.moment),
    "data-note-id": note.id,
  }, classes.join(" "));
  const tip = svg("title");
  tip.textContent = `${note.name} · ${where} · finger ${note.finger}` + flagSuffix(col.moment, " · ");
  button.append(tip);
  button.append(svg("rect", {
    x: col.x - hitW / 2, y: y - HIT_SIZE / 2, width: hitW, height: HIT_SIZE,
    "pointer-events": "all",
  }, "tab-hit"));
  button.append(svg("rect", {
    x: col.x - haloW / 2, y: y - haloH / 2, width: haloW, height: haloH, rx: 3,
  }, "tab-halo"));
  button.append(svgText(fret, {
    x: col.x,
    y: y + size * 0.36,
    "text-anchor": "middle",
  }, "tab-fret"));
  if (note.pinned) {
    button.append(svg("circle", { cx: col.x + haloW / 2 + 1, cy: y - haloH / 2 - 1, r: 1.5 }, "tab-pin"));
  }
  attachActivation(button, note, col.moment, ctx.onNoteClick);
  return button;
}

/** An unplaced note: its name above the top string, struck through, as a focusable button. */
function unplacedNote(note, col, g, stackIndex, ctx) {
  const y = g.top - ABOVE_LINES - stackIndex * UNPLACED_ROW;
  const width = textWidth(note.name, SMALL_FONT);
  const classes = ["tab-unplaced"];
  if (note.id === ctx.selectedNoteId) classes.push("is-selected");
  const button = svg("g", {
    role: "button",
    tabindex: 0,
    "aria-label": noteLabel(note, col.moment),
    "data-note-id": note.id,
  }, classes.join(" "));
  const tip = svg("title");
  tip.textContent = `${note.name} · cannot be placed` + flagSuffix(col.moment, " · ");
  button.append(tip);
  button.append(svg("rect", {
    x: col.x - Math.max(HIT_SIZE, width + 6) / 2, y: y - UNPLACED_ROW / 2 - 4,
    width: Math.max(HIT_SIZE, width + 6), height: UNPLACED_ROW + 2,
    "pointer-events": "all",
  }, "tab-hit"));
  button.append(svg("rect", {
    x: col.x - width / 2 - 2, y: y - SMALL_FONT / 2 - 2, width: width + 4, height: SMALL_FONT + 2, rx: 3,
  }, "tab-halo"));
  button.append(svgText(note.name, { x: col.x, y: y + SMALL_FONT * 0.35 - 1, "text-anchor": "middle" },
    "tab-unplaced-name"));
  button.append(svg("line", { x1: col.x - width / 2 - 1, y1: y - 1, x2: col.x + width / 2 + 1, y2: y - 1 },
    "tab-strike"));
  attachActivation(button, note, col.moment, ctx.onNoteClick);
  return button;
}

/**
 * What a screen reader says for a note: "E4, string 1 fret 0, pinned, Close call", or
 * "E7, cannot be placed, Out of range". Its notehead in the sheet music says the same.
 */
function noteLabel(note, moment) {
  if (!note.placed) return `${note.name}, cannot be placed` + flagSuffix(moment, ", ");
  const where = `string ${note.string} fret ${note.fret}`;
  return `${note.name}, ${where}${note.grace ? ", grace note" : ""}${note.pinned ? ", pinned" : ""}`
    + flagSuffix(moment, ", ");
}

/** Click, Enter or Space on a note element calls onNoteClick(note, moment, element). */
function attachActivation(element, note, moment, onNoteClick) {
  if (typeof onNoteClick !== "function") return;
  element.addEventListener("click", (event) => {
    event.stopPropagation();
    onNoteClick(note, moment, element);
  });
  element.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onNoteClick(note, moment, element);
    }
  });
}
