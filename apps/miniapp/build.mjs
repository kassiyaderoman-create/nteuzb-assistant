// Builds the Mini App into dist/ with esbuild (hashed bundle, CSP-safe, no inline scripts).
//   node build.mjs            production build
//   node build.mjs --watch    rebuild on change (serve dist/ with any static server)
//   node build.mjs --tests    bundle tests/*.test.tsx for `node --test`
// VITE_API_URL / API_URL: the NTEUZB API origin, e.g. https://api.example.uz
import { build, context } from "esbuild";
import { createHash } from "node:crypto";
import { cp, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";

const nodePaths = (process.env.NODE_PATH ?? "").split(":").filter(Boolean);
const apiUrl = (process.env.API_URL ?? process.env.VITE_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
const botUsername = process.env.BOT_USERNAME ?? "NTEUZB_assistant_bot";
const define = {
  "process.env.NODE_ENV": JSON.stringify(process.argv.includes("--watch") ? "development" : "production"),
  __API_URL__: JSON.stringify(apiUrl),
  __BOT_USERNAME__: JSON.stringify(botUsername),
};

if (process.argv.includes("--tests")) {
  await rm(".test-build", {recursive: true, force: true});
  const entries = (await readdir("tests")).filter(name => name.endsWith(".test.tsx") || name.endsWith(".test.ts"));
  await build({entryPoints: entries.map(name => "tests/" + name), outdir: ".test-build", bundle: true, platform: "node",
    format: "esm", outExtension: {".js": ".mjs"}, jsx: "automatic", nodePaths, define: {...define, "process.env.NODE_ENV": '"test"'},
    banner: {js: "import { createRequire } from 'node:module'; const require = createRequire(import.meta.url);"}, logLevel: "warning"});
  process.exit(0);
}

const options = {
  entryPoints: ["src/main.tsx"], bundle: true, minify: true, sourcemap: false, format: "esm", target: ["es2020", "safari15"],
  jsx: "automatic", nodePaths, define, outdir: "dist/assets", entryNames: "app-[hash]", assetNames: "[name]-[hash]",
  metafile: true, legalComments: "none", logLevel: "info",
};

async function writeHtml(metafile) {
  const outputs = Object.keys(metafile.outputs);
  const js = outputs.find(path => path.endsWith(".js")).replace("dist/", "/");
  const css = outputs.find(path => path.endsWith(".css"))?.replace("dist/", "/");
  let html = await readFile("index.html", "utf8");
  html = html.replace("<!-- STYLES -->", css ? `<link rel="stylesheet" href="${css}">` : "")
    .replace("<!-- SCRIPTS -->", `<script type="module" src="${js}"></script>`)
    .replaceAll("__API_ORIGIN__", new URL(apiUrl).origin);
  await writeFile("dist/index.html", html);
  const headers = (await readFile("public/_headers", "utf8")).replaceAll("__API_ORIGIN__", new URL(apiUrl).origin);
  await writeFile("dist/_headers", headers);
  console.log("dist/index.html ->", js, css ?? "", "hash", createHash("sha256").update(html).digest("hex").slice(0, 8));
}

await rm("dist", {recursive: true, force: true});
await mkdir("dist", {recursive: true});
await cp("public", "dist", {recursive: true});
if (process.argv.includes("--watch")) {
  const ctx = await context({...options, minify: false, plugins: [{name: "html", setup(b) { b.onEnd(r => r.metafile && writeHtml(r.metafile)); }}]});
  await ctx.watch();
} else {
  const result = await build(options);
  await writeHtml(result.metafile);
}
