# Russian coordination workloads

Use the full PR checkout for the [scenario driver](../../../tools/benchmarks/coordination/README.md).
`tools/publish.sh` excludes `docs/` from published snapshots. The driver resolves this directory
relative to its own file, even when the working directory or the Hub under study changes.
The [historical recount](../../../tools/benchmarks/coordination/results/recount.py) needs only its
own tables.

| Task | Original workload | Public tools | Optimized tools |
| --- | --- | --- | --- |
| QA with a late result | [T14](T14.json) | [T14 public](T14.public.json) | [T14 optimized](T14.optimized.json) |
| Review of a Git result | [F12](F12.json) | [F12 public](F12.public.json) | [F12 optimized](F12.optimized.json) |
| Orders and one clarification | [O31](O31.json) | [O31 public](O31.public.json) | [O31 optimized](O31.optimized.json) |

[Orders](orders.csv) supplies the rows for O31. [Historical hashes](historical.json) record the
instructions and tool definitions for all fourteen role and build combinations. The [English
translation](../../../tools/benchmarks/coordination/TRANSLATION.md) is for reviewers.

[Russian messages](ru.json) preserves the lead descriptions, fixed F12 order, tool diagnostics,
scripted replies and two independent expected strings used by the offline checks. The `{commit}`
placeholder receives the fixed edit commit. Scripted actors exercise the protocol offline and
do not contribute to historical measurements.

The [reader](../../../tools/benchmarks/coordination/protocol.py) checks SHA-256 over each file's
original UTF-8 bytes before use. Local attributes keep LF line endings on every platform.
Use the [protocol](../../../tools/benchmarks/coordination/PROTOCOL.md) to check timings and counts.
