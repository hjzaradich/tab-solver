// notationview.js — draws the sheet-music staff above one system of tab. Pure drawing:
// input is SVG groups, the columns' x positions (shared with the tab, so every note
// sits exactly above its fret number) and the view; output is SVG nodes. Every musical
// decision (staff position, stem direction, flags, accidentals, rest rows, key and time
// signatures, the clef) comes from Python (src/tabapp/notation.py via the view); this
// module only works out pixels.
//
// Vertical unit: a staff position is half a staff space (STEP px); position 0 is the
// bottom line, 8 the top line. y(position) = staffBottom - position * STEP.
//
// Entry points used by tabview.js:
//   columnExtra, leadExtra, minMeasureWidth     extra room in the shared columns
//   prefixWidth, keyWidth, timeWidth            room for clef, key and time signatures
//   inkExtent                                   how far the drawing reaches above/below
//   drawNotation                                draw one system's staff

const SVG_NS = "http://www.w3.org/2000/svg";

// Geometry, in CSS pixels.
const STEP = 5;                 // one staff position (half a space; lines are 10 px apart)
const STAFF_HEIGHT = 8 * STEP;  // bottom line to top line
const STEM = 35;                // stem length from the head
const HEAD_RX = 6.2;            // filled and half noteheads
const WHOLE_RX = 7.6;
const HEAD_RY = 4.6;
const GRACE_SCALE = 0.65;
const FLAG_GAP = 7;             // between two flags on one stem
const LEDGER_OVERHANG = 4;      // a ledger line reaches this far past the head
const DOT_GAP = 4.5;            // from the head's edge to its first dot
const TIE_LENGTH = 13;
const ACCIDENTAL_GAP = 2;       // between an accidental and its head
const ACCIDENTAL_ROOM = 15;     // a column grows by this when the next one has an accidental
const DOT_ROOM = 7;             // ... and by this when it has dots
const CLEF_WIDTH = 44;          // room for the clef at the start of a system
const KEY_ACCIDENTAL = 10.5;    // one sharp or flat of a key signature
const TIME_WIDTH = 24;
const MIN_REST_MEASURE = 64;    // a bar holding only a whole-bar rest
const MUSIC_FONT = '"Segoe UI Symbol", "Noto Music", "Bravura Text", "Apple Symbols", "Symbola", serif';

// Glyphs (Unicode musical symbols), each with the font size that gives it its printed
// size on a 10 px staff and `drop`: how far below the point it is placed on (a clef's
// line, an accidental's note, a rest's centre) its baseline goes. Tuned on Segoe UI
// Symbol, whose ink boxes (per 100 px) are: G clef 80 up / 24 down, F clef 73 up /
// ends 8 above the baseline, C clef 77 up, sharp, flat and natural 70 up, quarter rest
// 72 up, eighth rest 71 up / ends 33 above. Whole and half rests are drawn as rectangles.
const CLEF_GLYPH = {
  G: { text: "\u{1D11E}", size: 62, drop: 9 },     // curl on the G line, tail 2.4 spaces below
  F: { text: "\u{1D122}", size: 60, drop: 34 },    // top of the bowl one space above the F line
  C: { text: "\u{1D121}", size: 52, drop: 20 },    // centred on the C line, four spaces tall
};
const ACCIDENTAL_SIZE = 30;
const ACCIDENTAL_GLYPH = {
  sharp: { text: "♯", drop: 10.5 },
  flat: { text: "♭", drop: 5 },               // the bowl, low in the glyph, holds the note
  natural: { text: "♮", drop: 10.5 },
  "double-sharp": { text: "\u{1D12A}", drop: 17 },
  "double-flat": { text: "\u{1D12B}", drop: 5 },
};
const REST_SIZE = 40;
const REST_GLYPH = {
  quarter: { text: "\u{1D13D}", drop: 14 },
  eighth: { text: "\u{1D13E}", drop: 21 },
  "16th": { text: "\u{1D13F}", drop: 17 },
  "32nd": { text: "\u{1D140}", drop: 14 },
  "64th": { text: "\u{1D141}", drop: 14 },
};
// Rows of rests: the staff position each kind of rest is centred on.
const REST_CENTRE = { middle: 4, upper: 7, lower: 1 };
// Whole rests hang from a line, half rests sit on one.
const WHOLE_REST_LINE = { middle: 6, upper: 8, lower: 2 };
const HALF_REST_LINE = { middle: 4, upper: 6, lower: 0 };

