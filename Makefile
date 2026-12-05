# Top-level entry point.
.PHONY: all build test robustness sanitizer-test fuzz fault-injection repair-ranking context-repair semantic-repair project-analysis interprocedural-analysis whole-program-semantics program-slicing ssa-analysis advanced-optimization memory-ssa licm-transform interprocedural-memory advanced-optimization-324 interprocedural-optimization-325 profile-guided-optimization-326 native-profile-327 native-codegen-328 native-codegen-329 clean

all: build
build:
	$(MAKE) -C compiler

# Build both tools with sanitizers and run lexer, parser, and Python API tests.
test:
	$(MAKE) -C compiler clean
	$(MAKE) -C compiler SANITIZE=0
	python3 -m unittest discover -s tests -p 'test_*.py' -v

robustness: build
	python3 robustness_validate.py --seed 39039 --stress-cases 24 --mutation-cases 24

fuzz: build
	python3 intelligent_fuzz.py --seed 31010 --cases 40

fault-injection: build
	python3 stage311_validate.py

repair-ranking: build
	python3 stage312_validate.py

context-repair: build
	python3 stage313_validate.py

semantic-repair: build
	python3 stage314_validate.py

project-analysis: build
	python3 stage315_validate.py

interprocedural-analysis: build
	python3 stage316_validate.py

whole-program-semantics: build
	python3 stage317_validate.py

sanitizer-test:
	$(MAKE) -C compiler clean
	$(MAKE) -C compiler SANITIZE=1
	python3 robustness_validate.py --seed 39039 --stress-cases 12 --mutation-cases 24 --failure-dir artifacts/stage39-sanitizer-failures --report artifacts/stage39-sanitizer-report.json

clean:
	$(MAKE) -C compiler clean

program-slicing: build
	python3 stage318_validate.py

ssa-analysis: build
	python3 stage319_validate.py

advanced-optimization: build
	python3 stage320_validate.py

memory-ssa: build
	python3 stage321_validate.py

licm-transform: build
	python3 stage322_validate.py

interprocedural-memory: build
	python3 stage323_validate.py


advanced-optimization-324: build
	python3 stage324_validate.py


interprocedural-optimization-325: build
	python3 stage325_validate.py


profile-guided-optimization-326: build
	python3 stage326_validate.py


native-profile-327:
	python3 stage327_validate.py


native-codegen-328:
	python3 stage328_validate.py


native-codegen-329:
	python3 stage329_validate.py
