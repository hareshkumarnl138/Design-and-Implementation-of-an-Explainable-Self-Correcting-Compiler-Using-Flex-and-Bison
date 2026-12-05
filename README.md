# Explainable Self-Correcting Compiler (Flex + Bison)

**Design and Implementation of an Explainable Self-Correcting Compiler Using Flex and Bison with Intelligent Error Diagnosis and Automated Code Repair**

A compiler project for a defined subset of C. It combines a Flex lexer, Bison parser, AST construction, initial semantic analysis, three-address intermediate code generation, explainable Python diagnostics, conservative repair candidates, and compiler-backed repair validation.

> **Status:** The lexer, parser, AST, initial scoped semantic checks, and TAC output are implemented for a subset of C. The Python diagnosis/repair layer and Flask/browser interface are present. Repair candidates are now re-analyzed by the actual compiler before the API applies them. The TAC optimizer is available through an end-to-end pipeline command; broader grammar/type coverage remains future work.

## Features

- Flex lexer with source locations and lexical diagnostic codes
- Bison grammar for a practical subset of C
- Parser driver with syntax diagnostics, AST JSON output (`--ast`), TAC output (`--tac` or `--ir`), and statement-level error recovery that can report multiple malformed statements in one function
- AST nodes for declarations, functions, blocks, control flow, and expressions
- Initial semantic checks for undeclared identifiers, same-scope redeclarations, invalid function calls, return-type errors, and `break`/`continue` used outside loops
- Three-address code generation for supported expressions, assignments, calls, returns, branches, and loops, with nearest-loop `break` targets and correct `continue` targets for `while`, `do-while`, and `for`
- TAC optimizer with per-function CFG construction, target-aware C scalar constants, width/signedness-aware integer folding, assignment/return conversions, float32/binary64 rounding, call-aware propagation, constant-branch pruning, unreachable-block elimination, and CFG-wide dead-temporary elimination; end-to-end `compiler_pipeline.py` supports `-O0` and `-O1`
- Explainable Python heuristic diagnosis enriched with compiler semantic findings (undeclared names and same-scope redeclarations), including typo hints only when a single declared name is the uniquely closest match; ambiguous matches are explained without guessing
- Conservative repair candidate generation
- Compiler-backed validation of repair candidates using the Flex/Bison parser and semantic pass
- Flask JSON API and browser UI
- Profile-guided hot-path analysis, adaptive leaf inlining, and TAC VM runtime microbenchmarking (Stage 3.26)\n- Native GCC profile generation/use, optional Linux hardware performance counters, and benchmark-driven native optimization-level selection (Stage 3.27)\n- Automated lexer, parser, diagnosis, repair-validation, and API tests

The parser is not a complete ISO C parser. TAC is an educational intermediate representation, not machine code. Some C constructs and control-flow details (including full pointer/array semantics) are not yet supported. Diagnosis rules remain heuristics and can miss errors or report false positives. A repair is applied by the API only when the compiler executable is available and accepts the candidate; all changes should still be reviewed.

## Requirements

On Debian/Ubuntu:

```bash
sudo apt update
sudo apt install build-essential flex bison make python3 python3-pip
python -m pip install -r requirements.txt
```

## Build and test

From the repository root:

```bash
make
make test
```

Run lexical analysis:

```bash
./compiler/build/lexer tests/fixtures/valid_basic.c
./compiler/build/lexer --json tests/fixtures/invalid_lexical.c
```

Run syntax analysis and AST generation:

```bash
./compiler/build/parser tests/fixtures/valid_basic.c
./compiler/build/parser --ast tests/fixtures/valid_basic.c
```

Generate three-address code:

```bash
./compiler/build/parser --tac tests/fixtures/valid_basic.c
```

Read source from standard input:

```bash
echo 'int main(void) { int a = 2; int b = 3; return a + b * 4; }' | ./compiler/build/parser --tac -
```

## Run the compiler optimization pipeline

Build the compiler first:

```bash
make
```

Generate raw TAC (optimization disabled):

```bash
python3 compiler_pipeline.py tests/fixtures/valid_basic.c -O0
```

Generate optimized TAC with a basic-block/CFG summary and instruction-count report:

```bash
python3 compiler_pipeline.py tests/fixtures/valid_basic.c -O1 --blocks --report

# For 64-bit Windows / MinGW (LLP64: long is 32-bit)
python3 compiler_pipeline.py tests/fixtures/valid_basic.c -O1 --target-abi llp64 --blocks --report

# Compare raw and optimized TAC in the TAC virtual machine
python3 compiler_pipeline.py tests/fixtures/valid_basic.c -O1 --target-abi llp64 --validate

# Compile the original C source with GCC/Clang and compare native output against both TAC versions
python3 compiler_pipeline.py tests/fixtures/valid_basic.c -O1 --target-abi llp64 --native-validate

# Use a specific native compiler and a test matrix
python3 compiler_pipeline.py tests/fixtures/native_args.c -O1 --target-abi llp64 --native-validate --native-compiler gcc --case '[0]' --case '[1]' --case '[42]'

# Reproducible randomized C-subset differential validation (20 generated programs)
python3 randomized_validate.py --seed 7351 --cases 20 --target-abi llp64 --native-compiler gcc

# Replay a failing/randomized campaign exactly using its seed
python3 randomized_validate.py --seed 7351 --cases 50 --target-abi llp64 --native-compiler gcc

# Run multiple main() argument cases (repeat --case; each value is a JSON array)
python3 compiler_pipeline.py tests/fixtures/native_args.c -O1 --target-abi llp64 --validate --case '[0]' --case '[1]' --case '[42]'
```

