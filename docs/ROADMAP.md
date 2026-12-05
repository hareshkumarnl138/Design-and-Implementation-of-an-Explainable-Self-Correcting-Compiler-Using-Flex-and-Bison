# Development Roadmap

Each step should finish with a successful build, passing tests, and a commit. CI status should be verified for the latest commit.

| Step | Deliverable | Status |
|---|---|---|
| 1 | Project scaffold, shared infrastructure, Flex lexer, CLI and lexer tests | Implemented |
| 2 | Initial Bison grammar, parser driver, syntax diagnostics and statement-level multi-error recovery | Implemented |
| 3 | AST construction, scoped symbol table, declarations and initial type checking | Implemented for a subset of C, including loop-control context checks |
| 4 | Diagnosis engine and root-cause grouping of cascading errors | Partial: heuristic rules plus structured compiler-backed semantic hints for undeclared names and same-scope redeclarations |
| 5 | Rule-based repair candidates and re-analysis | Implemented for conservative syntax candidates; semantic changes are suggestion-only to avoid guessing programmer intent |
| 6 | Three-address intermediate code generation | Initial TAC generator implemented |
| 7 | Flask backend and JSON API | Initial API implemented; compiler validation integrated |
| 8 | Web UI with editor, diagnostics, fixes and AST visualization | Initial UI implemented; diagnosis and validated repair integrated |
| 9 | Optional AI suggestions validated by the compiler | Planned |
| 10 | Evaluation using detection, repair and false-fix metrics | Planned |
| 11 | Basic-block construction and TAC optimizations | Implemented global per-function CFG data-flow constant propagation/folding, constant-branch and unreachable-block elimination, and CFG-wide dead-temporary elimination via `compiler_pipeline.py` (`-O0`/`-O1`) |
| 12 | Resolve loop-control targets in TAC | Implemented nearest-loop `break` jumps and correct `continue` destinations for `while`, `do-while`, `for`, and nested loops; covered by parser integration tests |
| 13 | Advanced semantic analysis: function signatures, argument count/type checking, and local initialization tracking | Implemented initial subset checks; uninitialized reads are warnings and function argument mismatches are errors |
| 14 | Branch-aware definite-assignment analysis | Implemented conservative initialization-state merging for `if`/`else` and constant literal conditions |
| 15 | Loop-aware definite-assignment analysis | Implemented and superseded by the per-function CFG data-flow solver in Step 16 |
| 16 | Full control-flow graph and definite-assignment data-flow analysis | Implemented per-function CFG construction, predecessor edges, reachability, fixed-point must-analysis, short-circuit expression branches, break, continue, and return path handling; pointer/array alias analysis remains future work |
| 17 | Global TAC data-flow optimization | Implemented forward available-constant analysis with join intersection, branch pruning, unreachable-block elimination, and backward CFG liveness for dead temporary elimination; side-effecting calls are preserved |
| 18 | Extended constant evaluation and operator folding | Implemented decimal scientific floats, C integer bases and suffixes, arithmetic/comparison/bitwise/logical operators, unary operators, C-style integer division/remainder, and string-literal-safe substitution; full C conversion/overflow rules remain future work |
| 19 | Call-aware constant preservation | Implemented targeted call invalidation for globals and address-taken locals while retaining non-escaped local scalar constants; pointer alias and full C memory-model analysis remain future work |
| 20 | Type-aware and overflow-safe TAC optimization | Implemented LP64/LLP64 scalar type profiles, declaration/return/parameter metadata, C integer promotions and usual arithmetic conversions, signed overflow guards, unsigned wrapping, assignment/return conversions, and float32/binary64 rounding; full ISO C and long-double modelling remain future work |
| 21 | Optimization validation and differential testing | Implemented a fail-closed TAC VM, raw-versus-optimized stdout/return comparison, multiple main argument cases, execution traces on mismatch, and real-fixture factorial/printf regression coverage; full C runtime and native equivalence proof remain future work |
| 22 | Native execution-based validation | Implemented GCC/Clang compilation of original C, wrapper-based scalar main invocation, and three-way native/raw-TAC/optimized-TAC stdout and exit-status comparison; pointer/array memory operations, arbitrary I/O and full native sandboxing remain future work |
| 23 | Automated test-case generation and randomized differential testing | Implemented seeded bounded C-subset generation over arithmetic, branches, and for/while/do-while loops; each case is compiled, optimized, natively executed and compared against both TAC paths; CI runs a reproducible 12-program seed |\n| 24 | Advanced randomized testing, edge-case generation and compiler robustness evaluation | Added deterministic profiles for nested control flow, safe integer boundaries, user-function calls, and branch/expression combinations; bounded parser/native execution; failing source and replay metadata can be saved; CI runs a fixed advanced campaign |
| 25 | Interprocedural program slicing, dependency graphs and dead-code analysis | Implemented statement-level def-use graphs, backward slices, interprocedural call edges, advisory dead-definition findings and native/raw/optimized TAC differential validation; source is never changed automatically |
| 26 | Path-sensitive data-flow, SSA and proof-guided dead-code elimination | Added CFG dominators, dominance frontiers, SSA versions and phi nodes at join points; conservative unused pure temporary elimination is validated against raw TAC execution before eligibility |

