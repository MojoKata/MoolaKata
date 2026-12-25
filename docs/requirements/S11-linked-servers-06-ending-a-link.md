# S11.6. Ending a link

6. **Ending a link**: either admin ends it on their own side. The other side learns at its next
   call and deletes its copies. Only the peer's signed `link-ended` ends a link there: a
   `not-linked` answer (a peer restored from an older backup, say) marks the link broken and
   alerts admins, who end it or link again. Ending a link deletes nothing on the source.
   **Linking again** is a new link code and join, from either side: the old link with that
   server, ended or broken, makes way for the new one (a broken one is ended first, its copy
   deleted), and the new link pulls everything afresh. A link that is neither is the one the
   two servers have, and a second join with it is refused. The states and what moves a link
   between them are `docs/link-protocol.md` §4.6.