- `-O0` emits the parser's original TAC.
- `-O1` applies type-aware global propagation/folding, constant-branch pruning, unreachable-block elimination, and CFG-wide dead-temporary elimination.
- `--target-abi lp64` uses 64-bit `long` (typical 64-bit Unix); `--target-abi llp64` uses 32-bit `long` and 64-bit pointers (64-bit Windows / MinGW). The default is `lp64`.
- `--blocks` prints block successors to standard error.
- `--report` prints TAC instruction counts before and after optimization to standard error.
- `--validate` runs both raw `-O0` TAC and optimized `-O1` TAC through the differential TAC VM and compares observable standard output and `main()`'s return value. A mismatch exits with status 3 and prints the failing input case plus recent instruction traces.
- Repeat `--case '[...]'` to supply different JSON arrays of numeric scalar arguments to `main()`. With no `--case`, validators run once with no arguments. Both validation modes require `-O1`.
- `--native-validate` compiles the original C source using GCC or Clang (default `cc`), then compares native stdout and process exit status against both raw and optimized TAC execution. It uses a generated wrapper to invoke supported scalar `main` parameters with the same values as the TAC VM.
- `--native-compiler` selects the native C compiler; `--native-timeout` sets the timeout per native execution. Native validation requires a standard `int main(...)` and supported scalar parameters. Compilation/runtime failures and unsupported TAC fail closed.
- **Safety:** native validation executes the source program with your user permissions. Only run it on source you trust. It is a bounded local check, not a sandbox.

The `-O1` optimizer performs global CFG data-flow analysis independently for each function. Constant facts are intersected at control-flow joins; unknown calls invalidate globals and address-taken locals while preserving non-escaped local scalar constants; temporary liveness is solved backwards over CFG successors.
## Run the diagnosis and repair API

```bash
python -m pip install -r requirements.txt
make
python backend/app.py
```

Open `http://127.0.0.1:5000`.

- `GET /api/health` — API and compiler availability
- `POST /api/diagnose` — heuristic findings plus real compiler validation
- `POST /api/repair` — generate a candidate, validate it with the compiler, and apply it only if validation succeeds

POST endpoints expect JSON with a string field named `source`.

Example:

```json
{"source":"int main(void) { return 0 }"}
```

If a candidate fails parsing or semantic analysis, the API preserves the original source and reports the compiler diagnostics.

## Repository structure

```text
.
├── compiler/       Flex lexer, Bison grammar, AST, semantic and TAC modules
├── diagnosis/      Explainable diagnosis, repair candidates and validation
├── backend/        Flask JSON API
├── frontend/       Browser UI
├── tests/          Lexer/parser/diagnosis/API tests and C fixtures
└── docs/           Roadmap, architecture, and lexer documentation
```

## Next development milestones

1. Build basic blocks and implement constant folding, propagation, and dead-code elimination over TAC.
2. Expand TAC coverage for more C constructs and improve expression semantics.
3. Expand parser-aware repair rules and improve source-range tracking.
4. Evaluate detection accuracy, successful repairs, and false-fix rate.

See [the roadmap](docs/ROADMAP.md) and [architecture notes](docs/architecture.md).


## Advanced semantic analysis (Stage 2)

The semantic pass now checks declared function signatures at call sites:
- Reports `SEM011` when a call supplies the wrong number of arguments.
- Reports `SEM012` when an argument type is incompatible with its parameter.
- Reports `SEM013` as a warning when a local variable may be read before initialization.
- Tracks simple initialization through declaration initializers and direct assignments.
- Parameters are considered initialized when a function body is analyzed.

These are educational C-subset checks. Definite-assignment analysis merges initialization across `if`/`else` branches and recognizes simple constant conditions. Loop-aware analysis handles guaranteed first execution for `do-while`, first-test and initializer side effects for `while`/`for`, and conservative handling of body writes and breaks; full CFG analysis is now implemented for tracked scalar identifiers; pointer/array alias analysis remains future work.


### Control-flow-aware initialization (Stage 2.1)

The semantic pass merges local initialization states across `if` branches:
- A variable is considered definitely initialized after an unknown-condition `if` only when it is initialized on both the then and else paths.
- Without an `else`, the unchanged path is included in the merge.
- Simple literal conditions such as `if (1)` and `if (0)` are evaluated to avoid warnings for a statically skipped branch.
- Writes inside `while`, `do-while`, and `for` loops are conservatively not propagated past the loop in this phase; precise post-loop and early-exit analysis remains future work.

