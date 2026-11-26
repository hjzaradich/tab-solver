// api.js — talks to the local Tab Solver server; nothing else.
//
// Owns: the per-run token (read once from <meta name="app-token">), every fetch the
// page makes, the URLs of the two downloads, and access to the optional desktop
// bridge. Every function either returns the server's JSON or throws an Error whose
// message is the server's own "error" text, ready to show to the player.

const TOKEN = document.querySelector('meta[name="app-token"]').content;

// Shown when the server cannot be reached at all (it stopped, or the window outlived it).
const NOT_ANSWERING = "Tab Solver is not answering. Close the window and start it again.";

/** Send one request to the API and return its JSON reply; throws Error(server message). */
async function request(method, path, body, contentType) {
  const headers = { "X-App-Token": TOKEN };
  if (contentType) headers["Content-Type"] = contentType;
  let response;
  try {
    response = await fetch(path, { method, headers, body, cache: "no-store" });
  } catch {
    throw new Error(NOT_ANSWERING);
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const message = data && typeof data.error === "string" ? data.error : NOT_ANSWERING;
    const error = new Error(message);
    // 409: the command was made for another version of the music ("The piece changed.");
    // the caller fetches the state again (error.stale).
    error.stale = response.status === 409;
    throw error;
  }
  return data;
}

/** The whole view: GET /api/state. */
export function getState() {
  return request("GET", "/api/state");
}

/** A command: POST `path` with `body` as JSON; returns the new view. */
export function post(path, body = {}) {
  return request("POST", path, JSON.stringify(body), "application/json");
}

/** Open a file the player picked or dropped: its bytes go up, its name only as a label. */
export function uploadFile(file) {
  const path = "/api/open?name=" + encodeURIComponent(file.name);
  return request("POST", path, file, "application/octet-stream");
}

/** The scan state alone ({state, message, file}), for polling while a scan runs. */
export function scanStatus() {
  return request("GET", "/api/scan");
}

/** The MuseScore hand-off alone ({state, changed, message}), for polling while it is open. */
export function externalStatus() {
  return request("GET", "/api/external");
}

// Downloads are fetched through a link, which cannot carry a header, so the token
// travels in the query string (the server accepts that on these two routes only).

/** URL that downloads the open piece as `fmt` ("musicxml", "text" or "project"). */
export function exportUrl(fmt) {
  return "/api/export?format=" + encodeURIComponent(fmt) + "&token=" + encodeURIComponent(TOKEN);
}

/** URL of the scanned page the open piece came from. */
export function originalUrl() {
  return "/api/original?token=" + encodeURIComponent(TOKEN);
}

/**
 * The desktop bridge (pywebview's `window.pywebview.api`), or null in a plain browser.
 * It appears some time after the page loads, so callers ask at each use, never cache it.
 */
export function bridge() {
  const pywebview = window.pywebview;
  return pywebview && pywebview.api ? pywebview.api : null;
}
