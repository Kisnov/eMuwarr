// The section the app showed before the one now coming into view. AppShell records each section once it is shown, after
// the sections' own effects have run (a parent's effects run after its children's), so a section reading this while it
// comes into view (`useAlEntrar`) gets the one the user came from. The sidebar moves with pushState, which fires no
// popstate, so this is the only way a section can tell where the user came from.
let shown: string | null = null

export function recordShownSection(section: string): void { shown = section }

export function previousSection(): string | null { return shown }
