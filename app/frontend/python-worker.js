// Runs lesson code with Pyodide, away from the page.
// The browser limits this worker to static files and published lesson files (see headers.py), so
// code in it cannot act for the learner. The page treats everything it sends as data.

import { loadPyodide } from "/static/vendor/pyodide/pyodide.mjs";

const RUNNER = `
import ast, contextlib, io, linecache, os, sys, traceback, warnings

MAX_TEXT = 100_000
os.environ["MPLBACKEND"] = "agg"
warnings.filterwarnings("ignore")


class Printed(io.TextIOBase):
    """Collects printed text, and sends it in order with charts and tables."""

    def __init__(self, send):
        self._send, self._parts, self._left = send, [], MAX_TEXT

    def writable(self):
        return True

    def write(self, text):
        if self._left > 0:
            self._parts.append(text[: self._left])
            self._left -= len(text)
            if self._left <= 0:
                self._parts.append("\\n... The rest was cut off.")
        return len(text)

    def deliver(self):
        text = "".join(self._parts)
        self._parts.clear()
        if text:
            self._send("text", text)


def connect_charts(out, send):
    """Send charts to the page when a lesson shows them."""
    if "matplotlib" in sys.modules:
        import matplotlib.pyplot as plt

        def show(*args, **kwargs):
            out.deliver()
            for number in plt.get_fignums():
                image = io.BytesIO()
                plt.figure(number).savefig(image, format="png", dpi=144, bbox_inches="tight")
                send("image", image.getvalue())
            plt.close("all")

        plt.show = show
    if "plotly" in sys.modules:
        from plotly.basedatatypes import BaseFigure

        def show_figure(self, *args, **kwargs):
            out.deliver()
            send("chart", self.to_json())

        BaseFigure.show = show_figure


def display(value, out, send):
    if value is None:
        return
    out.deliver()
    if hasattr(value, "to_plotly_json") and hasattr(value, "show"):
        value.show()
    elif hasattr(value, "_repr_html_") and (html := value._repr_html_()):
        send("table", html)
    else:
        send("text", repr(value))


def explain(error, name):
    """Return a traceback without the parts that belong to this runner."""
    details = traceback.TracebackException.from_exception(error)
    while details.stack and details.stack[0].filename != name:
        details.stack.pop(0)
    return "".join(details.format())


def run_cell(source, namespace, name, send):
    out = Printed(send)
    linecache.cache[name] = (len(source), None, source.splitlines(keepends=True), name)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            tree = ast.parse(source, name)
            last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
            # Imports first, so that charts can be connected before the rest of the cell runs.
            imports = [node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))]
            exec(compile(ast.Module(imports, []), name, "exec"), namespace)
            connect_charts(out, send)
            exec(compile(tree, name, "exec"), namespace)
            if last is not None:
                display(eval(compile(ast.Expression(last.value), name, "eval"), namespace), out, send)
            if "matplotlib.pyplot" in sys.modules:
                sys.modules["matplotlib.pyplot"].show()
            return True
        except BaseException as error:
            out.deliver()
            send("error", explain(error, name))
            return False
        finally:
            out.deliver()
`;

let python;
let runCell;
let namespace;
let currentLesson;
let cells = 0;

async function start() {
  const pyodide = await loadPyodide();
  const runner = pyodide.toPy({});
  pyodide.runPython(RUNNER, { globals: runner });
  runCell = runner.get("run_cell");
  return pyodide;
}

/** Fetch the data files that a cell mentions, unless they are there already. */
async function addFiles(pyodide, files) {
  for (const { path, url } of files) {
    if (pyodide.FS.analyzePath(path).exists) continue;
    const response = await fetch(url);
    // Python then reports the missing file in its own words.
    if (!response.ok) continue;
    const content = new Uint8Array(await response.arrayBuffer());
    const folder = path.split("/").slice(0, -1).join("/");
    if (folder) pyodide.FS.mkdirTree(folder);
    pyodide.FS.writeFile(path, content);
  }
}

async function run({ id, lesson, code, files }) {
  const say = (text) => postMessage({ id, type: "status", text });
  say("Loading Python. The first time can take a minute.");
  python ??= start();
  const pyodide = await python;
  if (lesson !== currentLesson) {
    currentLesson = lesson;
    namespace?.destroy();
    namespace = pyodide.toPy({ __name__: "__main__" });
  }
  await pyodide.loadPackagesFromImports(code, { messageCallback() {}, errorCallback: console.error });
  await addFiles(pyodide, files);
  say("Running");
  cells += 1;
  const send = (kind, value) => {
    const content = value?.toJs ? value.toJs() : value;
    value?.destroy?.();
    postMessage({ id, type: "output", kind, content });
  };
  return runCell(code, namespace, `<cell ${cells}>`, send);
}

// One cell at a time, in the order in which they were started.
let queue = Promise.resolve();
self.onmessage = ({ data }) => {
  queue = queue.then(async () => {
    try {
      postMessage({ id: data.id, type: "done", succeeded: await run(data) });
    } catch (error) {
      console.error(error);
      python = undefined;
      const content = "Python could not be loaded. Check your connection and try again.";
      postMessage({ id: data.id, type: "output", kind: "error", content });
      postMessage({ id: data.id, type: "done", succeeded: false });
    }
  });
};
