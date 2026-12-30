# MoolaKata

[MoolaKata](https://github.com/MojoKata/MoolaKata) is a self-hosted personal finance server for
a household: bank, card, brokerage, retirement, 529 and bitcoin accounts in one place, with
portfolios, projections, budgets, gifts, documents and tax books. Its data is encrypted, and the
key is a recovery phrase that is never stored: a new server shows the phrase once to its first
admin, and starts locked after every restart until someone enters it. A second container,
MoolaKata Courier, makes the server's calls to the internet and keeps the credentials they
need in a store of its own; the two pair by themselves once the server is first unlocked.

<!-- x-readme:warnings:start -->

**!!! WARNING !!!**

This application can be granted additional elevated permissions beyond standard containerization protections, depending on the configuration. Use at your own risk.

The following additional privileges may be enabled from installing this application:

• Host Networking

<!-- x-readme:warnings:end -->
