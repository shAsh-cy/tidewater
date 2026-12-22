// The module scripts/landing-evidence.ts writes while the site is built.
declare module "virtual:landing-evidence" {
  const evidence: import("./evidence").LandingEvidence;
  export default evidence;
}

// The colours of both themes as a style sheet, from scripts/prerender.ts.
declare module "virtual:theme.css";
