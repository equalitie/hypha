// In-page check of the Hypha submissions CSV export. Run it with the browser pane's
// javascript_tool while logged in; pass the whole file as the code. It fetches the URL
// in the logged-in session, parses the CSV in memory and returns only structure: no cell
// values leave the page, so nothing personal ends up in the report or the transcript.
//
// The export download is one-shot: the server deletes the export after it is served.
// Change URL below if needed; EXPECTED_ROWS can be set to the count shown in the list.
(async () => {
  const URL = "/apply/submissions/all/submission-export-download/";
  const EXPECTED_ROWS = null; // e.g. 3

  const res = await fetch(URL, { credentials: "same-origin", redirect: "follow" });
  const out = {
    url: URL,
    status: res.status,
    redirected: res.redirected,
    finalPath: new window.URL(res.url).pathname,
    contentType: res.headers.get("content-type"),
    contentDisposition: res.headers.get("content-disposition"),
  };
  out.isCsv = res.ok && /text\/csv/i.test(out.contentType || "");
  if (!out.isCsv) {
    out.verdict = "not a CSV (expected for roles without export rights)";
    return out;
  }

  const buf = await res.arrayBuffer();
  out.bytes = buf.byteLength;
  let text;
  try {
    text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(buf);
    out.utf8 = true;
  } catch (e) {
    out.utf8 = false;
    text = new TextDecoder("utf-8", { ignoreBOM: true }).decode(buf);
  }
  out.bom = text.charCodeAt(0) === 0xfeff;
  if (out.bom) text = text.slice(1);
  out.replacementChars = (text.match(/�/g) || []).length;

  // RFC 4180 parser: quoted fields may hold commas, quotes ("") and newlines.
  const rows = [];
  let row = [], field = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"') {
        if (text[i + 1] === '"') { field += '"'; i++; } else q = false;
      } else field += c;
    } else if (c === '"') q = true;
    else if (c === ",") { row.push(field); field = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(field); rows.push(row); row = []; field = "";
    } else field += c;
  }
  if (field !== "" || row.length) { row.push(field); rows.push(row); }
  out.unterminatedQuote = q;

  const header = rows.shift() || [];
  const data = rows.filter((r) => !(r.length === 1 && r[0] === ""));
  out.header = header;
  out.rowCount = data.length;
  if (EXPECTED_ROWS !== null) out.rowCountMatches = data.length === EXPECTED_ROWS;
  out.rowsWithWrongFieldCount = data.filter((r) => r.length !== header.length).length;
  out.duplicateHeaders = header.filter((h, i) => header.indexOf(h) !== i);

  // Fill rate per column: share of non-empty cells, no values.
  out.fill = Object.fromEntries(
    header.map((h, i) => [
      h,
      data.length
        ? Math.round((100 * data.filter((r) => (r[i] || "").trim() !== "").length) / data.length) + "%"
        : "n/a",
    ]),
  );
  const idCol = header.indexOf("Application #");
  const urlCol = header.indexOf("URL");
  out.hasIdAndUrlColumns = idCol === 0 && urlCol === 1;
  out.ids = idCol >= 0 ? data.map((r) => r[idCol]) : [];
  out.allIdsNumeric = out.ids.every((x) => /^\d+$/.test(x));
  out.urlsOnThisHost = urlCol >= 0
    ? data.every((r) => (r[urlCol] || "").startsWith(window.location.origin + "/"))
    : false;
  out.fieldsWithNewlines = data.reduce((n, r) => n + r.filter((f) => /[\r\n]/.test(f)).length, 0);
  out.fieldsWithCommas = data.reduce((n, r) => n + r.filter((f) => f.includes(",")).length, 0);

  const problems = [];
  if (!out.utf8 || out.replacementChars) problems.push("encoding");
  if (out.unterminatedQuote) problems.push("unterminated quote");
  if (out.rowsWithWrongFieldCount) problems.push("rows with wrong field count");
  if (!out.hasIdAndUrlColumns) problems.push("Application #/URL not first columns");
  if (!out.allIdsNumeric) problems.push("non-numeric Application #");
  if (!out.urlsOnThisHost) problems.push("URL column points to another host");
  if (out.rowCountMatches === false) problems.push("row count differs from list");
  out.verdict = problems.length ? "problems: " + problems.join(", ") : "ok";
  return out;
})();
