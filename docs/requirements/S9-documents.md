# S9. Documents

A **document** is a file the household keeps: a receipt, a statement, a contract, a letter, an
appraisal, a certificate, a photo, a tax form. Each has one **kind** (S9.9), and a *receipt*
is a document of kind receipt: the one kind that is read for its date, total, merchant and
lines (S9.8).

1. **Upload** from the browser: drag and drop, or the file picker. One or many at once.
   Taking a photo of a receipt with a phone belongs to the mobile PWA ([F#571](https://github.com/MojoKata/MoolaKata/issues/571)).
   Formats: PDF, JPEG, PNG, WebP, and HEIC, the format of iPhone photos (converted to JPEG
   for display, with the photo's orientation applied). Each file is at most
   25 MB (a Setting).
   1. **The upload dialog.** An upload into the **Documents** screen (its **Upload**, or files
      dropped on the screen) asks two things first, applied to every file of that upload:
      1. **Receipt(s)?**, a switch, on by default: on, each file is a receipt, read (S9.8)
         and put in the inbox; off, each file's kind is guessed (S9.9.1), else *other*, and
         it is **Filed** at once (S9.10).
      2. **Shared with**, the share picker of S10.4: the local users and groups, set to
         **Everyone** (S10.1.8) at Read, then each linked server's people under its name, at
         None or Read: who sees the documents, as their shares (S9.6). A document shared with a
         linked server's person is an item that link shares, file and all, as one shared in its
         own **Share** dialog is (S11.5.1). A receipt put in the inbox is shared the same way.

      An upload into a record's **Documents** card (an account's, a person's, a loan's) asks
      only **Receipt(s)?**: the record decides who sees it (S9.6). A file a dialog attaches
      takes the dialog's kind: a gift's, a donation's and a 529 expense's file is a receipt,
      asking nothing; a tax document's file is a tax form, asking nothing; a physical-asset
      item's upload takes the kind its **Kind** picker names (photo, appraisal, certificate,
      receipt or other; S1.10.1), applied to every file of that upload and kept as given, a
      receipt read as any is (S9.8). A file a statement import or the connector brings is a
      statement, attached to its account (S1.3.3, S18.8), and asks nothing.
2. **Stored on disk**, not in the database, under the data directory as
   `documents/<random-id>.mkr`, **encrypted** (S15.3) and written once, rewritten only by a
   re-encryption. The database holds the metadata: owner, kind, original name, type, size,
   hash, upload time, date, amount, tax, payee, notes, tags, shares and links. Identical files
   are stored once, found by the hash in the database, never by the file's name: the same file
   uploaded again by the same person gives back the document they have, and someone else's
   upload of it is their own document over the one stored file. Files use the streaming format
   of S11.9.6 under the documents key (S15.3.2), with its own label and the file's id and the
   chunk's number as its associated data (S11.9.6.2, S11.9.6.3); a re-encryption (S15.7.2)
   writes each one again under the new key.
3. **Links**: a document can be attached to any number of transactions, accounts (a
   statement, a contract, a letter from the bank), people (a birth certificate, a passport, a
   will), tax items (a donation, a medical expense) or tax documents (a 1099), physical-asset
   items (a purchase receipt, an appraisal, a certificate, photos, S1.10), loans (a closing
   disclosure, a statement: a loan's statements come by an import or the connector), 529
   qualified expenses, gifts and donations; or be **Filed**, attached to nothing (S9.10); or
   be in the **inbox**, attached to nothing yet and not filed. An account, a loan among them,
   and a person each have a **Documents** card (an account's on its Overview, S12.2.2, a
   person's on their page, S12.2.8) that lists what is kept on it, uploads or attaches from
   the inbox, and detaches. Attaching a receipt suggests matching transactions by amount and
   date. A document kept with anything is out of the inbox, and its dialog names each thing it
   is kept with that its reader can see, and counts the rest, never naming them (*Also kept
   with 2 things not shared with you*); whoever can change one of them can detach it from
   that. Each attachment is a record of its own (`DocumentLink`), made or taken away, never
   changed: attaching and detaching are changes of the dialog's draft, saved with the rest
   (S12.15), whether in the document's dialog or in what it is attached to. Transactions take
   documents already uploaded, from the document picker (S12.2.3), and never upload one; a
   file added to anything else is uploaded at once, into the inbox, and attached when that is
   saved.
4. **Viewing**: the **Documents** screen (S12.2.11) shows thumbnails in a gallery of cards, or
   rows on the data grid, filtered by **Show** (Inbox, Filed, All) and by **Kind**; a viewer
   with zoom for images and the browser's own PDF viewer for PDFs, served `Content-Disposition:
   inline` with `Content-Security-Policy: sandbox` and `X-Content-Type-Options: nosniff`, from a
   path that needs the session. The server checks the type by the file's content, never by its
   name, and refuses anything else.
5. **Thumbnails** are made on upload, in the reader's worker (S9.8.4: Pillow for images, with
   their EXIF orientation applied, pypdfium2 for a PDF's first page) and kept in the database,
   which is encrypted (S15.1.1), as small WebP images. The thumbnail is drawn and the file
   written before the upload's row is recorded, so no one else's change waits on them; one
   that cannot be drawn leaves the document with its file type's icon, and **Read again** tries
   it again.
6. **Sharing** follows what the document is attached to, and its own shares: whoever can read
   a transaction can see its documents, a gift's by whoever sees the gift (S7.8.5), a
   donation's by its owner and those who see the giving plan it counts in, one kept on a
   physical-asset item, a loan, a 529 expense or an account by whoever can read that account,
   one kept on a person by whoever sees the person (S10.10.2), and a tax document's file by
   whoever can read the tax book (its filers, the helpers it is shared with at write, its read
   shares; S8.14.3, S10.3.1), changed by whoever can write it. A document is also shared as
   any item is (S10.3): its owner shares it with users and groups, at Read or Write, in its
   **Share** dialog, and with the people of a linked server (S11.5.1); with no shares and
   nothing it is kept with, only its owner sees it. A statement kept on an account (S1.3.3,
   S18.8) is the account's owner's, whoever imported it, with the importer named as who
   attached it: it is seen by whoever can read the account, goes with a share that ends, and
   is deleted by the account's owner. Attaching a document needs write on it: its owner,
   someone with write on what it is attached to, or a write share of it; a read share shows it
   and attaches it nowhere (S10.3.1). What a document is kept with sends it across a link only
   when that share ticks **Include receipts** (a receipt) or **Include documents** (any other
   kind), and then only as an encrypted file in the other side's linked copy (S11.5, S11.9).
   1. **Tags** on a document follow a transaction's rule (S2.6.1): a public tag shows with the
      document to everyone who can see it, people on a linked server among them when it
      crosses, and is added or taken off by anyone who can change the document; a private tag
      is its user's own, seen and set by them alone, put on a document they can change and
      taken off one they only read (S2.6.1), made public only while every document it is on is
      one they can change (S2.6.1.1), and never crosses a link.
      Its **Tags** field is the same tag box, with **Private** and **New Tag** (S12.18.12.1).
7. **Retention**: a document is deleted only by its owner and only when nothing links to it. The
   file stays while any live document names its hash; a deleted document does not keep it from
   file pruning (S14.10.5). Backups leave the documents directory out: the host backs it up with
   the data directory (S14.6). Its file is kept for as long as its category says, which the
   tooltip of the document's **Keep** toggle says (*Kept until Oct 2029: Groceries keeps
   documents 3 years*): the file's own date, over everything it is kept with, its category
   named only to someone who can see what sets it (*Kept for something not shared with you*,
   else). A filed document and one kept on a person are kept for ever. A warning pill by Keep
   shows only while the file expires within 90 days or has expired. Keep holds the file for
   ever (S14.10).
8. **Reading receipts (OCR)**: MoolaKata reads the date, total, merchant and lines from each
   receipt (a document of kind receipt, S9.9) **on the server, with RapidOCR**, and suggests the transaction it belongs to. Nothing
   leaves the server, and no external service, model download or GPU is involved.
   1. **What it produces**: the receipt's full text, and **suggested fields**: date, total,
      merchant, and where printed, tax and the card's last four digits, and its **lines**
      (S9.8.9). Each field carries a confidence. These are **suggestions**: they fill the
      receipt's empty fields (its date, amount, payee and tax), marked *read from the
      receipt*, and the user confirms or corrects them. OCR never overwrites a value a person
      entered, and never attaches a receipt by itself.
   2. **The pipeline**, per receipt:
      1. **A PDF is read page by page.** A page with a text layer (an emailed invoice, a
         downloaded statement) is read from it with pypdfium2, with no OCR: a text layer is
         the document's exact text. A page counts as having one when it gives at least 20
         characters. Any other page (a scan) is rendered and read by OCR. The receipt's method
         is *text layer*, *OCR*, or both, for a file with pages of each (a typed cover letter
         before a scanned receipt).
         1. **The total is checked against the scan.** When a page's text layer gives the
            receipt's total, that one page is also rendered and read by OCR. If the OCR
            doesn't find the same amount there, the receipt is flagged *The text and the scan
            disagree: check the total*, showing both readings, and no transaction is offered
            for it (S9.8.2.6) until someone confirms its amount: picks one of the readings or
            types it, and saves. Only that page is read twice, never the whole file, and a
            page with no text layer is read by OCR once.
      2. **Images and scanned PDFs** are prepared first. Pillow applies the EXIF orientation,
         converts HEIC, converts to grayscale, and scales the long side to 2,000 pixels.
         pypdfium2 renders at 300 DPI at most 3 of a PDF's pages without a text layer, the
         first ones.
      3. **RapidOCR** (the `rapidocr` package on **ONNX Runtime**, CPU only) runs the
         PP-OCR models: text detection, orientation classification, then text recognition.
         It returns each line's box, text and confidence. Skewed, curled and faded thermal
         receipts are within what these models are trained for.
      4. **Lines are put in reading order** from their boxes, and amounts that the
         recognizer split are joined (`14 2.18` → `142.18`).
      5. **The field parser** (MoolaKata's own code, rules plus tests):
         1. **total**: the amount on a line labeled TOTAL, AMOUNT DUE, BALANCE DUE, GRAND
            TOTAL or similar, skipping SUBTOTAL, TAX, CHANGE, CASH, SAVINGS and TIP lines,
            preferring the last such line; failing that, the largest amount;
         2. **date**: every common format (`10/09/2026`, `2026-10-09`, `09 OCT 26`,
            `Oct 9, 2026`), the most plausible one: not in the future, not before the
            account's opening;
         3. **merchant**: from the top lines, normalized by the user's payee rules (S2.7), or,
            when no rule renames it, matched against the payees of their own accounts'
            transactions: one with the same words, or all of the shorter name's when it has
            two or more, store numbers and words of two letters left out (*Blue Bottle Coffee
            #042* is *Blue Bottle Coffee Hayes Valley*; *Kroger* is never *Kroger Fuel*), the closest,
            then the most used, taking its place;
         4. **card**: `XXXX1234`, `****1234`, `ending in 1234`;
         5. **tax**: the amount on a line labeled TAX, SALES TAX, HST, GST or VAT, not a
            total's;
         6. **lines**: each line above the first subtotal, total or tax line that ends in an
            amount: its description, its quantity and unit price where printed (`2 @ 3.49`,
            `2 x 3.49`, `1.32 lb @ 2.99 /lb`, on its own line or the next), else a quantity
            of 1, and its amount. A discount or a coupon is a negative line: an amount with a
            minus before or after it (`-1.00`, `1.00-`), or a line saying COUPON, DISCOUNT or
            SAVINGS. Tax stays the receipt's own field, never a line. A line the parser can't
            make sense of is left out, and stays in the full text.
      6. **Matching**: the user's transactions (in accounts they can write to) with the same
         amount, within 5 days of the date, ranked by date distance and payee similarity. A
         transaction up to 25% larger also matches, to allow for a tip added after the
         receipt was printed. The best match is offered as *Attach to …*, with the next two
         as alternatives.
   3. **Models ship with the app.** The PP-OCR ONNX models (PP-OCRv6 small detection and
      recognition, which read Latin script as well as Chinese, and the mobile orientation
      classifier, about 31 MB) are the ones inside the rapidocr wheel, which `uv.lock` pins by
      its hash; the reader also checks each model file against its SHA-256 before loading it.
      RapidOCR is configured with their local paths so it never tries to download a model at
      run time; the worker has no network to try with anyway (S9.8.4). Smaller, script-specific
      recognition models (English, Cyrillic, …) can replace them the same way, pinned in the
      code.
   4. **It runs as a background job**, never in a request:
      1. an upload queues the receipt and answers at once; the receipt shows *Reading…* until
         the job finishes, and the live-updates stream (S12.6) refreshes it;
      2. jobs run **one at a time** (a Setting, 1 by default) in a **separate worker process**,
         which gets the decrypted file over a pipe from the server and answers with the lines
         it read: no temporary file, nothing of the receipt on disk in the clear, and nothing
         left behind when the worker is killed. ONNX Runtime is limited to 2 threads, a lower
         CPU priority, a memory cap (1.5 GB resident, watched from the server: an address-space
         limit can't be used, since ONNX Runtime and OpenCV map far more than they touch) and a
         60-second limit per receipt. The worker is restarted after a crash or a timeout, so a
         hostile or broken file cannot take down the server. A worker that cannot start leaves
         the file *the reader could not start*, and the server's log says why: the error, the
         worker's exit code, the end of what it wrote while starting and how long it took.
         **The worker is a sandbox**, for a
         file that exploits the libraries that read it:
         1. it answers in one fixed shape, length-prefixed JSON that the server checks field by
            field, never pickled objects, so a worker an exploit has taken can't run code in
            the server;
         2. before it reads anything it gives up what it doesn't need: a seccomp filter denies
            it every socket, local ones included (so it can't reach the host commands' socket,
            S13.6), and any signal but to itself (so it can't stop the server); on a kernel
            with Landlock (Linux 5.13 or later) it can't open the data directory; it inherits
            no file descriptor but its pipes and its error output, which it sends nowhere once
            it is ready, and no environment, and writes no core dump;
         3. the server marks itself non-dumpable, so no other process of its account can read
            its memory;
         4. every file a person or the connector brings is parsed there, never in the server:
            receipts and statements read (S1.3.3), a document's kind guessed (S9.9.1), thumbnails made (S9.5), HEIC photos decoded
            for display (S9.1), and OFX and CSV files read for an import (S1.3.2);
         5. a worker reads one user's files at a time: whenever the next file is another
            user's than the last (a receipt's owner's, an import's or a statement's by the
            person who brought it, a connector's file by the owner of its account, a linked
            server's document by the person here it is shown to), a fresh worker reads it, so a
            file that takes a worker over never sees another user's files after it. One user's
            run of files shares a worker;
         6. Landlock is used wherever the host offers it, as the worker finds when it starts.
            Where the host doesn't (a kernel before 5.13, or a kernel or container that
            doesn't allow it), reading stays on, Settings › Documents says that reading runs
            without its file sandbox on this host (S16.10), and admins have an alert while it
            does (S12.11.1.1);
      3. Pillow's decompression-bomb limit and a cap of 40 million pixels refuse oversized
         images before decoding, and a PDF page is rendered only within the same cap;
      4. a receipt that fails is marked *unreadable*, with the reason, and stays usable
         with fields typed by hand;
      5. expected speed, to be measured on the target hardware: about 1–3 s per receipt on a
         current x86 CPU, about 3–10 s on a Raspberry Pi 5. A batch of uploads works through
         the queue.
   5. **Stored**: the full text in the database, indexed with SQLite **FTS5**, so the Documents
      screen searches it (`blue bottle`, `142.18`). Beside it: the suggested fields with their
      confidences, the method (text layer or OCR), and the engine and model versions. Text and
      fields follow the receipt's sharing (S9.6), cross a link only with the receipt itself,
      when its share includes receipts (S11.5.1), and are never written to Activity or the
      log.
   6. **Re-reading**: a receipt's **Read again** button, and in Settings › Documents **Re-read
      all receipts** (after a model update), queue the jobs again. Only empty or
      OCR-suggested fields are replaced. Lines likewise: a line still *read from the receipt*
      and used by nothing (a part of a split, S9.8.9.4; a gift's cost, S7.8.9) is replaced
      by the new reading's; one a person changed or added, or one in use, stays as it is, and
      the new reading's line at its place on the receipt is left out.
   7. **Settings › Documents**: **Read receipts** on or off (on by default; off for a host too
      small to run it), the number of jobs at a time, and the queue's state (waiting,
      failed, last run). Both apply from the save that changes them: turned on, reading
      queues every receipt uploaded while it was off, but those deleted or whose file was
      pruned; a new number of jobs starts more, or lets the extra ones go once the receipt in
      hand is read.
   8. **Not read**: handwriting, several receipts in one photo and fields from receipts in other languages
      ([NO#629](https://github.com/MojoKata/MoolaKata/issues/629)); currencies other than USD
      are out of scope (R1.23). A receipt that the parser can't make sense of still has its
      searchable text.
   9. **Lines**: what a receipt lists, line by line, from which a transaction is split by
      category (S2.6) and a gift's cost is filled (S7.8.9).
      1. **Each line is a record of its own** (`DocumentLine`): its place on the receipt, a
         description, a quantity, a unit price (none where none is printed), an amount
         (negative for a discount), whether it is still *read from the receipt* or *changed
         by a person*, and what uses it: the part of a split it went into, and the gifts
         whose cost it is part of, each with how many of it.
      2. **The receipt's dialog** shows them on a **Lines** grid (S12.20): Description, Qty,
         Unit Price and Amount, values at rest, a cell edited by its own editor. A line read
         from the receipt is marked *read from the receipt* until a person changes it, and
         is then theirs. **Add Line** adds one, typed; **Remove** takes a line away, shown off
         while something uses it, its tooltip saying what (*Part of the split of Whole Foods,
         Oct 3*, *Part of the gift Watercolor set*). Lines are saved with the receipt's one
         **Save** (S12.15.4), with its other fields.
      3. **Adding up.** The lines and the receipt's tax add up to its amount, or the receipt
         is flagged *The lines do not add up to the total*, showing the lines' sum, the tax
         and the amount, as the text-versus-scan check is (S9.8.2.1.1). The flag follows the
         lines as they stand, in the dialog as they are edited; a receipt with no lines has
         none.
      4. **Split by Lines…**, on the transaction's dialog (S2.6), splits the transaction by
         its receipt's lines. It is offered when a receipt attached to the transaction, or
         being attached by its draft, has lines that add up (S9.8.9.3) and an amount equal to
         the transaction's, its sign aside; otherwise it is shown off, its tooltip saying why
         (*No receipt with lines is attached*, *The receipt's lines do not add up to its
         total*, *The receipt's total is not the transaction's amount*). With several that
         qualify, the first attached is used.
         1. **Its dialog** lists the lines, each with a category: by default the one that
            description last went to at this merchant (a line of the same description, case
            aside, on a receipt with the same payee, by the category of the part it went
            into, the latest first), else the transaction's own. A discount line takes the
            category of the line above it, and follows it when that changes.
         2. **The parts**: the lines sharing a category are one part, in the order of their
            first line; the receipt's tax is spread over the parts in proportion to their
            amounts, each rounded to the cent, the cent left over by rounding going to the
            largest part (the first of equals), so the parts add up to the transaction
            exactly. The parts take the transaction's sign: a purchase's are spending, a
            refund's money in.
         3. **Done** fills the transaction dialog's parts, replacing any it had, and marks
            each line as used by its part; nothing is saved until that dialog's **Save**, and
            its **Discard** puts the parts back as they were (S12.15.7).
9. **Kinds.** Every document has one kind, from a fixed list: **receipt**, **statement**,
   **contract**, **correspondence**, **appraisal**, **certificate**, **photo**, **tax form**
   and **other**. It is set at upload (S9.1.1) and changed in the document's dialog, its
   **Kind** field, by whoever can change the document. Only a receipt is read for its fields
   and lines (S9.8) and has a **Lines** grid; a document changed to a receipt is queued to be
   read, and one changed from a receipt keeps what was read from it, its fields its own. A
   statement an import or the connector keeps on an account (S1.3.3, S18.8) is of kind
   statement. The kind decides which of a share's ticks sends it across a link (S11.5.1).
   1. **The kind guessed at upload.** A file uploaded with **Receipt(s)?** off is read once by
      the reader's worker (S9.8.4), for its kind alone: a tax form's number printed on it
      (*1099-B*, *1098*, *W-2*, *1099-INT* and the rest of the forms of S8) makes it a tax
      form; the words *Statement period* make it a statement; an image with no text read on
      it is a photo; anything else is other. Nothing else is filled from that reading: its
      text is kept for search (S9.8.5), and no field or line is suggested. With **Read
      receipts** off (S9.8.7) nothing is read, and the kind is other. Reading a statement's
      fields is later work ([F#1044](https://github.com/MojoKata/MoolaKata/issues/1044)).
10. **Filed documents.** A document can be **Filed**, kept on its own with nothing it is
    attached to: a will, a passport's copy, a warranty. A filed document is out of the inbox and
    its badge (S12.2.11), is listed under **Filed** on the Documents screen, and is seen by its
    owner and by whoever it is shared with (S9.6); with no shares, by its owner alone. Its dialog's
    **File** puts an inbox document away, and **Unfile** brings it back to the inbox. Attaching
    a filed document to anything leaves it filed, out of the inbox either way. A filed document
    is an item a link can share (S11.5.1), file and all.