// ---------------------------------------------------------------- measuring

/** True when any note of `moment` (or a tie continuation) has the given notation property. */
function someHead(moment, test) {
  if (!moment) return false;
  return moment.notes.some((n) => n.notation && test(n.notation)) || moment.tied.some(test);
}

/**
 * Extra width for the column of `moment` so its dots, flags and the next column's
 * accidentals do not touch: the tab and the staff share the columns.
 */
export function columnExtra(moment, next) {
  let extra = 0;
  if (someHead(next, (h) => h.accidental)) extra += ACCIDENTAL_ROOM;
  if (someHead(moment, (h) => h.dots > 0) || moment.rests.some((r) => r.dots > 0)) extra += DOT_ROOM;
  return extra;
}

/** Extra lead in a measure whose first column has an accidental (it must clear the bar line). */
export function leadExtra(firstMoment) {
  return someHead(firstMoment, (h) => h.accidental) ? ACCIDENTAL_ROOM - 4 : 0;
}

/** Smallest width of a measure's only column when that measure is a whole-bar rest. */
export function minMeasureWidth(moments) {
  const restOnly = moments.every((m) => m.notes.length === 0 && m.tied.length === 0)
    && moments.some((m) => m.rests.some((r) => r.whole_measure));
  return restOnly ? MIN_REST_MEASURE : 0;
}

/** Width of a key signature of `key` fifths (0 for none). */
export function keyWidth(key) {
  const count = Math.min(7, Math.abs(key));
  return count === 0 ? 0 : count * KEY_ACCIDENTAL + 6;
}

/** Width of a time signature (0 when `time` is null). */
export function timeWidth(time) {
  return time ? TIME_WIDTH : 0;
}

/** Room for the clef and the key signature at the start of a system. */
export function prefixWidth(key) {
  return CLEF_WIDTH + keyWidth(key) + 4;
}

/** Top of a head's stem (y offset from the head, negative = up), or null without a stem. */
function stemReach(h) {
  if (!h.stem || h.stem_span === null) return null;
  const scale = h.grace ? GRACE_SCALE : 1;
  const length = STEM * scale + h.stem_span * STEP;
  // A stem reaches at least the middle line, as in printed music.
  if (h.stem === "up") return Math.max(length, (4 - h.position) * STEP);
  return Math.max(length, (h.position - 4) * STEP);
}

/**
 * How far the drawing of `moments` reaches beyond the staff, in px:
 * {above: over the top line, below: under the bottom line, ledgerBelow: the lowest
 * ledger line under the bottom line}. All zero or more.
 */
export function inkExtent(moments) {
  let top = STAFF_HEIGHT;
  let bottom = 0;
  let ledgerBelow = 0;
  const heads = [];
  for (const moment of moments) {
    for (const note of moment.notes) if (note.notation) heads.push(note.notation);
    heads.push(...moment.tied);
  }
  for (const h of heads) {
    const y = h.position * STEP;           // up from the bottom line
    top = Math.max(top, y + HEAD_RY + 1);
    bottom = Math.min(bottom, y - HEAD_RY - 1);
    const reach = stemReach(h);
    if (reach !== null) {
      if (h.stem === "up") top = Math.max(top, y + reach + 2);
      else bottom = Math.min(bottom, y - reach - 2);
    }
    if (h.accidental) top = Math.max(top, y + 13);
    if (h.position <= -2) ledgerBelow = Math.max(ledgerBelow, Math.floor(-h.position / 2) * 2 * STEP);
  }
  return { above: Math.max(0, top - STAFF_HEIGHT), below: Math.max(0, -bottom), ledgerBelow };
}

