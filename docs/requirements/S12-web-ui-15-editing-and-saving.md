# S12.15. Editing and saving

15. **Editing and saving.** A form that changes records, in a dialog or on a screen
    (Settings, Profile), edits a **draft** of them (`app/draft.js`, S17.3.9), and nothing
    reaches the server until **Save**.
    1. **The draft** holds each record the form loaded, read from the route that reads it,
       never from a screen's figures, with the version it was read at (S13.8.6): its values as
       they stand and, for each field changed, the value it had. A field set back to that value
       is unchanged again, and a field, or the whole form, can be put back. An edit a rule
       makes because of another (a field cleared when it stops applying) is put back with
       the edit that caused it. Only what changed is sent, so a form saved without changes
       sends nothing.
    2. **Fields** take their type from the API's own description (S13.8.2): text, money, a
       quantity, a percentage, a whole number, yes or no, a date, a month, a choice from a list,
       a reference to another record, a list, or a structured value. Each type reads what is
       typed, shows a value back, and compares two values as values, so `42` and `42.00` are
       the same amount. Each is typed in its kind's input (S12.18). What is typed but doesn't
       read yet stays in its field, marked with the reason when the field is left; the draft
       keeps the last value that did, and Save refuses it at its field.
    3. **A new record** takes its id in the browser (`schema.md` §2), so another new record in
       the same draft can refer to it. Records with a stated order keep it: a field's
       (a category's path, a date), the order they were made in, or a position the person sets
       where a screen lets them arrange the order.
    4. **One save, all or nothing.** **Save** sends the whole draft in one request (S13.8.11),
       applied in one database transaction or not at all. A refusal changes nothing; each
       reason, in a refusal's words (R3.11: the value and what a correct one is, *Value must
       be a whole number*, *Value is required*), is shown at its field, or on its row for a
       record the dialog shows as a row. Every problem found is said, across fields and at
       each: a field with several shows them as a bullet list at the field, one problem an
       item. One that no field of the form shows (a refusal of the whole record, one at a field
       the form does not draw, one that belongs to no field) is said in the form's **info
       bar**. A refusal said away from its field (in the bar, a toast, or a projection's *Not
       worked out* list, S6.1.1) says the field's label in place of its subject, since nothing
       beside it says which field it is (*Description must be at most 2,000 characters*); the
       label is the one the screen uses for the field (*Built on is required*), or else the
       words of the field's name, split at a capital, a hyphen, an underscore, a dot and the
       digits, *id* and *ids* left out (*To date must be after the start*). A setting's
       refusal names the setting. Several problems away from their field are its list, each
       with the label as its subject. A refusal of an action, which names no field, is said as
       it is. The info bar is, in a dialog, a bar under its title, above its body, which the
       dialog grows by while it shows; on a screen's form (a Settings section, Profile), a bar
       at the top of the form, under its heading. The bar is reddish, with an error icon at its start, and announced to
       screen readers. Its text is at most three lines high and scrolls past them; **✕** at
       its top right closes it, and **Copy** below it, there once the text takes two lines,
       copies the text. It stays while fields are edited, until its ✕ or the next **Save**,
       which clears it or says what that save came to. A save that asks first (a transaction in
       a reconciled period, an edit to a year whose return is filed, a reserve that stops being
       kept while it holds money, S13.8.11.5) asks its questions in a series of small boxes over
       the form, one question each, in the words *<what will change>? <what it means>*
       (*Change a transaction in a reconciled period of Checking (statement of Oct 31, 2026)?
       The account may no longer match that statement*), its amounts drawn as amounts (S12.3).
       A question that offers several answers lists them, one to be chosen; one with a single
       answer is answered by going on. The first of several boxes has **Cancel** and **Next**
       at its right; one between has **Back** at its left and **Cancel** and **Next** at its
       right; the last has **Confirm** in place of **Next**, with **Back** at its left after an
       earlier one; a single question has **Cancel** and **Confirm**. **Back** shows the box
       before with its answer kept. **Confirm** saves again with every answer; **Cancel**, or
       Escape, answers nothing, and the form stays as it was, unsaved. A save the answers bring
       a new question to asks only that one, the earlier answers kept with it; a change to the
       form drops every answer, so its next save asks again.
    5. **Changed meanwhile.** When a record changed since the form read it (S13.8.6), nothing
       is saved: the form says so in its info bar (S12.15.4), with **Reload**, which opens it
       again from the records as they stand and loses the changes made in it, and, in a
       dialog, **Discard**.
    6. **Changes not saved.** While a draft holds changes, Escape, ✕, **Discard** or the
       browser's Back asks **Save your changes?**, with **Keep editing**, focused and what
       Escape answers, **Discard**, in red, and **Save**; a click on the dimmed content does
       nothing; and on a screen's form, so does moving elsewhere in the app. **Save** saves
       and goes on; one refused, or one that asks first (S12.15.4), stays, with the reasons
       or questions shown. Typed text that doesn't read yet counts as a change.
       Leaving or reloading the page brings the browser's own question. A dialog without
       changes closes as S12.1.3 says. A
       session that ends, or a server that locks, while a dialog holds changes loses them, and
       the sign-in or locked screen says so.
    7. **A dialog opened from a dialog** opens over it, and the first, as it was, is back when
       it closes. One that makes a record on the way (a person for a gift, an organization
       for a donation, a category with **New category…**, S12.2.6, a rule with **Make
       Rule**, S2.7.6) saves it with its own **Save**, and the first dialog then refers to it
       where it asked (the category chosen in the field that offered it); discarding the
       first leaves it. One that fills in a record the first dialog's records own (a split, a
       plan line's reserve, a gift plan's new receiver) edits the first dialog's draft:
       **Done** keeps its changes without saving them, **Discard** puts back what it changed,
       and they are saved, or discarded, with the first dialog's.
    8. **A dialog's buttons** say what pressing them does, as commands (R3.13):
       1. **A dialog that saves to the server** ends with **Discard** and **Save**, whatever it
          makes or changes (a new account, a payment, a trade, a rule). **Discard** closes it,
          asking first while it holds changes (S12.15.6).
       2. **A dialog that saves into another dialog's form** (S12.15.7) ends with **Discard**
          and **Done**.
       3. **A dialog that carries out an action**, rather than saving what its fields hold,
          names the action as a command (**Import**, **Copy**, **Pause**, **Rotate and
          Restart**), with **Cancel** beside it, which closes it and does nothing.
       4. **A secret shown once** (two-step sign-in's recovery codes, a recovery phrase, a
          linked copy's access key) asks that it was kept with a checkbox carrying the
          promise (*I have saved the recovery codes*) and its button, off until the box is
          ticked, its tooltip saying why: **Continue** where a step follows (a phrase's words
          typed back), **Done** where the dialog closes. An acknowledgment that is ticked is a checkbox; a
          setting that is on or off stays a switch.
       5. **A dialog that only shows something** closes with **Done**, or **Close** for a
          record shown to read (S12.18.6).
    9. **Kept in view.** A dialog's title and info bar stay at its top and its buttons at its
       foot, while its body scrolls between them. A screen's form (a Settings section, a
       Profile card, an account's settings, a tax book's small forms, a projection's inputs)
       scrolls with its page, as one, but while any of it is on screen its heading and info bar
       are held at the top of what scrolls, under the page's head (S12.1.5), and its row of
       buttons at the bottom of the window. The buttons are held while the form holds changes
       or shows a refusal or a question (S12.15.4), and whenever the form is on screen when
       the row has an action besides saving (**Send Test Email**, **Test**, **Backup Now**,
       **Delete Account…**, a projection's **Run**). This holds at every window height; the
       info bar stays at most three lines high. A part held at an edge is drawn as a dialog's
       header and footer are, on the form's own background, with a thin line between it and
       the fields, drawn only while it is held.