## Build and test

From the repository root:

```bash
make
make test
```

The compiler subproject builds the standalone lexer and parser:

```bash
./compiler/build/lexer tests/fixtures/valid_basic.c
./compiler/build/parser tests/fixtures/valid_basic.c
./compiler/build/parser --ast tests/fixtures/valid_basic.c
./compiler/build/parser --tac tests/fixtures/valid_basic.c
```

## Design decisions

- The lexer and parser share numeric token IDs.
- Byte offsets and source locations are retained for diagnostic reporting.
- Parser recovery should synchronize at statement terminators so independent syntax faults later in a function can also be reported.
- JSON is the intended process boundary between compiler phases and the backend.
- TAC uses named temporaries and labels to make evaluation order and control flow inspectable.
- Repair candidates are never applied by the API until the real compiler accepts the candidate.
- Sanitizer-backed tests help detect memory errors.

## Current limitations

The grammar accepts a practical subset of C, not the full ISO C language. The parser builds an AST and performs scope-aware semantic checks, including function argument count/type validation and local initialization warnings. Pointer/array types, full C compatibility rules, and CFG-based definite-assignment analysis and global per-function TAC optimization are implemented for the supported C subset; pointer/array aliasing and full ISO C sequencing remain incomplete. TAC generation is educational and resolves `break` and `continue` to the nearest enclosing loop labels; some advanced C expression semantics are simplified. The Python diagnosis and repair rules are heuristics and are not substitutes for parser-aware validation. Compiler validation prevents an invalid candidate from being applied, but does not prove that a heuristic edit matches the programmer's intent.


## Stage 3.5 — Optimization validation and differential testing

The validation path compiles source to raw TAC, optimizes it, and runs both TAC variants in the same deterministic subset VM. It compares observable stdout and the `main()` return value across one or more supplied argument cases. Unsupported TAC is a validation failure, not a pass. The VM currently covers the repository's scalar TAC, local function calls, branches/loops, and basic console output; full C memory, I/O, and external-runtime behavior remain outside its scope.


## Stage 3.6 — Native execution-based validation

Native validation builds the original C source with GCC or Clang and executes it for the same numeric scalar `main()` argument cases used by the TAC VM. It compares native stdout and process exit status against both raw and optimized TAC. The report distinguishes raw TAC mismatch from optimizer-only mismatch where possible. It fails closed on unsupported main signatures or TAC instructions and enforces a per-run timeout. Native programs execute with the user's permissions; do not run untrusted source.


## Stage 3.7 — Automated test-case generation and randomized differential testing

