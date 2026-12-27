# Curriculum publishing

The curriculum repository renders lessons, uploads them as one revision, then sends this
application a signed notice. The application checks the revision and updates its database.

The `ds-curriculum` repository contains the tools and the GitHub Actions workflow that do this. They
import the rules in `app/schemas/`, so changes there affect both repositories.

## Manifest

`curriculum_manifest.yaml` defines the curriculum as paths, courses, sections and lessons. See the
[sample manifest](examples/curriculum_manifest.yaml).

| Field | Applies to | Notes |
|---|---|---|
| `key` | all | Required. Permanent identity, unique within its level. Never change or reuse it. |
| `title` | all | Required. |
| `slug` | paths, courses, lessons | Required. Part of the URL. Lesson slugs are unique platform-wide. |
| `description` | paths, courses | |
| `is_default` | paths | At most one path. |
| `source` | lessons | Required. Relative path of the `.qmd` file. |
| `is_project` | lessons | Learners can submit solutions to projects. |
| `learning_objectives` | lessons | List of sentences. |
| `prerequisites` | lessons | List of lesson keys, without cycles. |
| `estimated_minutes` | lessons | |
| `colab_url` | lessons | Must use `https`. |

Items appear in the order they are listed. Unknown fields and repeated YAML keys are errors.

## Revision files

Each revision has its own folder in storage, named after its Git commit. Its files never change.

```text
revisions/<commit>/
├── curriculum_manifest.yaml
├── publication.json
└── ...rendered lessons and their assets
```

`publication.json` lists the checksum of the manifest, and the location and checksum of every
lesson. `about` does the same for the page shown at `/about`, and can be left out:

```json
{
  "manifest_sha256": "<sha256 of curriculum_manifest.yaml>",
  "lessons": {
    "mean-and-median": { "path": "paths/statistics/lesson-01.html", "sha256": "<sha256>" }
  },
  "about": { "path": "about.html", "sha256": "<sha256>" }
}
```

Files are read from the directory in `CONTENT_DIR`, or from S3-compatible storage such as Cloudflare R2
when the `STORAGE_*` settings are set. The application only reads, so give it read-only credentials.

## What lessons can contain

Each lesson file is an HTML fragment without its title, which the page adds. In Quarto, use these
options, with a template that contains only `$body$`, and publish only the contents of the `<body>`
element that Quarto adds:

```yaml
format:
  html:
    template: fragment.html
    theme: none
    minimal: true
    html-math-method: mathjax
```

- **Equations** stay as LaTeX in the HTML, and KaTeX draws them in the browser.
- **Scripts never run.** The browser blocks them, so HTML widgets do not work.
- **Python cells** can be edited and run by learners. They are `<div class="cell">` elements that
  contain `<pre class="python">`, as Quarto writes them. Code finds data through paths such as
  `resources/data.csv`, so those files belong in the revision too.
- **Interactive charts** are Plotly figures stored as data, which the platform draws:

  ```html
  <div data-plotly role="img" aria-label="What the chart shows">
    <script type="application/json">{"data": [], "layout": {}}</script>
  </div>
  ```

- **Callouts** are `<div class="callout">` elements, or `<details>` when they are collapsible.
- **Images and CSV files** are published in the same revision and linked with relative paths. Other
  file types are not served.
- **Links to other lessons** can use the relative path of their `.qmd` or `.html` file.

A lesson that is missing, or differs from its published checksum, is replaced by a notice and logged.

## Notice

After uploading everything, send `POST /webhooks/curriculum`:

```json
{
  "repository": "owner/ds-curriculum",
  "revision": "<40-character commit hash>",
  "sequence": 42,
  "publication_sha256": "<sha256 of publication.json>"
}
```

- `sequence` must increase with every publication, for example the GitHub Actions run number.
- The `X-Hub-Signature-256` header is `sha256=` followed by the hexadecimal HMAC-SHA256 of the
  exact request body, using `WEBHOOK_SECRET` as the key.
- `repository` must equal `CURRICULUM_REPOSITORY`.

The signature covers `publication.json` through its checksum, and therefore the manifest and the
checksum of every page.

| Status | Meaning |
|---|---|
| 200 | `outcome` is `applied`, `already_applied` or `outdated`. The last two change nothing. |
| 401 | The signature is missing or wrong. |
| 403 | The repository is not allowed to publish. |
| 413 | The payload is larger than 16 KiB. |
| 422 | The payload or the published files are invalid. `detail` explains why. |
| 503 | Publishing is not configured, or storage could not be read. |

## How a revision is applied

- A revision is applied completely or not at all. Failures are recorded in `curriculum_syncs`.
- Only one revision is applied at a time, and an older one never replaces a newer one.
- Items are matched by `key`, so they can be renamed, reordered and moved freely.
- Items missing from the manifest are archived. Listing them again restores them.
- To return to an earlier revision, publish it again with a higher `sequence`.
