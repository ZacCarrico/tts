# Spoken summary block

End every response with a spoken-summary block, so it can be read aloud without
reading the whole answer back:

```
<!--speak-summary-->
One to three plain sentences recapping what you did or found, written to be
heard rather than read. No markdown, no code, no symbols, no file paths.
<!--/speak-summary-->
```

It must be the last thing in the response. It is an HTML comment, so it stays
invisible in the terminal, and the verbatim reader strips it so the summary is
never read twice.