A seeded generator produces bounded C-subset programs with initialized scalar variables, safe loop bounds and nonzero divisors. Each case is sent through the compiler, optimizer, native compiler and TAC VM. Native stdout and exit status are compared against raw and optimized TAC. Seeds make campaigns replayable, and failures include the generated source. CI runs a fixed 12-program campaign on each push and pull request.\n\n\n## Stage 3.8 — Advanced randomized testing and compiler robustness evaluation\n\nThe advanced generator adds deterministic profiles for nested loops and conditional blocks, safe integer boundary arithmetic, user-defined scalar functions, and nested branch/expression combinations. Generated programs avoid signed overflow, zero divisors, uninitialized reads, and unbounded loops so native-vs-TAC comparison has defined behaviour. The runner applies bounded compiler, native compilation, and execution timeouts; parser failures, non-zero compiler exits, unsupported TAC, mismatches, and timeouts fail the case. Use `--failure-dir` to preserve each failing C input and JSON replay metadata containing the seed, case index, profile, and reason. `--advanced` selects the Stage 3.8 generator while the default runner retains the Stage 3.7 baseline. Native execution is not a sandbox; only run trusted source.


## Stage 3.9 — Advanced compiler stress testing, mutation testing and automated regression corpus

Added a deterministic robustness harness with four stress-input families (nested expressions, declaration volume, long identifiers, and multiple function definitions), syntax/lexical mutation operators, an explicit multi-error parser-recovery case, and a versioned permanent regression corpus. Each run checks expected parser acceptance/rejection, diagnostic recovery counts, process timeouts, and sanitizer reports. Failed inputs and JSON replay metadata are saved under an artifacts directory. The top-level `make robustness` target runs the normal campaign; `make sanitizer-test` rebuilds the C compiler with AddressSanitizer and UndefinedBehaviorSanitizer before running a reduced stress/mutation campaign. CI executes both normal and sanitizer-backed robustness jobs. Sanitizer coverage checks the compiler process itself; it is not a general sandbox for arbitrary native C programs.


## Stage 3.10 — Intelligent compiler fuzzing and automated bug localization

Implemented a seeded grammar-based generator for the supported C subset, AST node-kind structural feedback, AST/TAC checks, bounded delta-debugging for reproducible failures, failure-phase classification, and regression-ready minimized artifacts. The AST feedback is structural coverage, not instrumented machine-code edge coverage. Run with `make fuzz`.

## Stage 3.11 — Semantic-aware fault injection and automated repair validation

Implemented deterministic syntax and semantic fault fixtures, compiler-diagnostic classification, integration with the existing conservative repair engine, compiler-backed acceptance checks, and TAC-output equivalence checks against the valid seed program. Two clear local edits (missing semicolon and unique identifier typo) are expected to be repaired and validated; duplicate declarations and `break` outside a loop remain suggestion/manual-review cases because automatic edits would require guessing programmer intent. Mutated fixtures, accepted repairs, and JSON reports are retained under `artifacts/stage311-regressions/`; unexpected failures are written under `artifacts/stage311-failures/`. Run with `make fault-injection`.


## Stage 3.12 — Intelligent repair ranking, multi-candidate repair and confidence-based selection

Implemented `diagnosis/repair_ranking.py` for deterministic candidate generation from conservative syntax edits and compiler-derived semantic spelling suggestions. Candidate scores combine diagnostic evidence, rule reliability, edit similarity, real compiler acceptance, and successful TAC generation. Compiler/TAC validation are hard eligibility gates. A recommendation is made only when the heuristic score reaches 0.78 and the margin over the next eligible candidate is at least 0.08; otherwise the original source is retained for manual review. Scores are explicitly heuristic ranking scores, not calibrated probabilities.

Added `POST /api/repair/ranked`, the `stage312_validate.py` campaign, `tests/test_repair_ranking.py`, and the `make repair-ranking` target. The deterministic campaign checks unique safe repairs and ambiguous equal-ranking candidates. Run with `make repair-ranking`.


## Stage 3.13 — Context-aware program repair, semantic preservation and automated repair explanation

