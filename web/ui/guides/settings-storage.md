# Settings: Storage

How much the database and the files take, and how long document and statement files are kept.
Records are never removed: only files whose retention has run out, and only when an admin prunes
them here. Document and statement files are kept as long as their category says, counted from when
their record ended, and for ever by default. Sizes and counts only, never what the files hold.

![Storage](shots/settings-storage.png)

## Prune

Opens the files that have expired, by category, and the deleted documents' files, to prune. No
backup is made first: a backup holds no files, and a pruned file survives only in the host's own
backups of the data directory.

## Files no record names {#files-no-record-names}

Files in the documents directory that no document, deleted or not, refers to: left behind when an
older database was restored under files written after it, or half written when the server
stopped. **Remove** deletes them, after your password.

## Keep statements for {#keep-statements-years}

Years after each statement's period. Empty keeps them for ever, the default.

## Document and Statement Files {#files}

The files expired and prunable, those that expire later or are kept while their record is open,
those kept for ever, and the deleted documents' files: a deleted document keeps no file, so its file
can be pruned once no other document uses it. With the files no record names, they add up to the
size of *Documents and statements*.

## What Expires Each Year {#what-expires-each-year}

By category, from the periods set now: change a category's period and these move. *Nothing
expires* when every file is kept for ever or while its record is open.

## Keep Documents For {#keep-documents-for}

Each category's period: years after the record a document is attached to ended. A subcategory
without its own takes its parent's; empty keeps them for ever, the default.
