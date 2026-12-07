import { spawnSync } from "node:child_process";

const ID = "[a-z][a-z0-9-]{0,95}";
const RECORDING = new RegExp("^<!-- recording:(" + ID + ") -->$");
const TURN = new RegExp("^<!-- turn:(" + ID + ") -->$");
const TIMESTAMP = "(?:[0-9]{4}-[0-9]{2}-[0-9]{2} )?[0-9]{2,}:[0-9]{2}:[0-9]{2}(?:\\.[0-9]{1,6})?"
  + "(?:[+-][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\\.[0-9]{1,6})?)?)?";
const LINE = new RegExp("^(" + TIMESTAMP + "–" + TIMESTAMP + ")　(.+)$", "u");

function pandoc(program, args, input) {
  const result = spawnSync(program, args, { input, encoding: "utf8", maxBuffer: 100 * 1024 * 1024 });
  if (result.error) throw new Error("无法运行 Pandoc，请用 --pandoc 或 PANDOC 指定。", { cause: result.error });
  if (result.status !== 0) throw new Error(result.stderr.trim() || "Pandoc 运行失败");
  return result.stdout;
}

function inlineText(inlines) {
  return inlines.map(({ t, c }) => {
    if (t === "Str") return c;
    if (["Space", "SoftBreak", "LineBreak"].includes(t)) return " ";
    if (t === "Code" || t === "Math") return c[1];
    if (t === "Quoted" || t === "Cite" || t === "Link" || t === "Span" || t === "Image") {
      const text = inlineText(c[1]);
      return t === "Quoted" ? (c[0].t === "SingleQuote" ? "‘" + text + "’" : "“" + text + "”") : text;
    }
    if (["Strong", "Emph", "Underline", "Strikeout", "Superscript", "Subscript", "SmallCaps"].includes(t)) {
      return inlineText(c);
    }
    if (t === "RawInline") {
      throw new Error("转录记录和标题请用文本或 Markdown 行内格式。");
    }
    if (t === "Note") {
      throw new Error("转录行请保留单段正文，脚注可放在摘要。");
    }
    throw new Error("无法读取 Markdown 行内格式 " + t);
  }).join("");
}

function metaText(meta) {
  if (meta?.t === "MetaInlines") return inlineText(meta.c).trim();
  return meta?.t === "MetaString" ? meta.c.trim() : "";
}

function htmlComment(block) {
  return block?.t === "RawBlock" && block.c[0] === "html" ? block.c[1].trim() : "";
}

function heading(block, level) {
  if (block?.t !== "Header" || block.c[0] !== level) throw new Error("区块标记后需要对应的 Markdown 标题。");
  return inlineText(block.c[2]).trim();
}

function safeSummary(value) {
  if (Array.isArray(value)) {
    if (value.length === 3 && typeof value[0] === "string" && Array.isArray(value[1]) && Array.isArray(value[2])) {
      const id = value[0] ? "summary-" + value[0] : "";
      return [id, [], []];
    }
    return value.filter((item) => item?.t !== "RawBlock" && item?.t !== "RawInline").map(safeSummary);
  }
  if (!value || typeof value !== "object") return value;
  if (value.t === "Image") return { t: "Span", c: [["", [], []], safeSummary(value.c[1])] };
  if (value.t === "Link") {
    const url = value.c[2][0];
    if (url.startsWith("#")) {
      return { t: "Link", c: [["", [], []], safeSummary(value.c[1]), ["#summary-" + url.slice(1), ""]] };
    }
    if (!/^https?:\/\//i.test(url)) return { t: "Span", c: [["", [], []], safeSummary(value.c[1])] };
  }
  if (value.t === "Header") {
    const [level, attrs, inlines] = value.c;
    return { t: "Header", c: [Math.min(6, level + 1), safeSummary(attrs), safeSummary(inlines)] };
  }
  return value.c === undefined ? value : { ...value, c: safeSummary(value.c) };
}

function readTranscript(blocks) {
  const recordings = [];
  const intro = [];
  const ids = new Set();
  let recording;
  for (let i = 0; i < blocks.length; i++) {
    const block = blocks[i];
    const comment = htmlComment(block);
    const start = RECORDING.exec(comment);
    const turn = TURN.exec(comment);
    if (start || turn) {
      const id = (start ?? turn)[1];
      if (ids.has(id)) throw new Error("重复的录音或记录 ID " + id);
      ids.add(id);
      if (start) {
        recording = { id, title: heading(blocks[++i], 2), notes: [], turns: [] };
        recordings.push(recording);
      } else {
        const line = blocks[++i];
        if (!recording || line?.t !== "Para" || line.c[0]?.t !== "Strong") {
          throw new Error("记录需要带时间和发言人的粗体前缀 " + id);
        }
        const match = LINE.exec(inlineText(line.c[0].c));
        const text = inlineText(line.c.slice(1)).trim();
        if (!match || !text) throw new Error("时间、发言人或正文有误 " + id);
        recording.turns.push({ id, time: match[1], speaker: match[2].trim(), text });
      }
    } else if (block.t === "Para" && !recording?.turns.length) {
      (recording?.notes ?? intro).push(inlineText(block.c).trim());
    } else if (comment !== "<!-- clock -->") {
      throw new Error("转录区的标题和记录需要保留录音及记录标记。");
    }
  }
  if (!recordings.length) throw new Error("转录区需要至少一段录音。");
  return { recordings, intro };
}

export function readMarkdown(program, path, initialTheme) {
  const doc = JSON.parse(pandoc(program, ["--from=markdown-smart", "--to=json", path]));
  const summary = doc.blocks.findIndex((block) => htmlComment(block) === "<!-- summary -->");
  const transcript = doc.blocks.findIndex((block) => htmlComment(block) === "<!-- transcript -->");
  if (summary !== 0 || transcript <= summary + 1) {
    throw new Error("定稿需要按顺序保留摘要与转录区标记。");
  }
  const { recordings, intro } = readTranscript(doc.blocks.slice(transcript + 2));
  const blocks = safeSummary(doc.blocks.slice(summary + 2, transcript));
  const summaryHtml = pandoc(program, ["--from=json", "--to=html5", "--wrap=none"], JSON.stringify({
    "pandoc-api-version": doc["pandoc-api-version"], meta: {}, blocks,
  }));
  return {
    title: metaText(doc.meta.title) || "录音摘要和转录文本",
    subtitle: metaText(doc.meta.subtitle),
    summaryTitle: heading(doc.blocks[summary + 1], 1),
    summaryHtml,
    transcriptTitle: heading(doc.blocks[transcript + 1], 1),
    transcriptIntro: intro,
    recordings,
    initialTheme,
  };
}
