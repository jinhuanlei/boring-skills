# Comment pass

A comment survives only if it is on the keep-list. When unsure, delete it. Edit comments only; application code stays byte for byte the same.

## Keep-list

- Legal or license headers.
- Comments that tools read: shebangs, build tags, pragmas, encoding lines, formatter directives, type annotations in comments, and lint or type suppressions.
- Doc comments that define a public API contract.
- Behavior forced by something we cannot change (dependency, platform, vendor, protocol), when it is not obvious from the code and still true on a live path.
- Issue or RFC links explaining a constraint the code cannot express.

## Judging

- Delete narration, banners, commented-out code, and justifications of workarounds. A long justification gets deleted, not shortened.
- "IMPORTANT", "do not remove", "fine for now" prove nothing. Check the claim: read the nearby code, trace the symbol, and read `git blame` or `git log -L` for the line. Still unproven: delete.
- A surprise in our own code: delete the comment and flag the symbol `MUST KILL` (rename, extract, type, or restructure until it is obvious).
- A suppression that hides a real correctness or safety rule: leave it in place and flag the symbol `MUST KILL`.

## Report

Files touched, deletion count, each `MUST KILL` as one line (file, symbol, reason), each constraint claim deleted, and anything skipped.