This describes the earlier structured-analysis stages; Stage 2.3 below supersedes them with a CFG fixed-point solver.


### Loop-aware definite assignment (Stage 2.2)

The semantic pass now models loop-specific initialization guarantees conservatively:
- `while`: analyzes the first condition evaluation (including its side effects), but does not assume the body executes.
- `do-while`: analyzes the body as a guaranteed first execution; a possible `break` in the current loop prevents body writes from being treated as definite after the loop.
- `for`: evaluates the initializer and first condition before analyzing a speculative body/step. Initializer assignments remain definite; body and step writes are not assumed to execute.
- A declaration in a `for` initializer is scoped to that loop and is not visible afterward.
- Empty `for` initializer, condition, and step clauses are retained explicitly in the AST so semantic analysis and TAC generation use the correct clause positions.

This describes the earlier structured loop-analysis stage; Stage 2.3 below supersedes it with a CFG fixed-point solver.


### Full CFG and definite-assignment data flow (Stage 2.3)

The parser now builds a per-function control-flow graph and runs a forward *must* data-flow analysis to a fixed point:
- Each CFG node represents a variable read, write, branch, or control transfer.
- The input state at a join is the intersection of initialized-variable states from reachable predecessors.
- Loops add back edges and are solved iteratively; break and continue connect to their nearest enclosing loop's exit/continuation targets.
- Return nodes terminate the path, so unreachable statements after a return do not contribute diagnostics.
- Short-circuit && and || expressions have conditional edges, so assignments in a possibly skipped right-hand expression are not considered definite.
- File-scope variables and function parameters begin initialized; local objects become initialized after their initializer or a reachable assignment.
- For initializer declarations retain loop-local scope.

The analysis reports SEM013 only after the fixed point has converged and only for reachable reads. It is still scoped to tracked scalar identifier bindings in the supported C subset; pointer aliasing, array-element granularity, volatile/atomic side effects, and full ISO C expression sequencing are outside its current model.


### Extended TAC constant evaluation (Stage 3.2)

The global optimizer now parses and folds additional C-subset constant forms:
- Decimal floating literals with exponent notation and `f/F/l/L` suffixes, such as `3.14e-2f`.
- Decimal, octal, hexadecimal, and binary integer literals, including common `U`, `L`, `LL`, and combined suffixes.
- Arithmetic, comparison, bitwise (`& | ^ << >>`), and logical (`&& ||`) binary operators.
- Unary logical-not, bitwise-not, unary plus, and unary minus.
- Integer division and remainder use C-style truncation toward zero.
- Constant replacement avoids quoted TAC string and character literals.

The optimizer avoids folding division/remainder by zero, invalid shift counts, non-integer bitwise operands, unsupported literal formats, and non-finite floating results. This is still an educational C-subset evaluator rather than a complete implementation of all C integer conversion, overflow, floating precision, or target ABI rules.


### Call-aware constant preservation (Stage 3.3)

The optimizer now models unknown function calls with targeted invalidation rather than clearing every known constant:
- File-scope objects identified by top-level `# declare` TAC records are invalidated after a call because a callee may access them.
- Function-scope variables whose addresses are taken (for example, `t1 = &local`) are treated as escaped and invalidated after calls because an alias may be used to modify them.
- Ordinary local scalar constants that are not address-taken are preserved across calls. Passing such a scalar as a normal argument is by value and does not itself make the caller's local object writable by the callee.
- The optimizer protects address-of operands from constant substitution, so `&local` is never rewritten as `&5`.
- Indirect and unknown calls use the same conservative global/escaped invalidation policy.

The TAC format uses source names rather than unique symbol IDs. If a local shadows a global with the same spelling, the optimizer conservatively invalidates that spelling after calls. Pointer alias analysis beyond explicit address-taking, static-local storage, volatile/atomic access, and full C memory-model rules remain outside this educational subset.


### Type-aware and overflow-safe TAC optimization (Stage 3.4)

The TAC generator emits function return and parameter type metadata, and the optimizer reads scalar declaration metadata from TAC comments. The constant evaluator supports two explicit data models:
- `lp64`: 32-bit `int`, 64-bit `long`, 64-bit `long long`.
- `llp64`: 32-bit `int`, 32-bit `long`, 64-bit `long long` (64-bit Windows / MinGW).

The evaluator applies C integer literal candidate rules for decimal and non-decimal constants, integer promotions, the usual arithmetic conversions, signed/unsigned result types, unsigned modulo arithmetic, and target-width conversion at assignments and returns. Signed overflow and undefined integer operations are not folded. Out-of-range conversion to a signed integer is left unchanged rather than assuming a target-specific result.

Floating-point constants use binary32 rounding for `float` and binary64 rounding for `double`; each folded floating operation is rounded to its result type. Float-to-integer conversion truncates toward zero when the result is in range. Non-finite values, float overflow, division by zero, and unsupported `long double` evaluation are left unfurled.

