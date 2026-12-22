// The sky: a gradient, slow clouds, the moon and, at night, stars.
import { COMMON, COVER_VS, TONES } from "./glsl";
import type { Shaders } from "./gpu";

export const SKY: Shaders = [
  COVER_VS,
  `${COMMON}${TONES}
out vec4 o;
float noise(vec2 p){ vec2 i=floor(p),k=fract(p); k=k*k*(3.-2.*k);
 return mix(mix(hash2(i),hash2(i+vec2(1,0)),k.x),mix(hash2(i+vec2(0,1)),hash2(i+1.),k.x),k.y); }
void main(){ vec2 s=gl_FragCoord.xy/uRes*2.-1.; float aspect=uRes.x/uRes.y,e=s.y-uHor,th=bayer(gl_FragCoord.xy),v=skyTone(e);
 bool night=uNight>.5;
 if(e>.02){ vec2 c=vec2(s.x*aspect*1.1/(e+.55)+uNow*.012,1.6/(e+.42));
  float cloud=noise(c*vec2(1.,2.2))*.55+noise(c*vec2(2.3,5.)+4.)*.3+noise(c*vec2(5.,11.))*.15;
  v-=smoothstep(.54,.82,cloud)*smoothstep(.02,.25,e)*(night?.9:2.1); }
 vec2 m=(s-uMoon.xy)*vec2(aspect,1.); float r=length(m),R=uMoon.z;
 v-=exp(-max(r-R,0.)*5.)*(night?1.5:.8);
 if(night){ float k=hash2(floor(gl_FragCoord.xy)); if(k>.9982&&e>.1&&r>R*1.3&&sin(uNow*(1.+k*40.)+k*900.)>-.6) v=k>.9993?0.:2.; }
 if(r<R){ vec3 n=vec3(m/R,sqrt(max(0.,1.-r*r/(R*R))));
  float pit=noise(n.xy*2.6+7.)*.6+noise(n.xy*6.+3.)*.4,lit=dot(n,vec3(-.532327,.435541,.725901));
  v=mix(night?2.6:2.3,-.2,smoothstep(-.05,.85,lit))+smoothstep(.5,.75,pit)*1.1; }
 o=vec4(ramp(v,th),1); }`,
];