Added `diagnosis/repair_context.py` with conservative lexical block-scope visibility, declaration-order filtering, shadowing resolution, and protection against braces inside comments/strings. Stage 3.12 semantic spelling candidates are now filtered to declarations visible at the use site. The Flask endpoint `POST /api/repair/explain` emits unified diffs, rule rationale, compiler/TAC validation evidence, and an explicit semantic-preservation status of `not_proven`. This avoids claiming behavioural equivalence from syntax acceptance alone. Added `tests/test_repair_context.py`, `stage313_validate.py`, CI execution, and `make context-repair`. Scope modelling is a conservative helper for the supported scalar subset; compiler semantic analysis remains authoritative.


## Stage 3.14 — Advanced semantic repair, control-flow-aware fix generation and regression-based behaviour verification

Added `diagnosis/semantic_repair.py`. It uses the compiler's CFG definite-assignment warning (`SEM013`) to locate reads that may be reached without an assignment, then proposes a zero initializer only for a visible, supported scalar declaration in a simple standalone form. Complex declarators are not rewritten. Initializing an indeterminate value changes behaviour, so the candidate is explicitly marked as requiring user review and an expected-behaviour contract.

Added `POST /api/repair/semantic`. It requires caller-supplied regression cases (`args`, `expected_stdout`, `expected_exit_code`) and admits a candidate only if the real compiler, raw TAC, optimized TAC, and native C execution all match every expected case. This verifies the supplied contract for those inputs; it does not prove equivalence to the original source or all possible inputs. Added `tests/test_semantic_repair.py`, `stage314_validate.py`, `make semantic-repair`, and CI campaign execution.


## Stage 3.15 — Intelligent multi-file project analysis and project-wide semantic repair

Added `diagnosis/project_analysis.py` to parse submitted `.c` translation units independently and construct a project symbol index for function definitions. The analyzer resolves cross-file calls, builds caller/dependency edges and function dependency cycles, reports duplicate definitions and exact argument-count mismatches, indexes quoted `.h` include edges, and detects include cycles.

Added `POST /api/project/analyze` and `POST /api/project/repair`. The repair layer proposes only unique, same-arity function-name suggestions, applies each suggestion to an in-memory project copy, and re-analyzes every translation unit before marking it eligible. It never modifies submitted project files automatically. Similarity is not proof of programmer intent, so every proposal remains subject to human review.

Scope limitation: the existing Flex/Bison grammar handles function definitions but not full C prototypes/declarations. Headers are currently dependency-indexed rather than parsed, and complete C linkage, macro, type/ABI and external-library resolution are not claimed. Added `tests/test_project_analysis.py`, `stage315_validate.py`, `make project-analysis`, and CI execution.


## Stage 3.16 — Whole-program interprocedural data-flow and global dependencies

