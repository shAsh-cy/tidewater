// Particles whose place is a function of their number and age: files bursting into dither cells,
// and the spray of a splash.
import { MAX_GROUPS } from "./frameBlock";
import { COMMON, PROJECT, swell, TONES } from "./glsl";
import type { Program, Shaders } from "./gpu";

const COUNT = { burst: 1800, splash: 260 } as const;
/** Seconds after which every particle of an event is gone. */
export const PARTICLE_LIFE = 3;

export const PARTICLES: Shaders = [
  `${COMMON}${PROJECT}
${swell("swell", 4)}
uniform float uSplashing; flat out float vAge,vPick;
void main(){ bool wet=uSplashing>.5; float id=float(gl_VertexID),a=uNow-(wet?uSplashAt:uCompactAt)-hash(id)*(wet?.04:.16),life=.8+hash(id+5.)*(wet?.7:1.5);
 vec4 k=wet?uSplash:uBerth[gl_VertexID%clamp(int(uGroups),1,${MAX_GROUPS})]; vec2 at=k.xy+(vec2(hash(id+11.),hash(id+17.))-.5)*k.zw;
 float an=6.2832*hash(id+21.),sp=hash(id+31.),up=hash(id+37.);
 vec3 v=wet?vec3(cos(an)*(.5+sp*2.2),1.6+up*4.2,sin(an)*(.4+sp*1.6)):vec3(cos(an)*(1.+sp*4.2),3.2+up*6.2,sin(an)*(1.+sp*3.));
 vec3 p=vec3(at.x,swell(at).x+.15,at.y)+v*a-vec3(0,wet?6.:5.4,0)*a*a; vAge=a/life; vPick=hash(id+41.);
 gl_Position=a<0.||vAge>1.?vec4(2,2,2,1):project(p); gl_PointSize=clamp(floor((vPick>.7?.18:.108)/p.z*uRes.y),1.,5.); }`,
  `${COMMON}${TONES}
flat in float vAge,vPick; uniform float uSplashing; out vec4 o;
void main(){ if(bayer(gl_FragCoord.xy)<vAge*vAge) discard;
 o=uSplashing>.5?uRamp[vPick>.5?0:2]:vPick>.6?uWarm[0]:vPick>.22?uWarm[1]:vPick>.1?uRamp[0]:uDeep[0]; }`,
];

export class ParticlePass {
  readonly #gl: WebGL2RenderingContext;
  readonly #program: Program;
  readonly #uSplashing: WebGLUniformLocation | null;

  constructor(gl: WebGL2RenderingContext, program: Program) {
    this.#gl = gl;
    this.#program = program;
    this.#uSplashing = program.at("uSplashing");
  }

  /** The caller has bound the empty vertex array. */
  draw(kind: keyof typeof COUNT): void {
    const gl = this.#gl;
    this.#program.bind();
    gl.uniform1f(this.#uSplashing, kind === "splash" ? 1 : 0);
    gl.drawArrays(gl.POINTS, 0, COUNT[kind]);
  }
}
