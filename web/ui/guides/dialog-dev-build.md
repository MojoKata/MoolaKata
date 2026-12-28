# Upload a Dev Build?

A dev build is not a published release: no attestation says who built it or from what, so
nothing checks its code. It runs as the linked copy's worker, with that copy's data, in the same
sandbox as a published release's: no network, and no folder but the copy's own. Upload it only
when you know where it came from, such as a build the other household's admin made from their
checkout for you.

**Its manifest** names the release and architecture the bundle says it is for, as it reads
before it is sent; the server reads it again and refuses a bundle for another release or
architecture. **Upload Dev Build** then asks for your password again, and Activity records who
uploaded it.