Select the ABI matching the compiler that produced the TAC. This implementation is intentionally conservative and is not a complete ISO C implementation: it does not model every rank/conversion extension, target-specific floating environment, excess precision mode, signed-char choice, pointer representation, or all implementation-defined and undefined behaviours. Long double is not folded.


### Optimization validation and differential testing (Stage 3.5)

The repository includes a deterministic TAC validation VM and a differential runner:
- The same supported TAC program is executed before optimization and after `-O1`.
- Each case compares captured standard output and `main()`'s return value.
- The VM supports function calls within the TAC program, labels, conditional/unconditional branches, scalar assignments and expressions, loops, parameters, returns, and the basic output functions `printf`, `puts`, and `putchar`.
- Use repeated `--case` JSON arrays to validate multiple sets of `main()` arguments. The validator prints the mismatching case and recent execution traces when observable behavior differs.
- Unsupported TAC instructions or external functions fail closed. They are reported as failed/inconclusive validation, never as a pass.

Example:
```bash
python3 compiler_pipeline.py tests/fixtures/valid_basic.c -O1 --target-abi llp64 --validate --report
```

The validator is a subset-level TAC interpreter, not a native binary equivalence proof. It does not support all C operations: notably pointer and array memory operations, arbitrary external libraries, interactive input, filesystem effects, signals, concurrency, and the complete C execution environment are outside its model. Passing validation proves that raw and optimized TAC agree for the tested cases within this VM's supported subset; it does not prove equivalence for all possible inputs or undefined/implementation-defined C behavior. Pair it with compiler tests and native tests for production-level confidence.


## Stage 3.6 — Native execution-based validation

The native validator compiles the original C source separately with GCC/Clang, renaming the source `main` entry and generating a small wrapper that passes the same supported numeric scalar test arguments to it. It compares the native process's standard output and exit status with:
1. The raw, unoptimized TAC run in the TAC VM.
2. The optimized TAC run in the TAC VM.

This three-way comparison helps distinguish a TAC-generation/VM mismatch (raw TAC differs from native C) from a potential optimizer regression (raw matches native but optimized does not). It supports a standard `int main(...)` with supported scalar parameters, repeatable numeric `--case` inputs, bounded execution time, and the scalar TAC/output subset already handled by the TAC VM. Unsupported function signatures or instructions fail closed.

Example:
```bash
python3 compiler_pipeline.py tests/fixtures/valid_basic.c -O1 --target-abi llp64 --native-validate --native-compiler gcc
```

Native validation executes compiled user code with the invoking user's permissions; it is not a security sandbox. Only use it with source code you trust. It does not prove equivalence for every possible input or for C features outside the TAC VM's supported subset.


## Stage 3.7 — Automated test-case generation and randomized differential testing

`compiler/randomized_testing.py` generates reproducible, bounded C-subset programs from a numeric seed. The current generator varies initial values, arithmetic parameters, moduli, conditional paths and loop form (`for`, `while`, and `do-while`). Generated cases initialize all values, keep loop bounds small, avoid zero divisors, and keep arithmetic within a safe range so comparisons do not intentionally rely on undefined signed overflow.

For each generated program, the runner:
1. Writes the generated C program to a temporary source file.
2. Compiles it to raw TAC using the Flex/Bison compiler.
3. Produces optimized TAC using `-O1`.
4. Compiles the original C source with GCC/Clang.
5. Compares native stdout/exit status against raw and optimized TAC VM execution.
6. Reports each passing/failing case and prints the exact generated source for replay/debugging on failure.

Run the campaign with `python3 randomized_validate.py --seed 7351 --cases 20 --target-abi llp64 --native-compiler gcc`. Reuse the same seed and case count to reproduce a campaign. CI runs a fixed 12-program seed on every push and pull request.

This is randomized testing over the compiler's supported scalar/control-flow subset, not unrestricted C fuzzing or a proof of equivalence. Unsupported TAC fails closed. Generated programs are designed to avoid undefined behavior; the tool should not be treated as a general-purpose sandbox for arbitrary source code.


## Stage 3.9 — Compiler robustness and mutation testing

Run the deterministic stress, mutation, parser-recovery and regression-corpus campaign:

```bash
make robustness
```

Run the C compiler under AddressSanitizer and UndefinedBehaviorSanitizer:

```bash
make sanitizer-test
```

The harness checks deeply nested expressions, high declaration counts, long identifiers, multiple function definitions, syntax/lexical mutations, and recovery after multiple statement errors. Permanent regression inputs and their expected outcomes are listed in `tests/regression_corpus/manifest.json`. A failed run stores the exact generated C input and JSON metadata (including seed and replay command) in `artifacts/stage39-failures/`. The sanitizer target instruments the compiler executable, not generated C programs; parser and lexer inputs are provided to that instrumented process. This is compiler memory-safety testing, not a security sandbox.


## Stage 3.10 — Intelligent grammar-based compiler fuzzing and bug localization

