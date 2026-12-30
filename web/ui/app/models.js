// The bitcoin price models' names (requirements S6.3.1.1), shared by Profile's assumptions and
// a projection's answer, in a module of their own so neither loads the other (S17.3.4).
export const MODEL_NAMES = /** @type {Record<string, string>} */ ({
  powerLaw: 'Power law',
  logRegression: 'Log regression',
  stockToFlow: 'Stock-to-flow',
  saylor: 'Saylor base',
  ark: 'ARK base',
});
