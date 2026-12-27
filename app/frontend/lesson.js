// Draws the equations and charts in lessons, and supports navigation, dialogs and forms.
// Lessons contain data only: their equations are LaTeX text and their charts are JSON.

const KATEX_URL = "/static/vendor/katex/katex.min.js";
const PLOTLY_URL = "/static/vendor/plotly.js-strict-dist-min/plotly.min.js";

const scripts = new Map();

/** Load a library once, the first time a lesson needs it. */
function loadScript(url) {
  if (!scripts.has(url)) {
    scripts.set(
      url,
      new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = url;
        script.onload = resolve;
        script.onerror = () => {
          scripts.delete(url);
          reject(new Error(`Could not load ${url}`));
        };
        document.head.append(script);
      }),
    );
  }
  return scripts.get(url);
}

/** Pandoc writes equations as \(...\) or \[...\] inside elements with the class "math". */
async function drawEquations(root) {
  const equations = root.querySelectorAll(".lesson-content .math:not([data-drawn])");
  if (equations.length === 0) return;
  await loadScript(KATEX_URL);
  for (const equation of equations) {
    const source = equation.textContent.trim().replace(/^\\[([]|\\[)\]]$/g, "");
    equation.dataset.drawn = "";
    window.katex.render(source, equation, {
      displayMode: equation.classList.contains("display"),
      throwOnError: false,
    });
  }
}

/** Plotly cuts off titles that do not fit, so on small screens they would be unreadable. */
function showTitleAbove(chart, layout) {
  const text = layout.title?.text ?? layout.title;
  if (typeof text !== "string") return;
  const title = document.createElement("p");
  title.className = "chart-title";
  // Titles can contain simple HTML. Screen readers already get them from the chart's label.
  title.textContent = new DOMParser().parseFromString(text, "text/html").body.textContent;
  title.setAttribute("aria-hidden", "true");
  chart.before(title);
  delete layout.title;
  layout.margin = { t: 30, ...layout.margin };
}

/** Charts are <div data-plotly> elements holding a JSON figure in a script element. */
async function drawCharts(root) {
  const charts = root.querySelectorAll(".lesson-content [data-plotly]:not([data-drawn])");
  if (charts.length === 0) return;
  await loadScript(PLOTLY_URL);
  for (const chart of charts) {
    const source = chart.querySelector('script[type="application/json"]');
    if (!source) continue;
    chart.dataset.drawn = "";
    try {
      const { data, layout } = JSON.parse(source.textContent);
      showTitleAbove(chart, layout);
      await window.Plotly.newPlot(chart, data, layout, { responsive: true, displaylogo: false });
    } catch (error) {
      console.error("A chart could not be drawn", error);
      chart.append("This chart could not be drawn.");
    }
  }
}

function drawLesson(root) {
  for (const draw of [drawEquations, drawCharts]) {
    draw(root).catch((error) => console.error(error));
  }
}

document.addEventListener("htmx:load", (event) => drawLesson(event.detail.elt));

// Load anything that is not a lesson as a normal page, such as errors and linked data files.
document.addEventListener("htmx:beforeSwap", (event) => {
  const { boosted, serverResponse, xhr } = event.detail;
  if (!boosted || (xhr.status < 400 && serverResponse.includes('id="app-lesson"'))) return;
  event.preventDefault();
  window.location.assign(event.detail.pathInfo.finalRequestPath);
});

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-opens], [data-closes]");
  if (!button) return;
  const { opens, closes } = button.dataset;
  const dialog = document.getElementById(opens ?? closes);
  if (opens) dialog?.showModal();
  else dialog?.close();
});

// A form that comes back with mistakes replaces its open dialog, so the new one is opened.
document.addEventListener("htmx:load", (event) => {
  const dialog = event.detail.elt.querySelector("dialog[data-open]");
  if (!dialog) return;
  dialog.showModal();
  dialog.querySelector("[aria-invalid]")?.focus();
});

document.addEventListener("htmx:beforeSwap", (event) => {
  if (event.detail.xhr.status === 422) event.detail.shouldSwap = true;
});

// Say so when a change could not be saved.
for (const name of ["htmx:responseError", "htmx:sendError", "htmx:beforeRequest"]) {
  document.addEventListener(name, (event) => {
    const message = event.target.querySelector?.("[data-error]");
    const invalid = event.detail.xhr?.status === 422;
    if (!message || invalid) return;
    message.textContent =
      name === "htmx:beforeRequest" ? "" : "This could not be saved. Please try again.";
  });
}

// Saving replaces the button that was used, so focus moves to the one in its place.
document.addEventListener("htmx:afterSettle", (event) => {
  if (event.detail.boosted || document.activeElement !== document.body) return;
  document.getElementById(`${event.detail.target.id}-button`)?.focus({ preventScroll: true });
});

// Without a page load, nothing else tells screen readers that the page has changed.
document.addEventListener("htmx:afterSettle", (event) => {
  if (event.detail.boosted) document.querySelector("#app-lesson h1")?.focus();
});
