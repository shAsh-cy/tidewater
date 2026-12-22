// Below the surface, behind the footer: light shafts, motes and a lit seabed.
import { COMMON, COVER_VS, TONES, VEINS } from "./glsl";
import type { Shaders } from "./gpu";

export const DEEP: Shaders = [
  COVER_VS,
  `${COMMON}${TONES}${VEINS}
out vec4 o;
void main(){ vec2 s=gl_FragCoord.xy/uRes*2.-1.; float aspect=uRes.x/uRes.y,th=bayer(gl_FragCoord.xy),y=s.y-uDive; vec2 q=vec2(s.x*aspect,y);
 vec2 d=q-vec2(.5*aspect,2.1); float an=atan(d.x,-d.y),ray=(sin(an*17.+uNow*.23)*.5+.5)*(sin(an*31.-uNow*.31+2.)*.5+.5)+.6*pow(sin(an*7.+uNow*.11)*.5+.5,3.);
 float v=mix(3.6,7.1,smoothstep(1.2,-1.,y))-ray*2.*smoothstep(-1.1,1.,y),bed=-.34+sin(q.x*1.7+1.)*.045+sin(q.x*4.1)*.014;
 if(y<bed){ float z=1./(bed-y+.16); vec2 p=vec2(q.x*z*.9+uCam.x,z*2.2);
  v=6.7-veins(p*.8)*3.6*smoothstep(6.,1.5,z)-.5*sin(p.y*5.+sin(p.x*1.6)*1.2)*smoothstep(6.,1.,z)-smoothstep(5.,6.2,z)*.4; }
 for(int i=0;i<2;i++){ float k=float(i); vec2 g=q*(13.+k*8.5)+vec2(sin(uNow*.3+k)*.6,-uNow*(.55+k*.3)); if(hash2(floor(g)+k*9.)>.955&&length(fract(g)-.5)<.16) v-=2.6; }
 o=vec4(ramp(v,th),1); }`,
];
