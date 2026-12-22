// The open sea: a mesh that is even on the screen, laid onto the water plane and lifted by the
// swell. Each cell gets a wave normal, a reflection of the sky and the headline, a glitter path
// under the moon, light veins and foam.
import { COMMON, PROJECT, RIPPLE, swell, TONES, VEINS } from "./glsl";
import type { Program, Shaders } from "./gpu";
import { LENS } from "./stage";

const COLUMNS = 168;
const ROWS = 120;

export const SEA: Shaders = [
  `${COMMON}${PROJECT}${RIPPLE}
${swell("swell", 4)}
layout(location=0) in vec2 aGrid; out vec3 vP; out float vH;
void main(){ float y=mix(-1.75,uHor-.004,aGrid.y),z=${LENS}*(uCam.y-uSwell)/(uHor-y),x=uCam.x+(aGrid.x*1.24-.62)*2.*z*uRes.x/uRes.y/${LENS};
 float h=swell(vec2(x,z)).x+ripple(vec2(x,z)).x; vP=vec3(x,h,z); vH=h-uSwell; gl_Position=project(vP); }`,
  `${COMMON}${RIPPLE}${TONES}${VEINS}
${swell("swell", 7)}
in vec3 vP; in float vH; uniform sampler2D uHeadline; out vec4 o;
void main(){ vec2 p=vP.xz; float z=p.y,th=bayer(gl_FragCoord.xy); vec3 r=ripple(p); vec2 g=(swell(p).yz*1.75+r.yz*1.2)/(1.+z*.035);
 vec3 n=normalize(vec3(-g.x,1.,-g.y)),eye=normalize(vP-vec3(uCam,0)); float F=.03+.97*pow(1.-max(dot(-eye,n),0.),4.);
 vec3 b=reflect(eye,n); b.y=abs(b.y); float mirror=skyTone(b.y/max(b.z,.15)*${LENS});
 float body=mix(uSea.x,uSea.y,smoothstep(26.,3.5,z))-vH*2.6-g.y*1.9-g.x*.5;
 if(z<72.) body-=veins(p*.8+n.xz*1.6)*2.6*exp(-z*.07);
 float v=mix(body,mirror,min(F*.9,1.));
 vec2 s=gl_FragCoord.xy/uRes; float below=uLine-s.y; vec2 t=vec2(s.x-n.x*.34*(.1+below),uLine+below-n.z*.22*(below+.06)),q=(t-uRect.xy)/(uRect.zw-uRect.xy);
 if(all(greaterThan(q,vec2(0)))&&all(lessThan(q,vec2(1)))) v+=textureLod(uHeadline,vec2(q.x,1.-q.y),0.).a*(uNight>.5?-2.6:2.4)*exp(-below*7.5)*(.5+F);
 float shine=max(dot(b,uGlint.xyz),0.); v-=pow(shine,z>30.?90.:150.)*(uNight>.5?7.5:4.2)+pow(shine,14.)*.55;
 float steep=length(r.yz),foam=smoothstep(.24,.52,vH+steep*.11)*(.35+.65*uChop)+smoothstep(.75,1.7,steep)*.8; v=mix(v,.2,clamp(foam,0.,1.)*step(th,foam+.12));
 o=vec4(ramp(mix(v,uSky.x+.15,1.-exp(-max(z-14.,0.)*.012)),th),1); }`,
];

function gridPoints(): Float32Array {
  const points = new Float32Array((COLUMNS + 1) * (ROWS + 1) * 2);
  for (let i = 0; i < points.length / 2; i += 1) {
    points[i * 2] = (i % (COLUMNS + 1)) / COLUMNS;
    points[i * 2 + 1] = Math.floor(i / (COLUMNS + 1)) / ROWS;
  }
  return points;
}

/** Two triangles per cell, from the near rows to the far ones, so that near water hides far water. */
function gridTriangles(): Uint16Array {
  const corners = [0, 1, COLUMNS + 1, COLUMNS + 1, 1, COLUMNS + 2];
  return Uint16Array.from({ length: COLUMNS * ROWS * 6 }, (_, i) => {
    const cell = Math.floor(i / 6);
    return cell + Math.floor(cell / COLUMNS) + (corners[i % 6] ?? 0);
  });
}

export class SeaPass {
  readonly #gl: WebGL2RenderingContext;
  readonly #program: Program;
  readonly #mesh: WebGLVertexArrayObject;
  readonly #buffers: readonly WebGLBuffer[];

  constructor(gl: WebGL2RenderingContext, program: Program) {
    this.#gl = gl;
    this.#program = program;
    this.#mesh = gl.createVertexArray();
    this.#buffers = [gl.createBuffer(), gl.createBuffer()];
    gl.bindVertexArray(this.#mesh);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.#buffers[0] ?? null);
    gl.bufferData(gl.ARRAY_BUFFER, gridPoints(), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.#buffers[1] ?? null);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, gridTriangles(), gl.STATIC_DRAW);
  }

  draw(): void {
    const gl = this.#gl;
    this.#program.bind();
    gl.bindVertexArray(this.#mesh);
    gl.drawElements(gl.TRIANGLES, COLUMNS * ROWS * 6, gl.UNSIGNED_SHORT, 0);
  }

  dispose(): void {
    this.#gl.deleteVertexArray(this.#mesh);
    for (const buffer of this.#buffers) this.#gl.deleteBuffer(buffer);
  }
}
