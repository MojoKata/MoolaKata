# S11.4. How data moves

4. **How data moves**: the receiving server **pulls what changed** in each linked share every
   hour, and on demand (*Pull now*), **one pull of a link at a time**: a second
   pull of a link waits for the one under way, and a server answering the peer's pull while
   its own pull of that link runs refuses it as busy, never waiting on the peer, so two
   servers pulling each other at once never hold each other up; the refused side asks again
   at its next exchange, unalerted. A pull brings each shared item as S11.3.1 says, and
   its documents when the share includes them (S11.5.1), and only what changed travels:
   1. **What changed** is found by the write it came from. Every record carries the number of
      the last write that touched it (`changeSeq`, schema.md §8). Each change says how far it
      reaches, and the receiver sends back the last one it took, so the next change holds
      each shared row written after it: one new transaction sends that transaction, not its
      account's history. A deletion crosses as the change to its row. An item newly shared,
      naming other people than it did, or whose share's Include receipts changed, sends its
      rows whole, and the copy drops the rows it held of it first, so it keeps only what is
      shared; so does every shared person, gift plan, budget and tax book when any of that
      changes, since what they send hangs on the other items (a relationship, an account named
      only when it is shared). A budget's monthly totals and the
      documents the source works out are worked out again only when something has been
      written since they were, or the day has turned, and cross only when they differ.
   2. **Nothing counts as sent** until the receiver says it has it, in its next pull. A pull
      that fails part-way is asked for again from the same point.

   Each change is **sealed by the source to the receiving copy's public key** (S11.9.2.2),
   which the receiver sends with each exchange, so it crosses unreadable to anyone but that
   copy, whatever the transport; beside it, signed, travels its **registry**, what the
   receiving server reads and keeps (S11.9.1): how far the change reaches, the source's
   release, each item's id, kind, owner and the people it names, what is removed, and each
   file to fetch by its id, its name, and the length and SHA-256 of the sealed blob as it
   travels. The source seals a file the same way each time it is asked for, so the blob that
   crosses is always the one its registry names. A **first full pull**, or a large change, travels
   **oldest to newest** across every shared item together, so the copy fills from its
   earliest records and is usable, up to a date, while the rest arrives: a change over about
   **4 MB** comes in parts, each whole records up to a date (a day whose records are larger
   than a part is cut between them, by date then id), which the receiver fetches one after
   another and applies as each arrives. The source reads each part when it is asked
   for and holds nothing between them, so a long history costs it one part's memory, and a
   restart on either side carries on from the last part taken. Each change, and
   each part, is **signed by the source's link key**, so the receiver can check it again when
   it is applied later. The receiver keeps its last copy in the link's encrypted **linked
   copy** (S11.9) and shows its age (*as of 2 hours ago*). Pulls run whether or not anyone has
   unlocked the copy. A file that does not come with its change, or comes damaged (not the
   sealed length and hash its registry names), never holds the change back: the change is
   applied without it, the file shows as *not arrived*, and it is fetched again at each
   exchange, a damaged one named by its name on the link (`docs/link-protocol.md` §4.3.5).
   Whatever fails in an exchange is
   recorded on the link and alerted (S12.11.1): a peer that doesn't answer as *unreachable*,
   one that answers but whose data is refused here as *refusing*, and one that refuses what
   this server sent as *refused by* it (S11.7). When the source
   is unreachable, the copy stays, marked stale. When the
   share or the link is removed, the other side learns at its next exchange and deletes the
   copy, or the receiving admin does at once. A **Pause** (S11.7.2) stops data and files, in
   both directions, never a removal, a narrowing or an end: a paused link still pulls both
   ways, but brings only its removals and narrowings, the shares taken back and the people
   taken off a share still shared, who then no longer see it in the copy. The pulls of a copy
   that can't take data (its inbox at its cap, S11.9.5.4) bring only what is shared and
   removed; a copy with no worker yet for its source's release still takes everything into
   its inbox until then (S11.10.4). Either way a removal or an end still takes effect, and the
   first full pull after it catches up from what the copy holds.