The Stage 3.10 harness adds a seeded grammar-based generator for the supported C subset. It produces bounded functions containing initialized scalar declarations, arithmetic/logical expressions, assignments, conditionals, and `for`/`while`/`do-while` constructs. Each generated program is checked in both AST-JSON and TAC modes with a per-process timeout.

The fuzzer uses AST node-kind structural feedback to retain inputs that add new syntax-tree features to its corpus. This is structural AST feedback, not machine-code edge or basic-block coverage. A failing input is classified by the stage and failure signature (timeout, process signal, parser/semantic rejection, AST JSON failure, or TAC-generation failure). The harness applies bounded delta-debugging to minimize the input while preserving the same failure signature, then writes the minimized C source and replay metadata as regression-ready fixtures under `artifacts/stage310-regressions/`.

Run the reproducible campaign:

```bash
make fuzz
# Or customize the seed and number of generated programs:
python3 intelligent_fuzz.py --seed 31010 --cases 80
```

The runner saves its summary and failures under `artifacts/stage310-failures/`. Regression-ready minimized sources and metadata are written separately under `artifacts/stage310-regressions/` when a failure is found. Generated programs target the implemented C subset; this is not unrestricted ISO C fuzzing or a sandbox for untrusted programs.


## Stage 3.11 — Semantic-aware fault injection and automated repair validation

The Stage 3.11 harness starts from a deterministic valid C-subset program and injects four controlled faults: a missing declaration semicolon, a one-character undeclared-identifier typo, a same-scope duplicate declaration, and a `break` outside a loop. It checks compiler diagnostics against the expected fault class, then runs the existing conservative repair engine.

A repair is counted as successful only when the real Flex/Bison compiler accepts the complete candidate and its generated TAC output exactly matches the valid seed program. Ambiguous or intent-dependent semantic faults remain unchanged and are recorded for manual review; they are not silently auto-repaired. The harness writes mutated inputs, accepted repaired sources, per-case JSON metadata, and a campaign report under `artifacts/stage311-regressions/` and `artifacts/stage311-failures/`.

Run the campaign after building the compiler:

```bash
make fault-injection
# Equivalent direct command:
python3 stage311_validate.py
```

The campaign covers a small, explicit set of supported-C-subset faults. TAC text equivalence is a targeted regression check for these controlled repairs, not a proof of general semantic equivalence or a substitute for native differential testing.


## Stage 3.12 — Intelligent repair ranking and confidence-based selection

Stage 3.12 adds `diagnosis/repair_ranking.py`, which generates multiple conservative repair candidates from existing syntax-repair rules and compiler-derived undeclared-identifier suggestions. Each candidate receives an explainable heuristic score based on diagnostic evidence, repair-rule reliability, edit size, full compiler validation, and TAC generation. Candidates that fail compiler validation or TAC generation are ineligible.

The top candidate is selected for recommendation only when it meets the configured confidence threshold (0.78) and exceeds the next eligible candidate by the required ranking margin (0.08). If candidates are tied or insufficiently separated, the original source is preserved and manual selection is required. Confidence scores are heuristic ranking scores, not calibrated probabilities or guarantees of semantic correctness.

The Flask endpoint `POST /api/repair/ranked` returns candidate details, scores, validation outcomes, and the recommended source without silently changing the submitted source. Run the deterministic campaign with:

```bash
make repair-ranking
# Or:
python3 stage312_validate.py
```

The campaign covers a missing-semicolon repair, a uniquely suggested identifier typo, and an ambiguous identifier typo. Compiler acceptance and TAC generation are required gates; broader native differential equivalence remains a separate validation step.


## Stage 3.13 — Context-aware program repair and automated explanations

Stage 3.13 adds `diagnosis/repair_context.py` to filter identifier-repair suggestions against declarations visible at the diagnostic location. The source-level scope model accounts for nested brace scopes, declaration order, and shadowing, while ignoring braces inside comments and string/character literals. It is intentionally conservative and limited to the scalar declaration subset; the compiler semantic pass remains authoritative.

The Flask endpoint `POST /api/repair/explain` returns candidate-by-candidate unified diffs, repair rules, explanations, compiler/TAC validation status, and an audit note. The response explicitly labels semantic preservation as `not_proven`: compiler acceptance and TAC generation do not establish equivalence to the programmer's intended behaviour. Review diffs and run representative differential tests before accepting a repair.

Run the context-aware regression campaign with:

```bash
make context-repair
# Or:
python3 stage313_validate.py
```

The campaign checks visible declarations, out-of-scope rejection, shadowing, and explanation safety claims. The complete tests are in `tests/test_repair_context.py`.


## Stage 3.14 — Advanced semantic repair and regression-based behaviour verification

Stage 3.14 uses compiler-emitted CFG definite-assignment diagnostics (`SEM013`) to propose conservative scalar initializer repairs. Candidate generation is restricted to visible, supported scalar declarations with a simple uninitialized declarator; complex and ambiguous declarations remain manual-review cases.

