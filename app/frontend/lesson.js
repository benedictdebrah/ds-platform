// Draws the equations and charts in lessons, and keeps lesson navigation accessible.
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

// Without a page load, nothing else tells screen readers that the page has changed.
document.addEventListener("htmx:afterSettle", (event) => {
  if (event.detail.boosted) document.querySelector("#app-lesson h1")?.focus();
});
