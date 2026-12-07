#!/usr/bin/env node
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, readdir, rename, rm, stat, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import { readMarkdown } from "./web/document.mjs";

const scripts = dirname(fileURLToPath(import.meta.url));
const source = join(scripts, "web");
const teal = join(scripts, "../assets/teal.css");
const DATA_PLACEHOLDER = '{"audioTranscribeTemplate":true}';
const THEME_PLACEHOLDER = "/* AUDIO_THEME */";
const defaultCache = join(homedir(), ".audio-transcribe");
const viewports = [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
  { width: 320, height: 740 },
];

async function exists(path) {
  try {
    await stat(path);
    return true;
  } catch (error) {
    if (error.code === "ENOENT") return false;
    throw error;
  }
}

async function hashDirectory(path, hash, prefix = "") {
  const entries = await readdir(path, { withFileTypes: true });
  for (const item of entries.sort((a, b) => a.name.localeCompare(b.name, "en"))) {
    if (["node_modules", "dist"].includes(item.name)) continue;
    const relative = join(prefix, item.name);
    if (item.isDirectory()) {
      await hashDirectory(join(path, item.name), hash, relative);
    } else if (item.isFile()) {
      hash.update(relative).update("\0").update(await readFile(join(path, item.name))).update("\0");
    }
  }
}

function run(program, args, directory) {
  const result = spawnSync(program, args, {
    cwd: directory,
    stdio: "inherit",
    env: { ...process.env, PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD: "1" },
    shell: process.platform === "win32" && program === "pnpm",
  });
  if (result.error) throw new Error("无法运行 " + program, { cause: result.error });
  if (result.status !== 0) throw new Error(program + " " + args.join(" ") + " 失败");
}

async function webRuntime(cache, offline) {
  const hash = createHash("sha256");
  hash.update(process.platform + "/" + process.arch + "/" + process.versions.node + "\0");
  await hashDirectory(source, hash);
  const root = join(cache, "web");
  const release = join(root, hash.digest("hex").slice(0, 24));
  if (await exists(join(release, "dist/index.html"))) return release;
  await mkdir(root, { recursive: true });
  const work = await mkdtemp(join(root, ".build-"));
  try {
    await cp(source, work, {
      recursive: true,
      filter: (name) => !/(?:^|[/\\])(?:node_modules|dist)$/.test(name),
    });
    run("pnpm", ["install", "--frozen-lockfile", "--ignore-scripts", ...(offline ? ["--offline"] : [])], work);
    run("pnpm", ["exec", "vite", "build"], work);
    try {
      await rename(work, release);
    } catch (error) {
      if (!["EEXIST", "ENOTEMPTY", "EPERM"].includes(error.code) || !(await exists(join(release, "dist/index.html")))) {
        throw error;
      }
    }
  } finally {
    await rm(work, { recursive: true, force: true });
  }
  return release;
}

function jsonInScript(value) {
  return JSON.stringify(value).replace(/[<>&\u2028\u2029]/gu, (char) => {
    return "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0");
  });
}