// ---------------------------------------------------------------- SVG helpers

function svg(tag, attrs = {}, className) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attrs)) el.setAttribute(name, String(value));
  if (className) el.setAttribute("class", className);
  return el;
}

function glyph(text, attrs, className) {
  const el = svg("text", attrs, className);
  el.textContent = text;
  return el;
}

function titled(el, text) {
  const tip = svg("title");
  tip.textContent = text;
  el.append(tip);
  return el;
}

// Whether the musical-symbols glyphs exist in an installed font. Without them the
// clef becomes a letter and short rests a drawn zigzag (checked once, by width:
// a missing glyph is drawn as the same box as an unassigned code point).
let musicFont = null;
function hasMusicFont() {
  if (musicFont !== null) return musicFont;
  try {
    const context = document.createElement("canvas").getContext("2d");
    context.font = `40px ${MUSIC_FONT}`;
    const clef = context.measureText(CLEF_GLYPH.G.text).width;
    const missing = context.measureText("\u{1D1FF}").width;
    musicFont = clef > 0 && Math.abs(clef - missing) > 0.5;
  } catch {
    musicFont = true;
  }
  return musicFont;
}

// ---------------------------------------------------------------- drawing

/**
 * Draw the staff of one system.
 * layers  — {lines, marks, notes}: SVG groups (behind to front)
 * columns — [{moment, x, firstOfMeasure, firstOfSystem}] in order, same x as the tab
 * g       — {staffTop, staffBottom, startX, endX, barXs, tabBottom, isLast, prefixX,
 *            prefixKey, measures: [{x0, x1, moments}], leads: Map(moment -> {keyX, timeX})}
 * ctx     — {notation, labelFor(note, moment), activate(element, note, moment), selectedNoteId}
 */
export function drawNotation(layers, columns, g, ctx) {
  const y = (position) => g.staffBottom - position * STEP;
  drawStaff(layers.lines, g, y);
  drawClef(layers.marks, g, y, ctx.notation.clef);
  drawKey(layers.marks, g.prefixX + CLEF_WIDTH, g.prefixKey, ctx.notation, y);
  for (const col of columns) {
    const lead = g.leads.get(col.moment);
    if (lead && lead.key !== null) drawKey(layers.marks, lead.keyX, lead.key, ctx.notation, y);
    if (lead && lead.time) drawTime(layers.marks, lead.timeX, lead.time, y);
    drawRests(layers.marks, col, g, y);
    for (const h of col.moment.tied) drawHead(layers, col.x, h, y, null);
    for (const note of col.moment.notes) {
      if (note.notation) drawHead(layers, col.x, note.notation, y, { note, moment: col.moment, ctx });
    }
  }
}

/** Five lines, the bar lines through the staff, and the line joining the staff to the tab. */
function drawStaff(group, g, y) {
  for (let line = 0; line <= 8; line += 2) {
    group.append(svg("line", { x1: g.startX, y1: y(line), x2: g.endX, y2: y(line) }, "nv-staff"));
  }
  g.barXs.forEach((x, i) => {
    if (i === 0) return; // the joining line below stands in for the first bar line
    const final = g.isLast && i === g.barXs.length - 1;
    group.append(svg("line", { x1: x, y1: y(8), x2: x, y2: y(0) }, final ? "tab-bar tab-bar-final" : "tab-bar"));
  });
  group.append(svg("line", { x1: g.startX, y1: y(8), x2: g.startX, y2: g.tabBottom }, "nv-system"));
}

