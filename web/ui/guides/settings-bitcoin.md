# Bitcoin

Where self-custody wallets' balances and history come from: a public explorer, or the
household's own node. Admins only.

![Bitcoin settings](shots/settings-bitcoin.png)

Wallets are checked every hour; none is read until this section is saved. Other coins and chains
come later.

## Explorer or node

**Public: mempool.space** or **Blockstream**: nothing to set up, but the explorer sees which
addresses are asked about. **Own node**, which keeps them private: a **mempool or Esplora**
instance, an **Electrum server** (Fulcrum or electrs), or a **Bitcoin node** over RPC, where MoolaKata
keeps a watch-only descriptor wallet for each wallet account: Bitcoin Core, or a fork that keeps
its RPC, such as Bitcoin Knots. Only public keys and addresses are ever sent.

## Esplora address {#esplora-url}

Your own instance's API: `http://umbrel.local:3006/api`, for example. It is needed: left
blank, Save asks for it rather than read the public mempool.space in its place.

## Node address {#node-host}

The node's host name or address on your network. Naming it here lets MoolaKata Courier, which
reads the wallets for this server, reach it there, past the guard that otherwise keeps it off local
addresses. Courier is sent only the wallets' addresses, never their keys. Changing it clears the node's stored
password, so it is never sent to the new host.

## Node port {#node-port}

50002 for an Electrum server with TLS (50001 without); 8332 for a Bitcoin node.

## TLS

*For an Electrum server:* usually on, on port 50002; off on port 50001. *For a Bitcoin node:* on when
the node is behind a TLS proxy.

An Electrum server's TLS, usually on. Its certificate is usually one it made itself, so it is
trusted on first use: **Test** shows its SHA-256 fingerprint, and once you confirm it, any other
certificate is refused, and admins alerted, until you confirm the new one.

## Certificate

The Electrum server's certificate trusted, by its SHA-256 fingerprint. Until one is trusted,
**Test** shows the server's, to confirm. Confirm a new one only if you know why it changed, such as
the node being set up again.

## RPC user {#rpc-user}

Bitcoin Core's `rpcuser`, or the user of an `rpcauth` line.

## Node password {#node-password}

Its password, kept by Courier, never by this server. Type it and **Save**: your browser seals it
for Courier and the node address this save names, so a new address and its password are saved
together, or neither is; only the sealed box is sent, which this server cannot open. The pill
says where it stands: *set*, its tooltip saying when, by whom and for which host; *waiting*,
until Courier takes it at its next check, within a minute; *set elsewhere*, for an address the
node no longer has, to enter again; *refused*, when Courier could not take it; *not set*. It is
never shown again, and a new one replaces it. Courier must be paired and confirmed first.

## Last checked {#checked}

How many wallets there are and when they were last read. Wallets are read every hour, and each
wallet's **Check Now** reads it at once. A failure lasting longer than Settings › Alerts allows
alerts admins and each wallet's owner.

## Waiting for Courier {#waiting-for-courier}

No MoolaKata Courier is paired and confirmed. Every read goes through Courier, so until one is,
no wallet is read and balances do not move. Pair one in Settings › Courier.

## Test

Asks the saved explorer or node, through Courier, for the chain's height, and says what failed.
Save first.

Setting or replacing the node's password asks for your password again when it was given over 10
minutes ago.
