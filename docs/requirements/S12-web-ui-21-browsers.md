# S12.21. Supported browsers

21. **Supported browsers.** The web app is for desktop browsers (R1.2), in two tiers:
    1. **Tier 1: Chromium**, its latest stable release, and the browsers built on that release
       (Chrome, Edge). It is always fully supported: every screen, dialog and action works and
       looks as the mockup shows, the app's browser tests run in it on every change, and a fault
       in it is a bug fixed before a release.
    2. **Tier 2: Firefox and Safari**, their latest stable releases. They are generally
       supported, with reasonable effort: the app is expected to work in them, the kit's own
       components (its grid, fields, dialogs and menus) are tested in Firefox and in WebKit,
       Safari's engine, on every change to the kit, and a fault reported in one is fixed where the
       fix is reasonable. Where one lacks something the app uses, the app may look different there,
       or leave that one feature off with its reason, rather than wait on it.
    3. **Other browsers**, and earlier releases of these, are not supported. The app does not
       check a browser's name or version, and does not turn anyone away for it.
