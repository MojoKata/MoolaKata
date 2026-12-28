"""Courier's jobs (requirements S19.7): each a module here that registers its call with
`calls.register`, naming the hosts it reaches. Prices, bitcoin, mail and a release's files come
with their own changes; until then the core's calls are the only ones (docs/courier-protocol.md
§4.6 says how a job is added)."""
