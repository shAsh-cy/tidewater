// The module scripts/landing-evidence.ts writes while the site is built.
declare module "virtual:landing-evidence" {
  const evidence: import("./evidence").LandingEvidence;
  export default evidence;
}
