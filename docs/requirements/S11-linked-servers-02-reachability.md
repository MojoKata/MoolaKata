# S11.2. Reachability

2. **Reachability**: links are HTTPS between the servers' **link addresses**: the path
   `/link/` on the server's own address, with no port or address of its own, which a reverse
   proxy can expose apart from `/ui` (`docs/operations.md` shows how). Two LANs need one of:
   1. one side reachable from the other (a forwarded port or a reverse proxy). That side
      **serves** and the other **pulls**;
   2. both on one overlay network, such as **Tailscale**, **WireGuard** or ZeroTier. This is
      the recommended setup and needs no open port.

   A link works when **either** side can reach the other: each exchange carries both
   directions, receipts included (the side that calls sends its own receipts' bytes in it), so
   whichever side can reach the other makes it. A link address is `https`, with no query or
   fragment, and never a loopback, link-local or cloud metadata address, whoever names it
   (S13.5). Each server's **link address** is set in Settings › Linked Servers (its public URL
   when not set), and the link listener answers under `/link/`.
