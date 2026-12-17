// TanStack Table and Virtual read `process.env.NODE_ENV`, which a bundler replaces; with no
// build step (S17.3), the page has no `process`. Imported before them, this gives them the one
// value they read: production, so their development checks and warnings stay off.
const g = /** @type {any} */ (globalThis);
g.process ??= { env: { NODE_ENV: 'production' } };
