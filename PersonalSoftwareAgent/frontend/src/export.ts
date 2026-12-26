export type Rows = string[][];

export const tableRows = (table: HTMLTableElement): Rows =>
  Array.from(table.rows, (row) => Array.from(row.cells, (cell) => (cell.textContent ?? "").trim()));

// A cell starting with one of these would run as a formula in Excel or Sheets.
const guard = (cell: string) => (/^[=+@]|^-\S*[^\d.\s-]/.test(cell) ? `'${cell}` : cell);

export const toCsv = (rows: Rows) =>
  "\uFEFF" + rows.map((r) => r.map((c) => `"${guard(c).replace(/"/g, '""')}"`).join(",")).join("\r\n");

export const toTsv = (rows: Rows) =>
  rows.map((r) => r.map((c) => guard(c).replace(/[\t\r\n]+/g, " ")).join("\t")).join("\n");

const escape = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// Plain HTML table: Excel, Google Sheets, Jira and Confluence all paste it as a real table.
export const toHtml = (rows: Rows) =>
  `<table border="1">${rows
    .map((r, i) => `<tr>${r.map((c) => (i === 0 ? `<th>${escape(guard(c))}</th>` : `<td>${escape(guard(c))}</td>`)).join("")}</tr>`)
    .join("")}</table>`;

function copyByEvent(text: string, html?: string): void {
  const onCopy = (e: ClipboardEvent) => {
    e.preventDefault();
    e.clipboardData?.setData("text/plain", text);
    if (html) e.clipboardData?.setData("text/html", html);
  };
  document.addEventListener("copy", onCopy);
  const copied = document.execCommand("copy");
  document.removeEventListener("copy", onCopy);
  if (!copied) throw new Error("Copy was blocked");
}

export async function copy(text: string, html?: string): Promise<void> {
  // Browsers offer the clipboard API only on localhost and https, not on http://<ip>.
  if (!navigator.clipboard) return copyByEvent(text, html);
  if (html && typeof ClipboardItem !== "undefined") {
    await navigator.clipboard.write([
      new ClipboardItem({
        "text/plain": new Blob([text], { type: "text/plain" }),
        "text/html": new Blob([html], { type: "text/html" }),
      }),
    ]);
  } else {
    await navigator.clipboard.writeText(text);
  }
}

export function download(name: string, content: string, type: string): void {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
