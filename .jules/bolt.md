## 2024-03-24 - [Avoid Regex Recompilation in Text Utilities]
**Learning:** High-frequency utility functions like `clean_text` are called repeatedly for every processed email. Using `re.sub` with string patterns inline causes the regex engine either compile the pattern on the fly or rely on its small internal cache. When multiple patterns are used across many calls, this introduces unnecessary overhead.
**Action:** Pre-compiled regular expressions at the module level using `re.compile()` and utilized the `.sub()` method on the compiled objects. Next time I encounter high-frequency string processing, I should always check if regex patterns can be compiled once at initialization or module level.

## 2026-11-06 - [Bolt: Debounce search input to reduce API calls]
**Learning:** The dashboard search input was tied directly to the React Query key for fetching emails, causing unnecessary API requests per keystroke.
**Action:** Implemented a `useDebounce` hook to wrap the search input state before passing it to `useQuery`, significantly reducing backend load and UI sluggishness. This change was ultimately integrated by another PR and the PR attempting to resolve this task was closed as obsolete.
