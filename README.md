# TavilyCAD

Find 3D-printable models across CAD-sharing sites with [Tavily](https://tavily.com), and generate parametric CAD from an image using a [Nebius Token Factory](https://tokenfactory.nebius.com) vision model plus [CadQuery](https://cadquery.readthedocs.io). Runs locally; bring your own API keys.

## What it does

- **Search:** one query across GrabCAD, Thingiverse, Printables, MakerWorld, Thangs, Cults3D, MyMiniFactory and Sketchfab, plus an optional “Other sites” section from the open web (a Token Factory model keeps pages that look like model downloads or collections). If a site is missing from the combined results, Search queries it directly. Each result links to the model page on its source site, where you download it. TavilyCAD does not download or mirror models. Settings lets you switch sites off and run a Test sites check.
- **Activity log:** every workflow shows what is happening and who is doing it: Tavily (searches, page extraction), Token Factory (model calls, with model ID and tokens), or TavilyCAD (work on your machine), with timings.
- **Viewer (hidden from the menu, still at `/viewer`):** open STL, OBJ, GLB, STEP (and 3MF, see limits) files in the browser. Shows dimensions, triangle count and printability checks. Files never leave your machine except for the printability analysis, which goes to your own local server.
- **Create from image:** upload a picture and a real-world height. A vision model describes it, a code model writes a CadQuery script, the script runs in a sandbox, and you get an STL and STEP file. Edit by text ("make the plate 10 mm taller") or drag the parameter sliders (no model call), then download the STL or STEP. Every change is kept as a version: Undo and Redo sit above the edit box, and each entry in the history below it has a Restore button. Editing after an undo or restore starts a new branch and keeps the older versions. A Bounds button on the viewer draws a box around the model with its width, depth and height.
- **Logo to 3D:** search for a logo, pick a flat one, and it is traced and extruded into a plate. It opens in the same workspace as Create: parameters (width, depth, base plate, invert), STL and STEP downloads, and an edit box where a Token Factory model changes the model for you (“add a hole for a keychain”).

## Setup

Requires [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for you) and Node.js 20+ (first run only, to build the web app).

```bash
cp .env.example .env     # add your keys and model IDs (see below)
./run.sh                 # installs, builds the UI once, and starts http://127.0.0.1:8000
```

On Windows, run the steps in `run.sh` by hand: `uv sync`, then `cd web && npm install && npm run build`, then `uv run tavilycad`.

**Model IDs are not hard-coded.** Start the app, open `http://127.0.0.1:8000/api/models` to list what your Token Factory key can use, and set `NEBIUS_VISION_MODEL` and `NEBIUS_CODE_MODEL` in `.env`. The vision model must accept images. In our testing `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` worked for both roles and was much faster (15-25 s per call) than the larger reasoning models (1-3 minutes per call). Reasoning models need a big token budget; `NEBIUS_MAX_TOKENS` defaults to 32000.

## Configuration

Set these in `.env` (copy `.env.example`). Only the first four are required.

| Variable | Purpose |
|----------|---------|
| `TAVILY_API_KEY` | Tavily search, extract and image search |
| `NEBIUS_API_KEY` | Token Factory access |
| `NEBIUS_VISION_MODEL` | Token Factory model that reads images (must accept images) |
| `NEBIUS_CODE_MODEL` | Token Factory model that writes the CadQuery scripts and checks open-web pages |
| `NEBIUS_MAX_TOKENS` | Token budget per model call (default 32000; reasoning models need a lot) |
| `BUILD_VOLUME_MM` | Default printer size `X,Y,Z` in mm; the Settings page overrides it |
| `TAVILYCAD_HOST`, `TAVILYCAD_PORT` | Where the server listens (default `127.0.0.1:8000`) |
| `TAVILYCAD_DATA_DIR` | Where Settings and generated models are stored (default `~/.tavilycad`) |

Projects and activity logs are held in memory, so restarting the server clears the current model; downloaded STL and STEP files are unaffected.

## Development

```bash
uv run pytest            # backend tests (no network, fake Tavily and Token Factory)
cd web && npm run dev    # UI on http://localhost:5173, proxies /api to port 8000
cd web && npm run typecheck
```

API docs are at `http://127.0.0.1:8000/docs`. Search-site URL patterns live in `tavilycad/sites.py`. After changing anything in `web/src`, run `npm run build` so the server picks it up (or use `npm run dev`).

The decorative background images and Inter font files in `web/public/` are not part of the repository. Without them the UI still works: the backgrounds are simply blank and text uses the system font. To add your own, put images at `web/public/assets/ascii-world.jpg` and `flower.jpg`, and fonts at `web/public/fonts/Inter-{Regular,Medium,SemiBold}.ttf`.

Project layout: `tavilycad/` is the FastAPI backend, `web/` is the React app, and `tests/` holds the backend tests.

## Safety: running generated code

The model writes Python that your machine executes. TavilyCAD restricts it in layers: static checks (import allowlist, blocked names and attributes), restricted builtins, and a separate process with a scrubbed environment (your API keys are not visible to it), a temporary working directory, a time limit and, on Linux/macOS, CPU and file-size limits. There is no memory limit yet, and the network block is best-effort. This is defense in depth, **not** a hard security boundary. Only run it on a machine and with a model you trust, or inside a VM or container of your own.

## Known limits

- Best for geometric and mechanical objects. Organic shapes (animals, faces) are only approximated.
- The vision model's proportion estimates are rough. In four runs on the same reference image the first-pass width came out 40, 50, 60 and 60 mm against a true 60 mm, and the automatic refine step did not reliably correct it. Use the edit box or the sliders to fix proportions.
- Axis conventions: STL, STEP and 3MF are treated as Z-up; OBJ and GLB as Y-up. A file authored with the other convention shows rotated, with depth and height swapped.
- The workspace has no way to view the generated script (the API still has it). Printability warnings appear in the activity log.
- The Viewer only inspects files; it has no AI editing, because arbitrary meshes cannot be edited reliably through code.
- Open-web results are mostly collection pages (lists of models), not single-model pages.
- Tavily searches cost credits: a normal search is 1 combined call plus a direct call for each site that was missing, plus one open-web call and preview fetches. Test sites runs 8.
- 3MF loading is implemented but untested. Windows is untested.
- The web UI has been checked in headless Chromium at 1440 px wide only.

## License

MIT, see [LICENSE](LICENSE).
