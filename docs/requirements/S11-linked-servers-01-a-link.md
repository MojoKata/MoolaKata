# S11.1. A link

1. **A link joins two servers**, made by admins on both sides:
   1. Admin A creates an **invitation** on server A: a one-time **link code** (valid 24 hours,
      `mkl1.…`) that holds A's link address, the fingerprint of A's link key, a one-time
      secret, of which A keeps only a hash, and, when A's certificate is its own rather than a
      public one, the fingerprint of the certificate's key. **Withdraw** ends an invitation
      sooner. The certificate is read at A's link address, where B will connect; when A
      can't reach that address (a router with no NAT hairpinning) and serves TLS itself, it is
      the one A's listener serves. When neither is known, no invitation is made, since its code
      would carry no key to pin: the dialog says so.
   2. Admin B enters the code on server B, which connects to A, checks A's key against the
      fingerprint, and sends the code, B's own address and key, and, when B's certificate is
      its own, the fingerprint of the certificate's key, which A checks B's certificate
      against when it calls B, all signed with B's key: no user list crosses before A's admin
      approves. A's admin sees the request with B's fingerprint,
      compares it with B's admin, and approves or rejects it. B's link waits for the approval,
      which reaches it at once or at its next exchange.
   3. Each server then holds the other's **Ed25519 public key**. Every call between them is
      signed with the sender's key over the method, path, body hash, a timestamp and a nonce,
      and names its body's hash in a header, so all of it is checked before a byte of the body
      is read. The receiver refuses a bad signature, a timestamp more than 60 seconds off when
      the call arrives, and a nonce it has seen; a body that then takes minutes to arrive (a
      large document over a slow line) is no clock problem, and an answer's time is held to
      when its headers arrived the same way. A refusal for the clock is named as such on the link, since the fix is NTP
      on one host, not the network (S12.11.1.1). The code's one-time secret crosses once, in
      the join; what makes the link is the key each side records and the fingerprint the admins
      compare, and no secret is shared after that. The connection itself is TLS that each side
      verifies: a public certificate against the system's roots, a certificate of the server's
      own against the fingerprint its link code carried; a server whose certificate's key
      changes announces the new one to its peers, signed with its link key, before its next
      exchange, and a key a peer wasn't told of waits for its admin to accept it. A signed answer names the caller and the request it answers, so it can't be replayed
      to another. The protocol is specified in `docs/link-protocol.md`.