The new `POST /api/repair/semantic` endpoint requires explicit regression cases containing `args`, `expected_stdout`, and `expected_exit_code`. A candidate is eligible only when it passes the compiler, raw TAC, optimized TAC, and native execution against every supplied expected result. This is a contract check, not proof of equivalence to the original program: initializing an indeterminate value intentionally changes its fallback behaviour, so the user must review and approve the proposed change.

Run the deterministic Stage 3.14 campaign with:

```bash
make semantic-repair
# Or:
python3 stage314_validate.py
```

The JSON report is written to `artifacts/stage314/stage314-report.json`.


## Stage 3.15 — Multi-file project analysis and cross-function dependencies

Stage 3.15 adds `diagnosis/project_analysis.py` and two project endpoints:

- `POST /api/project/analyze` — accepts a `files` object mapping relative paths to source text, parses every supplied `.c` translation unit, indexes function definitions, resolves project-local function calls, reports cross-file argument-count mismatches and duplicate definitions, and builds caller/dependency maps.
- `POST /api/project/repair` — proposes a unique same-arity function-name correction when an unresolved call closely matches a function defined elsewhere in the supplied project. Each proposal is applied only to an in-memory copy and the entire project is re-analyzed. No source is changed automatically.

Quoted `.h` includes are indexed as dependency edges and include cycles are reported. Header prototypes are not parsed or used for signature resolution: the current Flex/Bison grammar supports function definitions rather than full C declarations/prototypes. External library calls and definitions omitted from the submitted project may therefore remain unresolved warnings. Function-name suggestions require human confirmation because a similar name is not proof of programmer intent.

Example API payload:

```json
{
  "files": {
    "src/main.c": "int main(void) { return add(1, 2); }",
    "src/math.c": "int add(int a, int b) { return a + b; }"
  }
}
```

Run the Stage 3.15 campaign:

```bash
make project-analysis
# Or:
python3 stage315_validate.py
```

The report is written to `artifacts/stage315/stage315-report.json`. Automated tests are in `tests/test_project_analysis.py`.


## Stage 3.16 — Whole-program interprocedural data-flow analysis

Stage 3.16 indexes supplied file-scope scalar definitions, extracts direct global reads/writes from function ASTs, and propagates those effects through uniquely resolved project-local function calls until a fixed point is reached. Reports include per-function direct/transitive effects, global reader/writer maps, and writer-to-reader dependency edges. Repeated global definitions are flagged for review.