/** The clef at the start of the system; an assumed clef is muted and says so. */
function drawClef(group, g, y, clef) {
  const x = g.prefixX + 4;
  const assumed = clef.assumed ? " is-assumed" : "";
  const line = y(2 * (clef.line - 1));
  let mark;
  const shape = CLEF_GLYPH[clef.sign];
  if (!hasMusicFont() || !shape) {
    mark = glyph(clef.sign, { x: x + 8, y: line + 6.5 }, `nv-clef-letter${assumed}`);
  } else {
    mark = glyph(shape.text, { x, y: line + shape.drop, "font-size": shape.size }, `nv-clef${assumed}`);
  }
  const clefGroup = svg("g", {}, "nv-clef-group");
  clefGroup.append(titled(mark, clef.label));
  if (clef.sign === "G" && clef.octave_change === -1) {
    // The small 8 under the clef's tail: the music sounds an octave lower than written.
    clefGroup.append(glyph("8", { x: x + 17, y: line + 34, "text-anchor": "middle" }, `nv-clef-eight${assumed}`));
  }
  group.append(clefGroup);
}

/** A key signature of `key` fifths starting at `x`, on the positions Python chose for the clef. */
function drawKey(group, x, key, notation, y) {
  const count = Math.min(7, Math.abs(key));
  if (count === 0) return;
  const sharps = key > 0;
  const positions = sharps ? notation.key_positions.sharps : notation.key_positions.flats;
  for (let i = 0; i < count; i += 1) {
    group.append(accidentalGlyph(sharps ? "sharp" : "flat", x + 4 + i * KEY_ACCIDENTAL, y(positions[i]), 1, "start"));
  }
}

/** Two stacked numbers: beats over beat type. */
function drawTime(group, x, time, y) {
  const centre = x + TIME_WIDTH / 2;
  // Lining figures two spaces tall: each number is centred in its half of the staff.
  group.append(glyph(String(time[0]), { x: centre, y: y(6) + 9.5, "text-anchor": "middle" }, "nv-time"));
  group.append(glyph(String(time[1]), { x: centre, y: y(2) + 9.5, "text-anchor": "middle" }, "nv-time"));
}

/** One accidental glyph for a note at `cy`; anchored at its right edge by default. */
function accidentalGlyph(kind, x, cy, scale, anchor = "end") {
  const shape = ACCIDENTAL_GLYPH[kind];
  if (!hasMusicFont() && (kind === "double-sharp" || kind === "double-flat")) {
    const text = kind === "double-sharp" ? "x" : "bb";
    return glyph(text, { x, y: cy + 4 * scale, "font-size": 14 * scale, "text-anchor": anchor }, "nv-accidental-text");
  }
  return glyph(shape.text, {
    x, y: cy + shape.drop * scale, "font-size": ACCIDENTAL_SIZE * scale, "text-anchor": anchor,
  }, "nv-accidental");
}

/** Rests of the column, in their rows; a whole-bar rest is centred in its bar. */
function drawRests(group, col, g, y) {
  for (const rest of col.moment.rests) {
    let x = col.x;
    if (rest.whole_measure) {
      const measure = g.measures.find((m) => m.moments.includes(col.moment));
      if (measure) x = (measure.contentX0 + measure.x1) / 2;
    }
    if (rest.kind === "whole") {
      const top = y(WHOLE_REST_LINE[rest.row]);
      group.append(svg("rect", { x: x - 6, y: top, width: 12, height: STEP + 0.5 }, "nv-rest"));
      if (rest.row !== "middle") ledgerFor(group, x, WHOLE_REST_LINE[rest.row], y);
    } else if (rest.kind === "half") {
      const base = y(HALF_REST_LINE[rest.row]);
      group.append(svg("rect", { x: x - 6, y: base - STEP - 0.5, width: 12, height: STEP + 0.5 }, "nv-rest"));
      if (rest.row !== "middle") ledgerFor(group, x, HALF_REST_LINE[rest.row], y);
    } else {
      const centre = y(REST_CENTRE[rest.row]);
      group.append(shortRest(rest.kind, x, centre));
    }
    for (let i = 0; i < rest.dots; i += 1) {
      group.append(svg("circle", { cx: x + 9 + i * 5, cy: y(REST_CENTRE[rest.row] + 1), r: 1.6 }, "nv-ink"));
    }
  }
}

