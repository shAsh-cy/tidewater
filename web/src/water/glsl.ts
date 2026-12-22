// GLSL that more than one shader uses: the camera, the swell, the ripples and the palette.
import { BAYER_GLSL } from "./dither";
import { FRAME_GLSL } from "./frameBlock";
import { LENS } from "./stage";
import { PATCH } from "./timeline";

/** A number as a GLSL float. */
const f = (n: number) => n.toFixed(6);

/**
 * One octave of the open sea. Direction, wave number and speed never change, so they are written
 * into the shader. The crest of an octave pushes the place where the next one is read.
 */
function octave(i: number): string {
  const angle = 0.35 + 2.13 * i;
  const amplitude = 0.21 * 0.66 ** i;
  const wave = 0.42 * 1.62 ** i;
  const speed = 0.8 * 1.23 ** i;
  const [x, y] = [Math.sin(angle), Math.cos(angle)];
  const calm = i < 2 ? "" : "*c";
  return `t=dot(vec2(${f(x * wave)},${f(y * wave)}),p)+uNow*${f(speed)}; e=exp(sin(t)-1.);
 m=${f(amplitude)}${calm}*exp(-far*${f(wave * 0.022)}); o+=vec3(m*(e-.466),m*e*cos(t)*vec2(${f(x * wave)},${f(y * wave)}));
 p+=vec2(${f(x * amplitude)},${f(y * amplitude)})*e;`;
}

/** A function for the height (x) and the slope (yz) of the open sea from its first n octaves. */
export function swell(name: string, octaves: number): string {
  return `vec3 ${name}(vec2 p){ float far=max(p.y,1.),c=mix(.3,1.,uChop),t,e,m; vec3 o=vec3(0);
 ${Array.from({ length: octaves }, (_, i) => octave(i)).join("\n ")}
 o.x+=uSwell; return o; }`;
}

export const COMMON = `precision highp float; precision highp int; precision highp sampler2D;
${FRAME_GLSL}
${BAYER_GLSL}
float hash(float n){ return fract(sin(n*127.1)*43758.5453); }
float hash2(vec2 p){ return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }`;

/** From the world to the screen, for vertex shaders. */
export const PROJECT = `
vec4 project(vec3 p){ vec3 d=p-vec3(uCam,0); return vec4(${f(LENS)}*uRes.y/uRes.x*d.x,uHor*d.z+${f(LENS)}*d.y,1.0025*d.z-.8,d.z); }`;

/** Height and slope of the ripple field and of the rings a burst sends out. */
export const RIPPLE = `
uniform sampler2D uField;
vec3 ripple(vec2 p){ vec2 t=(p-vec2(${f(PATCH[0])},${f(PATCH[1])}))/vec2(${f(PATCH[2])},${f(PATCH[3])}); vec3 o=vec3(0);
 if(all(greaterThan(t,vec2(0)))&&all(lessThan(t,vec2(1)))) o=textureLod(uField,t,0.).xzw;
 for(int i=0;i<int(uRings);i++){ float age=uNow-uRing[i].z; vec2 d=p-uRing[i].xy;
  float r=max(length(d),.001),w=.5+age*.35,u=(r-age*6.2)/w,h=.62*exp(-u*u-age*1.05)*smoothstep(0.,.12,age);
  o+=vec3(h,-2.*u/w*h*d/r); }
 return o; }`;

/** A tone from 0 to 7 to a colour of the ramp, by the threshold of the cell. */
export const TONES = `
vec3 ramp(float tone,float th){ return uRamp[int(clamp(floor(tone+th),0.,7.))].rgb; }
float skyTone(float e){ return mix(uSky.x,uSky.y,smoothstep(0.,.95,e)); }`;

/** Light veins, as the sun draws them on moving water. */
export const VEINS = `
float veins(vec2 p){ float a=0.; for(int i=0;i<3;i++){ float k=float(i);
 p+=vec2(sin(p.y*1.7+uNow*.6+k),cos(p.x*1.5-uNow*.5+k*2.))*.42; a+=1./(1.+16.*abs(sin(p.x*1.3+k)+cos(p.y*1.5-k))); } return a/3.; }`;

/** One triangle over the whole target, behind everything else. */
export const COVER_VS = `void main(){ vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2); gl_Position=vec4(p*2.-1.,.9999,1); }`;
