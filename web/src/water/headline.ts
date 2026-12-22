// The headline: read from the real h1 of the page, and drawn over the sea at full resolution. Pointer
// ripples bend it, a burst breaks it into cells and the water covers its feet.
import { COMMON } from "./glsl";
import type { Shaders } from "./gpu";
import type { HeadlineBox } from "./stage";

export const HEADLINE: Shaders = [
  `${COMMON}
out vec2 vT; void main(){ vec2 c=vec2(gl_VertexID&1,gl_VertexID>>1); vT=vec2(c.x,1.-c.y); gl_Position=vec4(mix(uRect.xy,uRect.zw,c)*2.-1.,0,1); }`,
  `${COMMON}
in vec2 vT; uniform sampler2D uHeadline,uGlass; out vec4 o;
void main(){ vec2 uv=gl_FragCoord.xy/uFull,cell=floor(gl_FragCoord.xy/uCell),off=texture(uGlass,uv).ba*.00169; float cut=0.;
 for(int i=0;i<int(uRings);i++){ float age=uNow-uShock[i].z; if(age>3.) continue; vec2 k=(cell+.5)*uCell/uFull.y-uShock[i].xy;
  float r=max(length(k),.01),u=(r-age*.8)/(.06+age*.06),b=exp(-u*u-age*1.05); cut+=b; off+=k/r*floor(b*9.)/9.*.055*(hash2(cell)*.9+.3); }
 float d=uLine+sin(uv.x*34.+uNow*1.3)*.0022+sin(uv.x*71.-uNow*1.9)*.0014-uv.y; off.x+=sin(uv.y*190.+uNow*3.)*.0016*smoothstep(-.03,0.,d);
 vec2 s=vT+vec2(-off.x,off.y)/((uRect.zw-uRect.xy)*vec2(uFull.x/uFull.y,1.));
 if(cut>.04&&bayer(cell)<cut*.8||bayer(gl_FragCoord.xy/uCell*2.)<smoothstep(0.,.022,d)) discard;
 float a=any(lessThan(s,vec2(0)))||any(greaterThan(s,vec2(1)))?0.:texture(uHeadline,s).a; o=vec4(uInk*a,a); }`,
];

/** Room around the text for ripples to push it into, in CSS pixels. */
const PAD = 40;

/** Computed font-stretch is a percentage, but a 2D canvas takes only the keyword. */
const STRETCH: Readonly<Record<string, CanvasFontStretch>> = {
  "50%": "ultra-condensed",
  "62.5%": "extra-condensed",
  "75%": "condensed",
  "87.5%": "semi-condensed",
  "112.5%": "semi-expanded",
  "125%": "expanded",
  "150%": "extra-expanded",
  "200%": "ultra-expanded",
};

export interface HeadlineImage {
  readonly image: HTMLCanvasElement;
  readonly box: HeadlineBox;
}

function setFont(context: CanvasRenderingContext2D, css: CSSStyleDeclaration): void {
  context.font = `${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
  context.fontStretch = STRETCH[css.fontStretch] ?? "normal";
  context.letterSpacing = css.letterSpacing;
}

/** Draws the text of the h1 where the page lays it out. Each child element is one line. */
export function readHeadline(headline: HTMLElement, hero: HTMLElement, ratio: number): HeadlineImage {
  const css = getComputedStyle(headline);
  const outer = headline.getBoundingClientRect();
  const origin = hero.getBoundingClientRect();
  const image = document.createElement("canvas");
  image.width = Math.ceil((outer.width + PAD * 2) * ratio);
  image.height = Math.ceil((outer.height + PAD * 2) * ratio);
  const context = image.getContext("2d");
  let baseline = 0;
  if (context) {
    context.scale(ratio, ratio);
    setFont(context, css);
    const { fontBoundingBoxAscent: ascent, fontBoundingBoxDescent: descent } = context.measureText("H");
    for (const line of headline.children) {
      const rect = line.getBoundingClientRect();
      baseline = rect.top - outer.top + (rect.height + ascent - descent) / 2;
      context.fillText(line.textContent, rect.left - outer.left + PAD, baseline + PAD);
    }
  }
  const left = outer.left - origin.left - PAD;
  const top = outer.top - origin.top - PAD;
  return {
    image,
    box: {
      left,
      top,
      right: left + image.width / ratio,
      bottom: top + image.height / ratio,
      baseline: top + PAD + baseline,
      size: Number.parseFloat(css.fontSize),
    },
  };
}
