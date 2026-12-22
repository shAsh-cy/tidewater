// Files as solid boxes that ride the swell, with a broken reflection in the water below them.
import type { Box } from "./files";
import { COMMON, PROJECT, RIPPLE, swell, TONES } from "./glsl";
import type { Program, Shaders } from "./gpu";
import { LENS } from "./stage";

// A box starts each movement from where the one before had brought it: a merged file sinks from as far
// as it had come up, and a small file bursts from as far as it had fallen. Faces of a few cells have
// no outline, which would be all there is to see of them.

/** Numbers per box: x, z, merged, seed, width, height, depth. */
const STRIDE = 7;

export const BOXES: Shaders = [
  `${COMMON}${PROJECT}${RIPPLE}
${swell(4)}
layout(location=0) in vec4 aBox; layout(location=1) in vec3 aSize; uniform float uFlip;
out vec2 vUv; out float vGone,vLift; flat out float vMerged,vFace; flat out vec2 vCells;
const vec2 Q[6]=vec2[6](vec2(-1,-1),vec2(1,-1),vec2(1,1),vec2(-1,-1),vec2(1,1),vec2(-1,1));
mat2 turn(float a){ float c=cos(a),s=sin(a); return mat2(c,s,-s,c); }
void main(){ int f=gl_VertexID/6; vec2 q=Q[gl_VertexID%6];
 vec3 c=f==0?vec3(q.x,q.y,-1):f==1?vec3(q.x,1,q.y):f==2?vec3(-1,q.y,-q.x):f==3?vec3(1,q.y,q.x):f==4?vec3(-q.x,q.y,1):vec3(q.x,-1,-q.y);
 bool big=aBox.z>.5,on=uCompacted>.5; float seed=aBox.w,a=(on?uNow:uSplitAt)-uCompactAt,b=(on?uCompactAt:uNow)-uSplitAt,gone,grow=1.,spin=0.; vec3 off=vec3(0);
 if(big){ float u=clamp(a-.5-seed*.18,0.,1.),k=1.-u; gone=1.-smoothstep(0.,.8,u); off.y=-1.6*k*k+sin(u*9.)*exp(-u*4.)*.5;
  if(!on){ k=smoothstep(0.,.5,b); gone=max(gone,k); off.y-=1.8*k; } }
 else { float u=clamp((b-seed*1.1)/.6,0.,1.); gone=b<seed*1.1?1.:0.; off.y=(1.-u*u)*7.; spin=(1.-u)*(seed-.5)*3.;
  if(on){ u=clamp((a-seed*.16)/.75,0.,1.); gone=max(gone,sqrt(u)); grow=1.+u*.2; spin+=u*(seed-.5)*5.; off+=vec3((hash(seed*91.)-.5)*3.2*u,3.4*u-2.4*u*u,(hash(seed*57.)-.5)*2.4*u); } }
 vec2 at=aBox.xy; vec3 w=swell(at)+ripple(at)*.8; vec2 tilt=w.yz*(big?.55:1.)+vec2(sin(uNow*.9+seed*20.),cos(uNow*.8+seed*31.))*(big?.012:.07)*(.4+uChop);
 vec3 p=c*aSize*.5*grow; p.xz=turn((seed-.5)*(big?.34:1.5)+spin)*p.xz; p.xy=turn(spin*.8)*p.xy; p.y+=dot(p.xz,tilt);
 p+=vec3(at.x,w.x+aSize.y*.17,at.y)+off; vLift=p.y-w.x; if(uFlip>.5) p.y=2.*w.x-p.y-.04;
 vUv=q*.5+.5; vGone=gone; vMerged=big?1.:0.; vFace=float(f); gl_Position=project(p);
 vCells=(f==1||f==5?aSize.xz:f==2||f==3?aSize.zy:aSize.xy)*${LENS}/max(aBox.y,1.)*uRes.y*.5; }`,
  `${COMMON}${TONES}
in vec2 vUv; in float vGone,vLift; flat in float vMerged,vFace; flat in vec2 vCells; uniform float uFlip; out vec4 o;
void main(){ float th=bayer(gl_FragCoord.xy); bool flip=uFlip>.5; if(th<vGone*(flip?2.5:1.)||flip&&(vLift<0.||th<.38+vLift*.42)) discard;
 bool big=vMerged>.5; vec4 ink=big?uDeep[2]:uWarm[2],c; vec2 e=min(vUv,1.-vUv)*vCells;
 float lit=vFace==1.?.95:big?(vFace==0.?.04+vUv.y*.3:0.):vFace==0.?.42+vUv.y*.3:.12+vUv.y*.2;
 c=th<lit?(big?uDeep[0]:uWarm[0]):(big?uDeep[1]:uWarm[1]); if(vFace>1.&&th>.62+vUv.y*.3) c=ink;
 float n=big?9.:3.; if(vFace!=1.&&fract(vUv.x*n)*vCells.x/n<1.&&e.x>1.5&&vCells.x/n>3.5) c=mix(c,ink,.55);
 if(min(e.x,e.y)<.95&&min(vCells.x,vCells.y)>5.) c=ink; o=flip?mix(c,uRamp[5],.35):c; }`,
];

export class BoxPass {
  readonly #gl: WebGL2RenderingContext;
  readonly #program: Program;
  readonly #uFlip: WebGLUniformLocation | null;
  readonly #shape: WebGLVertexArrayObject;
  readonly #data: WebGLBuffer;
  #count = 0;

  constructor(gl: WebGL2RenderingContext, program: Program) {
    this.#gl = gl;
    this.#program = program;
    this.#uFlip = program.at("uFlip");
    this.#shape = gl.createVertexArray();
    this.#data = gl.createBuffer();
    gl.bindVertexArray(this.#shape);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.#data);
    const bytes = Float32Array.BYTES_PER_ELEMENT;
    for (const [index, size, start] of [
      [0, 4, 0],
      [1, 3, 4],
    ] as const) {
      gl.enableVertexAttribArray(index);
      gl.vertexAttribPointer(index, size, gl.FLOAT, false, STRIDE * bytes, start * bytes);
      gl.vertexAttribDivisor(index, 1);
    }
  }

  setBoxes(boxes: readonly Box[]): void {
    const gl = this.#gl;
    this.#count = boxes.length;
    const values = boxes.flatMap((box) => [box.x, box.z, box.merged ? 1 : 0, box.seed, ...box.size]);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.#data);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(values), gl.STATIC_DRAW);
  }

  /** Draws the reflections over the water, then the boxes into it through the depth buffer. */
  draw(): void {
    const gl = this.#gl;
    this.#program.bind();
    gl.bindVertexArray(this.#shape);
    gl.depthFunc(gl.ALWAYS);
    gl.depthMask(false);
    this.#drawSide(1);
    gl.depthFunc(gl.LEQUAL);
    gl.depthMask(true);
    this.#drawSide(0);
  }

  #drawSide(flip: number): void {
    this.#gl.uniform1f(this.#uFlip, flip);
    this.#gl.drawArraysInstanced(this.#gl.TRIANGLES, 0, 36, this.#count);
  }
}