/** A short ledger line under a rest that hangs outside the staff (rows away from the middle). */
function ledgerFor(group, x, line, y) {
  if (line > 8 || line < 0) {
    group.append(svg("line", { x1: x - 9, y1: y(line), x2: x + 9, y2: y(line) }, "nv-ledger"));
  }
}

/** A quarter or shorter rest: the font's glyph, or a drawn zigzag without the font. */
function shortRest(kind, x, cy) {
  if (hasMusicFont()) {
    const shape = REST_GLYPH[kind] || REST_GLYPH.quarter;
    return glyph(shape.text, {
      x, y: cy + shape.drop, "font-size": REST_SIZE, "text-anchor": "middle",
    }, "nv-rest-glyph");
  }
  const flags = { quarter: 0, eighth: 1, "16th": 2, "32nd": 3, "64th": 4 }[kind] ?? 0;
  if (flags === 0) {
    return svg("path", {
      d: `M ${x - 2} ${cy - 14} l 5 6 l -5 6 l 5 6 c -4 -2 -7 1 -2 6`,
      fill: "none",
    }, "nv-rest-line");
  }
  const group = svg("g");
  group.append(svg("line", { x1: x + 3, y1: cy - 8, x2: x - 2, y2: cy + 10 }, "nv-rest-line"));
  for (let i = 0; i < flags; i += 1) {
    group.append(svg("circle", { cx: x - 2 + i * -1.3, cy: cy - 6 + i * 6, r: 2 }, "nv-ink"));
  }
  return group;
}

/**
 * One notehead with its ledger lines, stem, flags, dots, accidental and tie. With
 * `real` ({note, moment, ctx}) it is a button like the note's fret number (same
 * handler and label), but not a second tab stop.
 */
function drawHead(layers, x, h, y, real) {
  const scale = h.grace ? GRACE_SCALE : 1;
  const cy = y(h.position);
  const rx = (h.head === "whole" ? WHOLE_RX : HEAD_RX) * scale;
  const ry = HEAD_RY * scale;

  // Ledger lines at every line position between the staff and the head.
  for (let p = -2; p >= h.position; p -= 2) ledger(layers.lines, x, rx, y(p));
  for (let p = 10; p <= h.position; p += 2) ledger(layers.lines, x, rx, y(p));

  const ink = svg("g", {}, "nv-ink-group");
  ink.append(headShape(h.head, x, cy, rx, ry));

  const reach = stemReach(h);
  if (reach !== null) {
    const up = h.stem === "up";
    const sx = up ? x + rx - 0.7 * scale : x - rx + 0.7 * scale;
    const tip = up ? cy - reach : cy + reach;
    ink.append(svg("line", { x1: sx, y1: up ? cy - 1 : cy + 1, x2: sx, y2: tip }, "nv-stem"));
    for (let i = 0; i < h.flags; i += 1) ink.append(flag(sx, tip, i, up, scale));
  }
  for (let i = 0; i < h.dots; i += 1) {
    // A dot always sits in a space: a head on a line puts it in the space above.
    const dy = h.position % 2 === 0 ? -STEP : 0;
    ink.append(svg("circle", { cx: x + rx + DOT_GAP + i * 5, cy: cy + dy, r: 1.7 }, "nv-ink"));
  }
  if (h.accidental) {
    ink.append(accidentalGlyph(h.accidental, x - rx - ACCIDENTAL_GAP * scale, cy, scale));
  }
  const below = h.stem === "up" || (h.stem === null && h.position < 4);
  if (h.tie_out) ink.append(tieArc(x + rx + 1.5, x + rx + 1.5 + TIE_LENGTH, cy, below));
  if (real === null) {
    ink.append(tieArc(x - rx - 1.5 - TIE_LENGTH, x - rx - 1.5, cy, below));
    layers.marks.append(ink);
    return;
  }

  const { note, moment, ctx } = real;
  const classes = ["nv-note"];
  if (!note.placed) classes.push("is-unplaced");
  if (note.pinned) classes.push("is-pinned");
  if (note.grace) classes.push("is-grace");
  if (note.id === ctx.selectedNoteId) classes.push("is-selected");
  const button = svg("g", {
    role: "button",
    tabindex: -1,                  // the fret number is the tab stop for this note
    "aria-label": ctx.labelFor(note, moment),
    "data-head-id": note.id,
  }, classes.join(" "));
  button.append(svg("rect", {
    x: x - rx - 3, y: cy - 8, width: 2 * rx + 6, height: 16, "pointer-events": "all",
  }, "tab-hit"));
  button.append(svg("ellipse", {
    cx: x, cy, rx: rx + 2.5, ry: ry + 2.5, transform: `rotate(-20 ${x} ${cy})`,
  }, "nv-select"));
  button.append(ink);
  ctx.activate(button, note, moment);
  layers.notes.append(button);
}

