// Makes the code in lessons editable and runnable, as in a notebook.
// Python runs in a worker in the learner's browser. Nothing is sent to the server.

const DATA_FILE = /["'](resources\/[\w./-]+)["']/g;
const TABLE_PARTS = new Set(["TABLE", "THEAD", "TBODY", "TFOOT", "TR", "TH", "TD"]);

let worker;
let nextId = 1;
/** Cells that ran since Python started, and those that are waiting for a result. */
let finished = new WeakSet();
const waiting = new Map();

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

/** Copy the cells and text of a table, and nothing else that the HTML contains. */
function copyTable(source) {
  const copy = document.createElement(source.tagName);
  for (const name of ["colspan", "rowspan"]) {
    if (source.hasAttribute(name)) copy.setAttribute(name, source.getAttribute(name));
  }
  const parts = [...source.children].filter((child) => TABLE_PARTS.has(child.tagName));
  if (parts.length > 0) copy.append(...parts.map(copyTable));
  else copy.textContent = source.textContent;
  return copy;
}

const show = {
  text(output, content) {
    output.append(element("pre", "", content));
  },
  error(output, content) {
    output.append(element("pre", "cell-error", content));
  },
  image(output, content) {
    const image = document.createElement("img");
    image.alt = "Chart drawn by the code above";
    image.src = URL.createObjectURL(new Blob([content], { type: "image/png" }));
    image.onload = () => URL.revokeObjectURL(image.src);
    output.append(image);
  },
  table(output, content) {
    const page = new DOMParser().parseFromString(content, "text/html");
    const table = page.querySelector("table");
    output.append(table ? copyTable(table) : element("pre", "", page.body.textContent));
  },
  chart(output, content) {
    const chart = element("div");
    chart.dataset.plotly = "";
    const source = document.createElement("script");
    source.type = "application/json";
    source.textContent = content;
    chart.append(source);
    output.append(chart);
    drawCharts(document).catch((error) => console.error(error));
  },
};

function startWorker() {
  worker = new Worker("/static/python-worker.js", { type: "module" });
  worker.onmessage = ({ data }) => {
    const job = waiting.get(data.id);
    if (!job) return;
    if (data.type === "status") job.cell.say(data.text);
    else if (data.type === "output" && !job.quiet) show[data.kind]?.(job.cell.output, data.content);
    else if (data.type === "done") finishJob(data.id, data.succeeded ? "Done" : "Stopped by an error");
  };
  worker.onerror = () => stopPython("Python could not be started in this browser.");
}

function finishJob(id, message) {
  const { cell, quiet } = waiting.get(id);
  waiting.delete(id);
  if (!quiet) cell.finish(message);
}

function stopPython(message) {
  worker?.terminate();
  worker = undefined;
  finished = new WeakSet();
  for (const id of [...waiting.keys()]) finishJob(id, message);
}

class Cell {
  constructor(lesson, pre, results) {
    this.lesson = lesson;
    this.pre = pre;
    this.results = results;
    this.original = pre?.querySelector("code").textContent ?? "";
    this.editor = element("textarea", "cell-editor");
    this.editor.value = this.original;
    this.editor.spellcheck = false;
    this.editor.autocapitalize = "off";
    this.editor.setAttribute("aria-label", "Python code");
    this.editor.setAttribute("aria-description", "Press Shift and Enter to run. Press Escape, then Tab, to leave.");
    this.output = element("div", "cell-output");
    this.output.hidden = true;
    this.status = element("span", "cell-status");
    this.status.setAttribute("role", "status");
    this.runButton = this.button("Run", () => (this.running ? stopPython("Stopped") : this.run()));
    this.editButton = this.button("Edit", () => this.edit());
    this.resetButton = this.button("Reset", () => this.reset());
    this.resetButton.hidden = true;
    this.toolbar = element("div", "cell-toolbar");
    this.toolbar.append(this.runButton, this.editButton, this.resetButton, this.status);
    this.connectEditor();
  }

  button(text, action) {
    const button = element("button", "cell-button", text);
    button.type = "button";
    button.addEventListener("click", action);
    return button;
  }

  get code() {
    return this.editor.value;
  }

  say(text) {
    if (this.status.textContent !== text) this.status.textContent = text;
  }

  fitEditor() {
    this.editor.rows = Math.max(this.code.split("\n").length, this.pre ? 1 : 4);
  }

  edit() {
    this.fitEditor();
    if (this.pre) this.pre.hidden = true;
    this.editor.hidden = false;
    this.editButton.hidden = true;
    this.resetButton.hidden = false;
    this.editor.focus();
  }

  reset() {
    if (this.running) stopPython("");
    this.editor.value = this.original;
    this.output.replaceChildren();
    this.output.hidden = true;
    for (const result of this.results) result.hidden = false;
    if (this.pre) {
      this.pre.hidden = false;
      this.editor.hidden = true;
      this.editButton.hidden = false;
    }
    this.resetButton.hidden = true;
    this.say("");
    this.runButton.focus();
  }

  connectEditor() {
    let mayLeave = false;
    this.editor.addEventListener("input", () => this.fitEditor());
    this.editor.addEventListener("keydown", (event) => {
      const leaving = mayLeave;
      mayLeave = event.key === "Escape" || (mayLeave && event.key === "Shift");
      if (event.key === "Enter" && (event.shiftKey || event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        if (!this.running) this.run();
      } else if (event.key === "Enter" && !event.isComposing) {
        // Keep the indentation, and add a level after a colon.
        const before = this.code.slice(0, this.editor.selectionStart).split("\n").pop();
        const indent = before.match(/^ */)[0] + (/:\s*(#.*)?$/.test(before) ? "    " : "");
        event.preventDefault();
        this.type(`\n${indent}`);
      } else if (event.key === "Tab" && !event.shiftKey && !leaving) {
        event.preventDefault();
        this.type("    ");
      }
    });
  }

  type(text) {
    // The only way to insert text that can still be undone. The fallback cannot be.
    if (!document.execCommand("insertText", false, text)) {
      const { selectionStart, selectionEnd } = this.editor;
      this.editor.setRangeText(text, selectionStart, selectionEnd, "end");
      this.fitEditor();
    }
  }

  run() {
    for (const cell of this.earlierCells()) cell.send(true);
    this.running = true;
    this.runButton.textContent = "Stop";
    this.resetButton.hidden = false;
    for (const result of this.results) result.hidden = true;
    this.output.replaceChildren();
    this.output.hidden = false;
    this.send(false);
  }

  /** Cells above this one that have not run yet. Solutions only count for each other. */
  earlierCells() {
    const { cells } = this.lesson;
    const place = this.pre?.closest("details");
    return cells.slice(0, cells.indexOf(this)).filter((cell) => {
      const box = cell.pre?.closest("details");
      return cell.pre && !finished.has(cell) && (!box || box === place);
    });
  }

  send(quiet) {
    if (!worker) startWorker();
    const id = nextId++;
    waiting.set(id, { cell: this, quiet });
    finished.add(this);
    const paths = new Set([...this.code.matchAll(DATA_FILE)].map((match) => match[1]));
    const files = [...paths].map((path) => ({ path, url: `${this.lesson.files}${path}` }));
    worker.postMessage({ id, lesson: this.lesson.id, code: this.code, files });
  }

  finish(message) {
    this.running = false;
    this.runButton.textContent = "Run";
    this.say(message);
  }
}

/** Put an empty cell where learners practice: before the first solution, or at the end. */
function addScratchCell(lesson, content) {
  const cell = new Cell(lesson, null, []);
  cell.editor.placeholder = "# Write your own code here";
  cell.editButton.remove();
  cell.fitEditor();
  const box = element("div", "cell");
  const title = element("p", "cell-title", "Try it yourself");
  box.append(title, cell.editor, cell.toolbar, cell.output);
  const practice = [...content.querySelectorAll("h2")].find((h) => h.textContent.trim() === "Practice");
  let place = practice?.nextElementSibling;
  while (place && !place.matches("details, h2")) place = place.nextElementSibling;
  if (practice && !place) practice.parentElement.append(box);
  else if (place) place.before(box);
  else content.append(box);
  lesson.cells.push(cell);
}

function prepareLesson(root) {
  const content = root.querySelector(".lesson-content[data-files]:not([data-notebook])");
  if (!content || !window.Worker) return;
  content.dataset.notebook = "";
  if (waiting.size > 0) stopPython("");
  finished = new WeakSet();
  // A new name gives every visit its own variables.
  const lesson = { id: `${window.location.pathname}#${nextId++}`, files: content.dataset.files, cells: [] };
  for (const box of content.querySelectorAll(".cell")) {
    const pre = box.querySelector("pre.python");
    if (!pre) continue;
    const source = pre.closest("div.sourceCode") ?? pre;
    const cell = new Cell(lesson, pre, [...box.querySelectorAll(":scope > .cell-output")]);
    cell.editor.hidden = true;
    pre.after(cell.editor);
    source.after(cell.toolbar, cell.output);
    lesson.cells.push(cell);
  }
  addScratchCell(lesson, content);
}

document.addEventListener("htmx:load", (event) => prepareLesson(event.detail.elt));