function htmlText(value) {
  return value.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

async function writeHtml(target, html) {
  const directory = dirname(target);
  await mkdir(directory, { recursive: true });
  const work = await mkdtemp(join(directory, ".audio-html-"));
  try {
    const temporary = join(work, "page.html");
    await writeFile(temporary, html, { encoding: "utf8", mode: 0o600 });
    await rename(temporary, target);
  } finally {
    await rm(work, { recursive: true, force: true });
  }
}

async function build(input, values) {
  const target = resolve(values.output ?? input.slice(0, -3) + ".html");
  if (!/\.html?$/i.test(target) || target === input || (values["theme-css"] && target === resolve(values["theme-css"]))) {
    throw new Error("请指定独立的 HTML 输出路径。");
  }
  const theme = values.theme ?? "light";
  if (!["light", "dark", "teal"].includes(theme)) throw new Error("主题可选 light、dark、teal。");
  const data = readMarkdown(values.pandoc ?? process.env.PANDOC ?? "pandoc", input, theme);
  const themeCSS = (await readFile(teal, "utf8")) + (
    values["theme-css"] ? "\n" + await readFile(values["theme-css"], "utf8") : ""
  );
  if (/<\/style/i.test(themeCSS)) throw new Error("主题文件需要是独立 CSS。");
  const runtime = await webRuntime(resolve(values["cache-dir"] ?? defaultCache), values.offline);
  const [template, license, notices, bundledLicenses] = await Promise.all([
    readFile(join(runtime, "dist/index.html"), "utf8"),
    readFile(join(scripts, "../LICENSE"), "utf8"),
    readFile(join(scripts, "../THIRD_PARTY_NOTICES.txt"), "utf8"),
    readFile(join(runtime, "dist/.vite/license.md"), "utf8"),
  ]);
  assert(template.includes(DATA_PLACEHOLDER) && template.includes(THEME_PLACEHOLDER), "网页模板缺少内嵌数据或主题入口");
  const licenses = [license, notices, bundledLicenses].join("\n").replaceAll("-->", "--&gt;");
  const html = template.replace(DATA_PLACEHOLDER, () => jsonInScript(data))
    .replace(THEME_PLACEHOLDER, () => themeCSS)
    .replace("<title>录音摘要和转录文本</title>", () => "<title>" + htmlText(data.title) + "</title>")
    .replace("</body>", () => "<!-- Licenses\n" + licenses + "\n-->\n</body>");
  await writeHtml(target, html);
  console.log(target);
}

function rowBadge(page, id) {
  return page.locator('[data-turn="' + id + '"] button.speaker-badge');
}

async function waitBadge(page, id, name) {
  await page.waitForFunction(
    ([row, expected]) => document.getElementById(row)?.querySelector(".speaker-name")?.textContent === expected,
    [id, name],
  );
}

async function allRows(page) {
  return page.locator("[data-turn]").evaluateAll((rows) => rows.map((row) => ({
    recording: row.closest("[data-recording]").dataset.recording,
    id: row.dataset.turn, time: row.querySelector("[data-time]").textContent,
    speaker: row.querySelector(".speaker-name").textContent, text: row.querySelector("[data-text]").textContent,
  })));
}

async function openEdit(page, id) {
  await rowBadge(page, id).click();
  const dialog = page.getByRole("dialog", { name: "修改发言人" });
  await dialog.waitFor();
  return dialog;
}

async function edit(page, id, name, single, pick = false) {
  const dialog = await openEdit(page, id);
  const checkbox = dialog.getByRole("checkbox", { name: "仅修改此处" });
  assert.equal(await checkbox.isChecked(), false, "默认应给整段录音的发言人改名");
  if (single) await checkbox.check();
  if (pick) {
    await dialog.getByRole("group", { name: "选择已有发言人" }).getByRole("button", { name, exact: true }).click();
  } else {
    await dialog.getByRole("textbox", { name: "发言人名称" }).fill(name);
  }
  await dialog.getByRole("button", { name: "保存" }).click();
  await dialog.waitFor({ state: "hidden" });
  await waitBadge(page, id, name);
}

async function checkSpeakerEdits(page, data, expected) {
  const group = data.recordings.flatMap((recording) => Object.values(
    Object.groupBy(recording.turns, (row) => row.speaker),
  )).sort((left, right) => right.length - left.length)[0];
  if (!group) return { single: false, group: 0, cross: 0, choose: false };
  const [first, second] = group;
  const affected = new Set(group.map((row) => row.id));
  const owner = expected.find((row) => row.id === first.id).recording;
  const cross = expected.filter((row) => row.recording !== owner).length;
  const singleName = "单条验收姓名";
  const groupName = "整段验收姓名";
  await edit(page, first.id, singleName, true);
  const renamedOne = expected.map((row) => row.id === first.id ? { ...row, speaker: singleName } : row);
  assert.deepEqual(await allRows(page), renamedOne, "单条改名只能影响当前记录");
  await page.reload();
  await waitBadge(page, first.id, singleName);
  assert.deepEqual(await allRows(page), renamedOne);

  await edit(page, (second ?? first).id, groupName, false);
  const renamedGroup = renamedOne.map((row) => affected.has(row.id) && (row.id !== first.id || !second)
    ? { ...row, speaker: groupName } : row);
  assert.deepEqual(await allRows(page), renamedGroup, "整段改名必须尊重单条覆盖和录音边界");
  await page.reload();
  await waitBadge(page, (second ?? first).id, groupName);
  assert.deepEqual(await allRows(page), renamedGroup, "刷新后需要完整保留改名");

  let choose = false;
  if (second) {
    await edit(page, first.id, groupName, true, true);
    assert.deepEqual(await allRows(page), renamedGroup.map((row) => row.id === first.id
      ? { ...row, speaker: groupName } : row));
    choose = true;
  } else {
    const existing = renamedGroup.find((row) => row.recording === owner && row.speaker !== groupName);
    if (existing) {
      await edit(page, first.id, existing.speaker, true, true);
      choose = true;
    }
  }
  return { single: true, group: group.length, cross, choose };
}

async function noOverflow(page, width) {
  const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
  assert(scrollWidth <= width, width + "px 下网页出现横向溢出（" + scrollWidth + "px）");
}

async function check(input, values) {
  const runtime = await webRuntime(resolve(values["cache-dir"] ?? defaultCache), values.offline);
  const require = createRequire(join(runtime, "package.json"));
  const { chromium } = require("playwright");
  const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
  const browser = await chromium.launch({ headless: true, executablePath }).catch((error) => {
    throw new Error("Chromium 启动失败。可运行 install-browser，或指定 PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH。", { cause: error });
  });
  const snapshots = values.screenshots && resolve(values.screenshots);
  if (snapshots) await mkdir(snapshots, { recursive: true });
  const address = pathToFileURL(input).href;
  try {
    for (const viewport of viewports) {
      const context = await browser.newContext({ viewport, offline: true, serviceWorkers: "block" });
      context.setDefaultTimeout(12000);
      const requests = [];
      const exceptions = [];
      context.on("request", (request) => {
        if (/^(https?|wss?|ftp):/i.test(request.url())) requests.push(request.url());
      });
      await context.route(/^(https?|wss?|ftp):/i, (route) => route.abort());
      await context.addInitScript(() => {
        window.audioResourceViolations = [];
        window.addEventListener("securitypolicyviolation", (event) => {
          window.audioResourceViolations.push(event.violatedDirective + ": " + event.blockedURI);
        });
      });
      const page = await context.newPage();
      page.on("pageerror", (error) => exceptions.push(error.message));
      await page.goto(address);
      const data = await page.locator("#recording-data").evaluate((element) => JSON.parse(element.textContent));
      await page.getByRole("heading", { name: data.title, exact: true, level: 1 }).waitFor();
      const expected = data.recordings.flatMap((recording) => recording.turns.map((row) => ({
        recording: recording.id, ...row,
      })));
      assert.deepEqual(await allRows(page), expected, "网页显示的转录记录与内嵌定稿不一致");
      await noOverflow(page, viewport.width);

      const theme = page.getByRole("button", { name: "切换主题" });
      for (const [name, id] of [["深色", "dark"], ["青绿", "teal"]]) {
        await theme.click();
        await page.getByRole("menuitemradio", { name, exact: true }).click();
        await page.waitForFunction((value) => document.documentElement.dataset.theme === value, id);
        await page.getByRole("menu").waitFor({ state: "hidden" });
        await noOverflow(page, viewport.width);
      }
      if (snapshots) await page.screenshot({ path: join(snapshots, viewport.width + "-page.png"), animations: "disabled" });

      if (expected.length) {
        assert(await rowBadge(page, expected[0].id).evaluate((badge) => getComputedStyle(badge).backgroundColor)
          !== "rgba(0, 0, 0, 0)", "发言人标签需要背景色");
        const dialog = await openEdit(page, expected[0].id);
        const box = await dialog.boundingBox();
        assert(box && box.x >= 0 && box.x + box.width <= viewport.width + 1
          && box.y >= 0 && box.y + box.height <= viewport.height + 1, "改名弹窗超出视口");
        if (snapshots) await page.screenshot({ path: join(snapshots, viewport.width + "-dialog.png"), animations: "disabled" });
        await page.keyboard.press("Escape");
        await dialog.waitFor({ state: "hidden" });
      }
      const edits = await checkSpeakerEdits(page, data, expected);
      await noOverflow(page, viewport.width);
      assert.deepEqual(requests, [], "网页出现外部资源请求");
      assert.deepEqual(await page.evaluate(() => window.audioResourceViolations), [], "网页触发资源限制");
      assert.deepEqual(exceptions, [], "网页 JavaScript 错误");
      await context.close();
      console.log(JSON.stringify({ width: viewport.width, turns: expected.length, edits, externalRequests: requests.length }));
    }
  } finally {
    await browser.close();
  }
}

async function main() {
  const [, , mode, ...args] = process.argv;
  const { values, positionals } = parseArgs({
    args, allowPositionals: true,
    options: {
      help: { type: "boolean", short: "h" },
      output: { type: "string", short: "o" },
      pandoc: { type: "string" },
      theme: { type: "string" },
      "theme-css": { type: "string" },
      screenshots: { type: "string" },
      "cache-dir": { type: "string" },
      offline: { type: "boolean" },
    },
  });
  if (!mode || mode === "--help" || values.help) {
    console.log([
      "node verify_html.mjs build 定稿.md [-o 单页.html] [--theme light|dark|teal] [--theme-css 主题.css] [--pandoc 路径]",
      "node verify_html.mjs check 单页.html [--screenshots 目录] [--offline]",
      "node verify_html.mjs install-browser",
    ].join("\n"));
    return;
  }
  if (mode === "install-browser" && positionals.length === 0) {
    const runtime = await webRuntime(resolve(values["cache-dir"] ?? defaultCache), false);
    run("pnpm", ["exec", "playwright", "install", "chromium"], runtime);
    return;
  }
  if (positionals.length !== 1 || !["build", "check"].includes(mode)) {
    throw new Error("请使用 build 或 check，并给出一个输入文件。");
  }
  const input = resolve(positionals[0]);
  if (!(await exists(input))) throw new Error("文件不存在 " + input);
  await (mode === "build" ? build(input, values) : check(input, values));
}

main().catch((error) => {
  console.error(error.message);
  if (error.cause) console.error(error.cause.message);
  process.exitCode = 1;
});
