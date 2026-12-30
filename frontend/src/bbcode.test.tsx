import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { BBCode, safeUrl } from "./bbcode";

const html = (text: string) => renderToStaticMarkup(<BBCode text={text} />);

describe("BBCode renderer", () => {
  it("renders basic formatting and line breaks", () => {
    expect(html("[b]bold[/b] and [i]it[/i]\nnext")).toBe(
      '<div class="bb"><strong>bold</strong> and <em>it</em><br/>next</div>',
    );
  });

  it("escapes raw HTML instead of executing it", () => {
    const out = html('<script>alert(1)</script><img src=x onerror=alert(1)>');
    expect(out).not.toContain("<script");
    expect(out).not.toContain("<img");
    expect(out).toContain("&lt;script&gt;");
  });

  it("only allows http(s) links", () => {
    expect(html("[url=javascript:alert(1)]x[/url]")).not.toContain("href");
    expect(html("[url=data:text/html;base64,AAAA]x[/url]")).not.toContain("href");
    expect(html("[url=https://example.com/a]x[/url]")).toContain('href="https://example.com/a"');
    expect(html("[url]https://example.com[/url]")).toContain('href="https://example.com/"');
    expect(html("[url=https://example.com]x[/url]")).toContain('rel="noopener noreferrer nofollow"');
  });

  it("drops images that are not http(s) and keeps valid ones", () => {
    expect(html("[img]javascript:alert(1)[/img]")).not.toContain("<img");
    expect(html("[img=350]https://i.example/a.png[/img]")).toContain('src="https://i.example/a.png"');
    expect(html("[img=350]https://i.example/a.png[/img]")).toContain('referrerPolicy="no-referrer"');
  });

  it("does not let colour or size values inject styles", () => {
    expect(html("[color=red;background:url(http://evil)]x[/color]")).not.toContain("style");
    expect(html("[color=#ff8800]x[/color]")).toContain("color:#ff8800");
    expect(html("[size=999999]x[/size]")).toContain("font-size:72px");
    expect(html("[size=6]x[/size]")).toContain("font-size:1.8em");
  });

  it("auto-closes unclosed tags and shows stray closers as text", () => {
    expect(html("[b]never closed")).toBe('<div class="bb"><strong>never closed</strong></div>');
    expect(html("oops [/b] here")).toContain("[/b]");
  });

  it("keeps [code] literal", () => {
    expect(html("[code][b]not bold[/b][/code]")).toContain("[b]not bold[/b]");
  });

  it("handles nested structures like a linked screenshot block", () => {
    const out = html("[center][url=https://a.io/1.png][img=350]https://a.io/1.png[/img][/url][/center]");
    expect(out).toContain('<div style="text-align:center"><a href="https://a.io/1.png"');
    expect(out).toContain("<img");
  });

  it("renders lists", () => {
    expect(html("[list][*]one[*]two[/list]")).toBe('<div class="bb"><ul><li>one</li><li>two</li></ul></div>');
  });

  it("safeUrl rejects non-http schemes", () => {
    expect(safeUrl("ftp://x")).toBeNull();
    expect(safeUrl("not a url")).toBeNull();
  });
});

describe("BBCode renderer: YouTube", () => {
  it("shows a thumbnail that opens the video", () => {
    const out = html("[center][youtube]SbP_OKg3rFs[/youtube][/center]");
    expect(out).toContain('href="https://www.youtube.com/watch?v=SbP_OKg3rFs"');
    expect(out).toContain("https://i.ytimg.com/vi/SbP_OKg3rFs/hqdefault.jpg");
  });
  it("takes a pasted address and ignores anything that is not a video", () => {
    expect(html("[youtube]https://youtu.be/SbP_OKg3rFs[/youtube]")).toContain("v=SbP_OKg3rFs");
    expect(html("[youtube]javascript:alert(1)[/youtube]")).not.toContain("href");
  });
});