function ledger(group, x, rx, ly) {
  group.append(svg("line", {
    x1: x - rx - LEDGER_OVERHANG, y1: ly, x2: x + rx + LEDGER_OVERHANG, y2: ly,
  }, "nv-ledger"));
}

/** A notehead: filled, or open (half: tilted ring; whole: wide ring with a slanted hole). */
function headShape(kind, x, cy, rx, ry) {
  if (kind === "filled") {
    return svg("ellipse", { cx: x, cy, rx, ry, transform: `rotate(-20 ${x} ${cy})` }, "nv-head");
  }
  const outer = ellipsePath(x, cy, rx, ry);
  const inner = kind === "whole"
    ? ellipsePath(x, cy, rx * 0.45, ry * 0.72)
    : ellipsePath(x, cy, rx * 0.82, ry * 0.42);
  const tilt = kind === "whole" ? `rotate(55 ${x} ${cy})` : `rotate(-20 ${x} ${cy})`;
  const group = svg("g", kind === "half" ? { transform: tilt } : {});
  const ring = svg("path", { d: outer + inner, "fill-rule": "evenodd" }, "nv-head");
  if (kind === "whole") {
    // The hole of a whole note leans the other way from its outline.
    ring.setAttribute("d", outer);
    const hole = svg("path", { d: inner, transform: tilt }, "nv-hole");
    group.append(ring, hole);
    return group;
  }
  group.append(ring);
  return group;
}

function ellipsePath(cx, cy, rx, ry) {
  return `M ${cx - rx} ${cy} a ${rx} ${ry} 0 1 0 ${2 * rx} 0 a ${rx} ${ry} 0 1 0 ${-2 * rx} 0 Z `;
}

/** The `index`-th flag on a stem ending at (sx, tip). */
function flag(sx, tip, index, up, scale) {
  const s = scale;
  const y0 = up ? tip + index * FLAG_GAP * s : tip - index * FLAG_GAP * s;
  const dir = up ? 1 : -1;
  return svg("path", {
    d: `M ${sx} ${y0} c ${1 * s} ${5 * s * dir}, ${8.5 * s} ${7 * s * dir}, ${6.5 * s} ${16 * s * dir}`
      + ` c ${0.8 * s} ${-6 * s * dir}, ${-5 * s} ${-8 * s * dir}, ${-6.5 * s} ${-11 * s * dir} Z`,
  }, "nv-flag");
}

/** A short tie arc between x1 and x2 beside a head at cy, bulging below or above. */
function tieArc(x1, x2, cy, below) {
  const dir = below ? 1 : -1;
  const y0 = cy + dir * 4;
  const mid = (x1 + x2) / 2;
  return svg("path", {
    d: `M ${x1} ${y0} Q ${mid} ${y0 + dir * 6} ${x2} ${y0} Q ${mid} ${y0 + dir * 4.2} ${x1} ${y0} Z`,
  }, "nv-tie");
}