Added \`diagnosis/interprocedural_analysis.py\` to index file-scope scalar objects and compute direct global reads/writes for each function. Function-call edges propagate global effects through a monotone fixed-point solver, so callers inherit the effects of uniquely resolved project-local callees. The report includes per-function direct/transitive summaries, global reader/writer indexes, write-to-read dependency edges, convergence metadata, and warnings for repeated global definitions.

Added \`POST /api/project/dataflow\` and \`POST /api/project/repair/interprocedural\`. The repair endpoint is deliberately conservative: it returns only compiler-diagnostic-driven unique global-name spelling proposals that pass whole-project re-analysis. It never edits submitted files automatically and does not claim semantic equivalence.

Run the deterministic campaign with:

\`\`\`bash
make interprocedural-analysis
# Or:
python3 stage316_validate.py
\`\`\`

The report is written to \`artifacts/stage316/stage316-report.json\`. Tests are in \`tests/test_interprocedural_analysis.py\`.

Limitations: the analysis is restricted to explicit scalar identifier references and uniquely resolved direct calls in the compiler's supported C subset. Pointer aliases, escaped addresses, arrays/aggregates, function pointers, indirect calls, concurrency, full \`extern\`/linkage semantics, and complete ISO C memory-model behaviour are not modelled. Global spelling proposals require human review.


| 26 | Advanced interprocedural control-flow, global state propagation and side-effect analysis | Added conservative whole-program control-flow summaries, propagated global read/write effects, recursion detection and advisory cross-module optimization opportunities; no automatic transformation is performed |\n| 27 | Profile-guided optimization, hot-path detection, adaptive inlining and runtime performance validation | Implemented caller-supplied profile counter analysis, hot function/block/call-site classification, profile-gated Stage 3.25 leaf inlining with differential validation, and repeated TAC VM runtime microbenchmarks |

## Stage 3.18 — Interprocedural program slicing and dead-code analysis

Added `diagnosis/program_slicing.py` with statement-level definition/use extraction, intra-function data-dependency edges, backward slices from detected return/call/global-write sinks, project-local interprocedural call edges, and advisory dead-definition candidates. Added `POST /api/project/slicing`, `stage318_validate.py`, tests and `make program-slicing`. The campaign invokes the existing native/raw-TAC/optimized-TAC differential pipeline on a repository fixture. No source or TAC is rewritten. Def-use flow is a conservative source-order approximation, not full CFG reaching-definitions; name-based binding, aliasing and unmodelled external effects limit precision.


## Stage 3.19 — Path-sensitive data-flow, SSA and proof-guided dead-code elimination

Added `diagnosis/ssa_analysis.py` to construct SSA form over the existing TAC control-flow graph, compute dominators and dominance frontiers, place phi nodes at merge points, and preserve predecessor-specific incoming versions. A conservative TAC DCE pass removes only unused temporary assignments with pure scalar RHS expressions; calls, indexing, address expressions and other side-effecting/unknown forms are retained. The validation campaign compares raw TAC with the SSA-guided candidate using the existing TAC VM. `POST /api/project/ssa` exposes project-file analysis. This is not a proof over all ISO C semantics: memory SSA, aliasing and relational path constraints are outside the model.


## Stage 3.20 — Interprocedural SSA, memory dependence and loop-invariant code motion

Added `diagnosis/advanced_optimization.py` to combine per-translation-unit CFG/SSA reports with the existing project call graph and transitive global read/write summaries. It emits interprocedural read-after-write dependency edges, detects natural loops from CFG backedges, and identifies narrowly eligible pure scalar loop-invariant expressions. Each LICM candidate carries explicit safety obligations; loops containing calls or memory operations are conservatively rejected.

Added `POST /api/project/optimization`, `stage320_validate.py`, `tests/test_advanced_optimization.py`, and `make advanced-optimization`. The CI campaign checks loop detection, candidate eligibility, call rejection, and the no-automatic-code-motion safety invariant.

This stage does not move instructions or claim a machine-checked proof of full C equivalence. SSA remains per translation unit; interprocedural relationships are represented by call/global-effect summaries. Pointer/heap/aggregate aliasing, complete memory SSA, external effects, volatile/atomic state, and full C undefined-behaviour reasoning remain unsupported. The verification certificates are bounded structural proof obligations, supplemented by regression testing, not a theorem covering all inputs.


## Stage 3.21 — Memory SSA and alias-aware dependence analysis

Introduced conservative per-function Memory SSA version chains for explicitly declared file-scope scalar objects, memory def-use edges, and unknown-memory clobbers for calls or indirect-memory syntax. Added `POST /api/project/memory-ssa`, `stage321_validate.py`, `tests/test_memory_ssa.py`, and `make memory-ssa`. The campaign verifies object indexing, version advancement, read-after-write dependence, unknown-call clobbering, and the explicit conservative-model boundary. No optimization or source mutation is performed.

Limitations: this does not implement full pointer/heap/aggregate alias analysis or complete ISO C memory semantics. Unknown effects are conservatively represented as clobbers; concurrent, volatile/atomic and external runtime effects remain outside the model.


## Stage 3.22 — Alias-aware LICM and preheader construction

Added a conservative alias classifier and an executable TAC LICM pass. The pass detects natural loops, rejects call/memory-effect loops, hoists pure scalar temporary expressions only when their dependencies are loop-invariant, creates a dedicated preheader, and redirects external branches. Added `POST /api/project/licm`, `stage322_validate.py`, unit tests, a Make target and CI campaign. Raw and transformed TAC are compared in the deterministic TAC VM. The alias model is bounded and is not a complete points-to analysis; unsupported loop shapes are left unchanged.


## Stage 3.23 — Interprocedural memory and alias-aware motion screening

Added interprocedural global effect propagation, bounded address-escape/indirection tracking, per-function Memory SSA events with imported unique-callee effects, conservative unknown-call clobbers, and advisory memory-dependence-aware global code-motion candidates. Added `POST /api/project/interprocedural-memory`, deterministic validation, tests, Make target and CI campaign. No code motion is applied in this stage; candidates are reported for review and later transformation work.


## Stage 3.24 — sparse conditional constant propagation, memory-aware GVN, PRE and verified cross-block motion

Added bounded executable-edge SCCP, memory-epoch GVN, advisory PRE join candidates and differential checking for the existing conservative LICM transform. Added `POST /api/project/advanced-optimization`, unit tests, `make advanced-optimization-324` and a CI campaign. Source files are not rewritten. Limitations include scalar TAC scope, advisory PRE and bounded differential checks rather than a universal proof.
\n\n## Stage 3.25 — interprocedural optimization, context-sensitive constants and verified function inlining\n\nImplemented bounded direct-call effect propagation, constant-argument specialization candidate discovery and conservative straight-line leaf inlining with TAC VM differential validation. Added project API, tests and CI campaign. Source files remain unchanged.\n

## Stage 3.26 — Profile-guided optimization, hot-path detection, adaptive inlining and runtime performance validation

Added `diagnosis/stage326_pgo.py` to validate caller-supplied function, basic-block and call-site counters, classify hot paths, and gate Stage 3.25's supported leaf inliner using execution-frequency thresholds. The pass only returns an inlined TAC candidate when every eligible call site in the analyzed TAC is hot and raw/candidate execution passes the existing differential TAC VM check. Repeated median runtime measurements are included for baseline and candidate TAC. Added `POST /api/project/profile-guided-optimization`, `stage326_validate.py`, unit tests, CI campaign and `make profile-guided-optimization-326`. Submitted source files are never modified.

Scope: profile counters are supplied by the caller; no native executable instrumentation or production profile collector is implemented. The benchmark measures Python TAC VM execution rather than native machine code. Function inlining is restricted to the pure straight-line scalar leaf subset from Stage 3.25. Differential testing is bounded and does not establish universal semantic equivalence.


## Stage 3.27 — Native profile instrumentation, hardware counters, optimization cost models and benchmark-driven code generation

Added `diagnosis/stage327_native_pgo.py` with a GCC native profile-generation/use cycle (`-fprofile-generate`, workload execution, `-fprofile-use`), optional Linux `perf stat` hardware event collection, and repeated native runtime comparisons for compiler optimization levels O0/O1/O2/O3. A simple measured-cost model selects the candidate with the lowest median runtime. Added native tests, a CI campaign and `make native-profile-327`. The stage benchmarks existing native compiler optimization modes; custom TAC-to-machine-code generation is not yet implemented. Hardware counters are best-effort and can be unavailable due to platform permissions. Run only trusted native C programs.


## Stage 3.28 — Machine-level IR, register allocation, instruction selection and native code generation

Added `compiler/machine_backend.py` to lower a bounded TAC subset into machine IR, compute live intervals, allocate two x86-64 caller-saved registers with stack spills, select integer instructions, and emit GNU x86-64 System V assembly. Added native executable validation, unit tests, CI campaign and `make native-codegen-328`. Scope is signed scalar integer operations, simple branches and returns. Calls, globals, pointers/arrays, floating point, unsigned semantics and complete ABI support remain future work.


## Stage 3.29 — Advanced register allocation and multi-function native linking

Implemented an educational interference-graph allocator using conservative linear live intervals, deterministic graph simplification/colour selection, four callee-saved x86-64 registers, explicit stack spills, System V scalar argument/return registers, direct intra-module function calls, and multi-function assembly linking. Validation covers graph conflicts, spill-frame layout, call lowering, unresolved symbols, and a native multi-function executable. Full CFG liveness, stack arguments, variadic calls, floating-point and complete C ABI support remain future work.