New APIs:
- \`POST /api/project/dataflow\` — whole-project global-variable and interprocedural effect analysis.
- \`POST /api/project/repair/interprocedural\` — conservative compiler-diagnostic-driven global spelling proposals, each checked by re-analyzing the complete project. Original files are never modified automatically.

Example:

\`\`\`bash
make interprocedural-analysis
# Or:
python3 stage316_validate.py
\`\`\`

The report is written to \`artifacts/stage316/stage316-report.json\`.

This is a supported-subset analysis, not a complete C memory/linkage model. Pointer aliases, escaped addresses, arrays/aggregates, function pointers, indirect calls, concurrency, and complete \`extern\`/ABI semantics remain outside scope. Candidate repairs require human review; compiler acceptance is not proof of intended behaviour.


## Stage 3.17 — Whole-program control-flow and side-effect analysis

Stage 3.17 adds \`diagnosis/whole_program_semantics.py\` and \`POST /api/project/semantics\`. It builds conservative AST-level control-flow summaries for supplied translation units, propagates global reads and writes through project-local calls, classifies function side effects, detects recursive call-graph components, and reports advisory optimization opportunities for functions with no detected global effects.

Run the deterministic campaign:

\`\`\`bash
make whole-program-semantics
# Or:
python3 stage317_validate.py
\`\`\`

The report is written to \`artifacts/stage317/stage317-report.json\`.

No source or TAC optimization is automatically applied. The current analysis is limited to the supported C subset and does not prove purity in the presence of pointers, aliases, I/O, allocation, external calls, volatile/atomic state, signals, or concurrency. Recommendations require review and separate behavioral validation.


## Stage 3.18 — Interprocedural program slicing and dead-code analysis

The `POST /api/project/slicing` endpoint builds statement-level def-use dependency edges, backward slices from detected observable sinks, and interprocedural call dependencies across supplied translation units. Potentially dead local definitions are review-only candidates; no source changes are made. The Stage 3.18 campaign also compares native C execution with raw and optimized TAC:

```bash
make
make program-slicing
python stage318_validate.py --report artifacts/stage318/stage318-report.json
python -m unittest discover -s tests -p 'test_*.py' -v
```

The analysis uses a conservative source-order approximation, not full CFG reaching-definitions. Pointer/alias effects, shadowed-name binding, arbitrary external effects and complete C semantics are not proven. Differential success covers only the selected fixture and supported TAC/native VM cases.


## Stage 3.19 — Path-sensitive SSA and proof-guided dead-code elimination

The `POST /api/project/ssa` endpoint returns CFG-based SSA analysis for supplied C translation units, including dominators, dominance frontiers, phi nodes and predecessor-specific incoming versions. The conservative dead-code pass removes only unused pure scalar temporary assignments from TAC candidates; it retains calls and unknown effects. A differential campaign compares raw TAC with the candidate TAC:

```bash
make
make ssa-analysis
python stage319_validate.py --report artifacts/stage319/stage319-report.json
python -m unittest discover -s tests -p 'test_*.py' -v
```

The proof scope is limited to supported scalar TAC instructions. This is not a formal proof of full C observational equivalence; memory SSA, pointer aliases, volatile/atomic state, external effects and relational path-condition solving remain out of scope. Source files are never automatically modified.


## Stage 3.20 — Interprocedural SSA, memory dependence and LICM analysis

Stage 3.20 combines per-file CFG/SSA construction with project-wide call and global-memory-effect summaries. It reports interprocedural read-after-write dependencies, discovers natural loops from CFG backedges, and surfaces conservative pure-scalar LICM candidates with auditable proof obligations. Candidates are rejected when their loop contains calls or memory operations.

Run:

```bash
make
make advanced-optimization
python stage320_validate.py --report artifacts/stage320/stage320-report.json
python -m unittest discover -s tests -p 'test_*.py' -v
```

The `POST /api/project/optimization` endpoint accepts the same project-file JSON payload used by other project endpoints. No source or TAC is modified. The proof scope is structural and bounded: no code motion is performed, and the system does not claim complete C memory SSA, pointer alias analysis, or formal observational equivalence for arbitrary programs.


## Stage 3.21 — Memory SSA and alias-aware dependence analysis

Added `diagnosis/memory_ssa.py` to create per-function version chains for explicitly declared file-scope scalar objects, record memory definitions and uses, and emit memory def-use dependence edges. Calls and pointer/indirect-memory syntax create conservative unknown-memory clobbers. The analysis explicitly reports that complete alias analysis is not implemented and never modifies source or TAC.

The new `POST /api/project/memory-ssa` endpoint accepts the standard project `files` payload and returns per-translation-unit Memory SSA reports. Run `make memory-ssa` or `python stage321_validate.py`; the deterministic report is written to `artifacts/stage321/stage321-report.json`.

This is a bounded scalar-global memory model, not full ISO C Memory SSA: pointer aliasing, heap objects, aggregates, concurrency, volatile/atomic operations, and external side effects require further modelling. Unknown calls and indirect-memory syntax are treated as clobbers rather than assumed safe.


## Stage 3.22 — Alias analysis, preheader construction and executable LICM

Added `diagnosis/licm_transform.py` with a bounded alias classifier and a conservative TAC transformation. It identifies natural loops from CFG backedges, rejects loops containing calls or indirect-memory syntax, and hoists only pure scalar temporary assignments whose dependencies are not written in the loop. A dedicated preheader is inserted before the loop header and outside branches are redirected through it. The Flask endpoint `POST /api/project/licm` returns transformed TAC without modifying submitted source files.

The deterministic campaign and unit tests compare raw and transformed TAC using the existing differential VM. This is bounded optimization evidence, not a proof of equivalence for all C programs. The alias classifier is not a complete points-to analysis; pointer arithmetic, heap/aggregate objects, volatile/atomic operations, concurrency and external side effects are not fully modelled. Only one eligible loop per function is transformed per pass; unsupported shapes remain unchanged.


## Stage 3.23 — Interprocedural Memory SSA, points-to and memory-aware global code motion

Added `diagnosis/interprocedural_memory.py` to combine supplied translation-unit TAC with a project-wide function index. It propagates direct global read/write effects through unique project-local calls, records address escapes and syntactically visible indirect targets, creates per-function memory-version chains with call-effect imports, and treats unresolved/external calls as unknown memory clobbers. It reports pure scalar global-code-motion candidates only when no indexed global dependency or indirect/call effect is present. Candidates are advisory proof obligations; no TAC or source rewrite is performed.

Added `POST /api/project/interprocedural-memory`, unit tests, `stage323_validate.py`, a Make target and CI campaign. This is a bounded points-to approximation, not a complete pointer solver. Arbitrary pointer assignments/arithmetic, heap and aggregate objects, function pointers, volatile/atomic state, concurrency and external I/O remain incomplete. Per-function memory versions are not a linker-level unified memory graph; differential checks do not prove equivalence for all C programs.


## Stage 3.24 — SCCP, memory-aware GVN, PRE and verified cross-block motion

Added `diagnosis/stage324_optimization.py`: a bounded executable-edge SCCP solver, memory-epoch-scoped block-local GVN, advisory PRE candidates, and a raw-versus-LICM TAC VM verification wrapper. Added `POST /api/project/advanced-optimization`, `make advanced-optimization-324`, tests and a deterministic CI campaign. The endpoint never modifies submitted source.

Run `make advanced-optimization-324`. SCCP covers a bounded scalar TAC subset; GVN invalidates on calls and indirect-memory syntax. PRE remains advisory pending edge splitting and dominance proofs. Motion validation reuses the conservative LICM pass and only checks bounded TAC VM cases—not all C executions. Full ISO C, complete pointer/heap aliasing, volatile/atomic and concurrency are not modelled.
\n\n## Stage 3.25 — interprocedural optimization, specialization and verified leaf inlining\n\nAdded bounded direct-call/global-effect fixed-point summaries, constant-argument function specialization candidates, and a restricted straight-line leaf inliner. Inlining candidates are returned only when the repository TAC VM differentially validates original versus candidate TAC. API: `POST /api/project/interprocedural-optimization`; run `make interprocedural-optimization-325`. The API never edits submitted source.\n\nScope: only straight-line scalar leaf functions are inlined; unsupported calls, memory operations and control flow fail closed. Differential validation is bounded by the TAC VM and is not a formal proof for all C programs.\n

## Stage 3.26 — Profile-guided optimization and runtime validation

The profile-guided analysis endpoint is `POST /api/project/profile-guided-optimization`. Supply the usual `files` object plus a `profile` object with `function_counts`, `block_counts`, and `call_counts`. Call-site keys use `caller->callee`; block keys use the basic-block names emitted by the TAC CFG builder. Counters must be non-negative integers and function/block names must exist in the submitted TAC.

The analyzer identifies hot functions and blocks, evaluates eligible Stage 3.25 leaf-inlining sites against profile thresholds, and only returns an inlined TAC candidate when every eligible site in the joined input is hot and the bounded TAC VM differential comparison passes. It also reports median baseline/candidate execution time from repeated TAC VM runs. No source files are modified.

Example profile:

```json
{
  "schema": "stage326-v1",
  "function_counts": {"main": 1200, "increment": 900},
  "block_counts": {},
  "call_counts": {"main->increment": 850}
}
```

The default hot thresholds are 100 executions for functions, blocks, and call sites. Benchmark defaults are 25 executions per sample and 5 samples; the API accepts optional integer overrides from 1 to 10000. Measurements are Python TAC VM microbenchmarks, not native machine-code timings. Profiles are caller-supplied; production native instrumentation is not yet implemented. Inlining remains limited to the supported pure straight-line scalar leaf subset and bounded differential checks, not a formal proof for all C programs.


## Stage 3.27 — Native profile instrumentation, hardware counters and benchmark-driven optimization

Run the native PGO and benchmark campaign:

```bash
make native-profile-327
```

The `diagnosis/stage327_native_pgo.py` module exposes `collect_native_profile` and `benchmark_native_cost_model`. The first compiles trusted C with GCC `-fprofile-generate`, executes the supplied workload, verifies that profile data was produced, then compiles a second binary with `-fprofile-use` and `-fprofile-correction`. The second compiles selectable `-O0`, `-O1`, `-O2`, and `-O3` candidates, warms them up, measures repeated native process runtimes, and selects the lowest median runtime. Optional Linux `perf stat` collection requests cycles, instructions, branches, branch misses and cache events; permission or host restrictions are reported as unavailable rather than treated as a failure.

This is native compiler PGO and benchmark-driven compiler-flag selection, not custom machine-code generation from the project's TAC. The GCC profile data is consumed by the PGO build, but function-level counter extraction is not yet surfaced in the report. Benchmarks are workload/machine-specific and short runs can be dominated by process startup. Native programs run with the current user's permissions; only benchmark trusted source.


## Stage 3.28 — Machine-level IR, register allocation and native code generation

Run the deterministic native backend campaign with `make native-codegen-328`. The backend in `compiler/machine_backend.py` lowers the supported TAC subset into a machine-level instruction representation, computes live intervals and performs linear-scan register allocation with stack spills. It selects x86-64 System V instructions and emits GNU assembler syntax. GCC or Clang assembles and links the emitted code into a native executable.

Current scope is intentionally bounded to signed scalar integer operations, assignments, branches, labels and returns. Function calls, globals, pointers, arrays, floating point, unsigned overflow semantics and full ABI support are rejected or remain unsupported. This is an educational native backend, not a complete ISO C compiler backend.


## Stage 3.29 — Graph-coloured native backend and multi-function linking

The native x86-64 backend now builds a conservative live-interval interference graph and colours it using four System V callee-saved general-purpose registers. Values that cannot be coloured are assigned stack spill slots below the saved-register area. Generated functions preserve the allocated callee-saved registers, maintain 16-byte call-site stack alignment, pass up to six scalar integer arguments in the System V argument registers, receive integer results in EAX, and can call other functions emitted in the same assembly module.

Run the Stage 3.29 validation campaign:

```bash
python3 stage329_validate.py
make native-codegen-329
```

This is a bounded educational backend: interference is approximated from conservative linear live intervals rather than full CFG liveness. Calls are direct and limited to six integer arguments and functions defined in the same TAC module. Stack-passed arguments, variadic calls, floating point, pointers, arrays, globals and full ISO C ABI semantics remain unsupported. GCC/Clang performs assembly and linking.
