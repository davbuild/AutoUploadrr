import type { CSSProperties, ReactNode } from "react";
import { youtubeId } from "./youtube";

/**
 * Small BBCode renderer for the description preview.
 *
 * It builds React elements (never HTML strings), only allows http(s) links and images, and
 * validates every value that ends up in a style attribute, so pasted text cannot inject markup.
 */

type Node = string | { tag: string; arg: string; children: Node[] };

const TAG_RE = /\[(\/?)(b|i|u|s|center|left|right|size|color|url|img|quote|code|list|spoiler|youtube|hr|\*)(?:=([^\]\n]{0,300}))?\]/gi;
const SELF_CLOSING = new Set(["hr", "*"]);

function parseBBCode(input: string): Node[] {
  const root: { tag: string; arg: string; children: Node[] } = { tag: "", arg: "", children: [] };
  const stack = [root];
  const top = () => stack[stack.length - 1];
  let last = 0;
  TAG_RE.lastIndex = 0;

  for (let m = TAG_RE.exec(input); m; m = TAG_RE.exec(input)) {
    if (m.index > last) top().children.push(input.slice(last, m.index));
    last = TAG_RE.lastIndex;
    const closing = m[1] === "/";
    const tag = m[2].toLowerCase();
    const arg = m[3] ?? "";

    if (closing) {
      if (tag === "list" && top().tag === "*") stack.pop();
      const at = stack.map((n) => n.tag).lastIndexOf(tag);
      if (at > 0) stack.length = at; // closes the tag and anything left open inside it
      else top().children.push(m[0]); // stray closing tag: show it as text
      continue;
    }
    if (tag === "*") {
      if (top().tag === "*") stack.pop();
      const item = { tag, arg: "", children: [] as Node[] };
      top().children.push(item);
      stack.push(item);
      continue;
    }
    if (tag === "code") {
      // everything up to [/code] is literal
      const end = input.toLowerCase().indexOf("[/code]", last);
      const stop = end === -1 ? input.length : end;
      top().children.push({ tag, arg, children: [input.slice(last, stop)] });
      last = end === -1 ? input.length : end + "[/code]".length;
      TAG_RE.lastIndex = last;
      continue;
    }
    const node = { tag, arg, children: [] as Node[] };
    top().children.push(node);
    if (!SELF_CLOSING.has(tag)) stack.push(node);
  }
  if (last < input.length) top().children.push(input.slice(last));
  return root.children;
}

export function safeUrl(raw: string): string | null {
  try {
    const url = new URL(raw.trim());
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}

const COLOR_RE = /^(#[0-9a-f]{3,8}|[a-z]{3,20})$/i;
const SIZE_EM: Record<number, number> = { 1: 0.7, 2: 0.85, 3: 1, 4: 1.15, 5: 1.4, 6: 1.8, 7: 2.4 };

function sizeStyle(arg: string): CSSProperties | undefined {
  const n = Number.parseInt(arg, 10);
  if (!Number.isFinite(n) || n < 1) return undefined;
  if (n <= 7) return { fontSize: `${SIZE_EM[n]}em` };
  return { fontSize: `${Math.min(Math.max(n, 8), 72)}px` };
}

const plain = (nodes: Node[]): string => nodes.map((n) => (typeof n === "string" ? n : plain(n.children))).join("");

function renderNodes(nodes: Node[]): ReactNode[] {
  return nodes.map((n, i) => renderNode(n, i));
}

function renderNode(node: Node, key: number): ReactNode {
  if (typeof node === "string") {
    return node.split("\n").flatMap((line, i) => (i === 0 ? [line] : [<br key={`${key}-${i}`} />, line]));
  }
  const kids = renderNodes(node.children);
  switch (node.tag) {
    case "b": return <strong key={key}>{kids}</strong>;
    case "i": return <em key={key}>{kids}</em>;
    case "u": return <u key={key}>{kids}</u>;
    case "s": return <s key={key}>{kids}</s>;
    case "center": return <div key={key} style={{ textAlign: "center" }}>{kids}</div>;
    case "left": return <div key={key} style={{ textAlign: "left" }}>{kids}</div>;
    case "right": return <div key={key} style={{ textAlign: "right" }}>{kids}</div>;
    case "size": return <span key={key} style={sizeStyle(node.arg)}>{kids}</span>;
    case "color": return <span key={key} style={COLOR_RE.test(node.arg) ? { color: node.arg } : undefined}>{kids}</span>;
    case "url": {
      const href = safeUrl(node.arg || plain(node.children));
      return href
        ? <a key={key} href={href} target="_blank" rel="noopener noreferrer nofollow">{kids}</a>
        : <span key={key}>{kids}</span>;
    }
    case "img": {
      const src = safeUrl(plain(node.children));
      if (!src) return null;
      const w = Number.parseInt(node.arg, 10);
      const style: CSSProperties = { maxWidth: Number.isFinite(w) ? `min(${Math.min(Math.max(w, 10), 1200)}px, 100%)` : "100%" };
      return <img key={key} src={src} style={style} alt="" loading="lazy" referrerPolicy="no-referrer" />;
    }
    case "youtube": {
      const id = youtubeId(plain(node.children));
      if (!id) return null;
      return (                                           // the tracker embeds the video; here a thumbnail that opens it
        <a key={key} className="bb-yt" href={`https://www.youtube.com/watch?v=${id}`} target="_blank" rel="noopener noreferrer nofollow">
          <img src={`https://i.ytimg.com/vi/${id}/hqdefault.jpg`} alt="YouTube" loading="lazy" referrerPolicy="no-referrer" /><span aria-hidden="true">▶</span>
        </a>
      );
    }
    case "quote": return <blockquote key={key}>{kids}</blockquote>;
    case "code": return <pre key={key} className="bb-code"><code>{plain(node.children)}</code></pre>;
    case "spoiler": return <details key={key}><summary>Spoiler</summary>{kids}</details>;
    case "list": return <ul key={key}>{node.children.filter((c) => typeof c !== "string" || c.trim()).map((c, i) => renderNode(c, i))}</ul>;
    case "*": return <li key={key}>{kids}</li>;
    case "hr": return <hr key={key} />;
    default: return <span key={key}>{kids}</span>;
  }
}

export function BBCode({ text }: { text: string }) {
  return <div className="bb">{renderNodes(parseBBCode(text))}</div>;
}
