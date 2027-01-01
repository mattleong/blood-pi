# The toolchain pin and Blood dependencies live in package.blood and package.lock.
export PATH := $(HOME)/.blood/bin:$(PATH)
BLOOD ?= blood
PYTHON ?= python3
PREFIX ?= $(HOME)/.local
DESTDIR ?=
export BLOOD

.PHONY: all deps release optimized test-sanitizers test-concurrency test-optimized install-optimized worker dev check unit integration test examples install bench bench-build bench-quick check-cosmic
.NOTPARALLEL:

all: release

deps:
	./scripts/fetch.sh

release: verify-bindings deps worker
	"$(BLOOD)" build --release

optimized: verify-bindings deps worker
	$(PYTHON) bench/optimize.py

test-sanitizers: deps
	BLOOD_NO_VERDICT_CACHE=1 "$(BLOOD)" test --frozen --dev --asan
	BLOOD_NO_VERDICT_CACHE=1 "$(BLOOD)" test --frozen --dev --tsan
	BLOOD_NO_VERDICT_CACHE=1 "$(BLOOD)" test --frozen --release --ubsan

test-concurrency: deps worker build/verify-contract
	mkdir -p build/.tsan
	"$(BLOOD)" build --frozen --dev --tsan -o build/.tsan/vamp
	cp vamp-js build/.tsan/vamp-js
	VAMPYRE_TEST_TSAN=1 VAMPYRE_TEST_BINARY="$(CURDIR)/build/.tsan/vamp" \
	VAMPYRE_CONTRACT_CHECK="$(CURDIR)/build/verify-contract" PYTHONPATH="$(CURDIR)/tests" \
	$(PYTHON) -m unittest \
		subagents.Messaging \
		subagents.WorkerLimit \
		subagents.AgentTests.test_child_inherits_pending_mcp_without_opening_another_server \
		subagents.AgentTests.test_shutdown_cancels_unanswered_question \
		terminal.TerminalTests.test_stdio_server_logs_cannot_write_over_the_editor \
		agent_prompts.Prompts.test_staggered_forks_include_completed_receipts_and_only_one_pending_call \
		background.Background.test_session_reset_and_eof_reap_groups \
		background.Background.test_stopping_a_compound_command_drains_descendant_cleanup \
		codemode.CodeMode.test_timeout_cancels_script_and_nested_command \
		intercom.Intercom.test_busy_queue_and_interrupt_hold \
		intercom.Intercom.test_session_replacement_shares_only_the_publisher_identity \
		mcp.McpTests.test_noisy_server_is_silent_on_success_and_keeps_a_bounded_failure_tail \
		mcp.McpTests.test_reconnect_after_pipe_failure_without_replaying_the_failed_call \
		mcp.McpTests.test_abort_during_direct_and_deferred_handshakes \
		questionnaires.Questions.test_dismiss_custom_then_cancel

test-optimized: optimized build/verify-contract examples
	VAMPYRE_TEST_BINARY="$(CURDIR)/build/.optimized/vamp" VAMPYRE_BENCH_DRIVER="$(CURDIR)/build/.optimized/bench-native" \
	$(PYTHON) bench/checks.py
	VAMPYRE_TEST_BINARY="$(CURDIR)/build/.optimized/vamp" VAMPYRE_BENCH_DRIVER="$(CURDIR)/build/.optimized/bench-native" \
	$(PYTHON) bench/probes/checks.py
	VAMPYRE_TEST_BINARY="$(CURDIR)/build/.optimized/vamp" VAMPYRE_CONTRACT_CHECK="$(CURDIR)/build/verify-contract" \
	$(PYTHON) -m unittest discover -s tests -p '*.py'

install-optimized: optimized
	./scripts/install.sh "$(DESTDIR)" "$(PREFIX)" build/.optimized

worker:
	./scripts/build-runtime.sh

dev: verify-bindings deps worker
	"$(BLOOD)" build --dev

.PHONY: compose check-plugins verify-bindings

compose:
	$(PYTHON) scripts/compose.py

verify-bindings:
	$(PYTHON) scripts/compose.py --check

check-plugins: deps verify-bindings
	$(PYTHON) -B scripts/check-plugins.py

check: verify-bindings deps worker
	"$(BLOOD)" check
	"$(BLOOD)" lint
	./scripts/build-runtime.sh --check

unit: bench-build
	"$(BLOOD)" test
	$(PYTHON) bench/checks.py
	$(PYTHON) bench/probes/checks.py
	$(PYTHON) bench/probes/retention.py --driver build/bench-native --quick --no-heap --out build/retention-smoke.json

build/verify-contract: $(shell find src -name '*.blood') bench/contracts.blood bench/footer.blood bench/activity.blood bench/editor.blood package.blood package.lock
	mkdir -p build
	"$(BLOOD)" build vampyre.verify.main -o $@

VAMPYRE_COSMIC_REFERENCE_DIR ?= $(abspath ../cosmic-pi)

check-cosmic: release build/verify-contract
	@test -x "$(VAMPYRE_REFERENCE_BINARY)" || { echo "Set VAMPYRE_REFERENCE_BINARY to the absolute path of Pi 1.12.0"; exit 2; }
	VAMPYRE_REFERENCE_BINARY="$(VAMPYRE_REFERENCE_BINARY)" VAMPYRE_COSMIC_REFERENCE_DIR="$(VAMPYRE_COSMIC_REFERENCE_DIR)" \
	VAMPYRE_CONTRACT_CHECK="$(CURDIR)/build/verify-contract" $(PYTHON) -m unittest discover -s tests -p '*.py' -k cosmic

integration: release build/verify-contract examples
	VAMPYRE_CONTRACT_CHECK="$(CURDIR)/build/verify-contract" $(PYTHON) -m unittest discover -s tests -p '*.py'

examples: deps
	mkdir -p build
	"$(BLOOD)" build vampyre.example.main -o build/chat
	"$(BLOOD)" build vampyre.example.editor.main -o build/editor
	"$(BLOOD)" build vampyre.example.session.main -o build/session
	"$(BLOOD)" build vampyre.example.rpc.main -o build/rpc

test: check check-plugins unit integration

install: release
	./scripts/install.sh "$(DESTDIR)" "$(PREFIX)"

bench-build: release
	mkdir -p build
	"$(BLOOD)" build vampyre.main --release -o build/bench-native

bench-quick: bench-build
	$(PYTHON) bench/run.py --suite startup admission delivery --repeat 3 --sizes 1 8 32 --out build/quick.json
	$(PYTHON) bench/compare.py build/quick.json --baseline bench/baselines/quiet-original-m4.json

bench: bench-build
	$(PYTHON) bench/run.py --suite all --repeat 5 --idle 5 --out build/results.json
	$(PYTHON) bench/compare.py build/results.json --baseline bench/baselines/quiet-original-m4.json

# Release benchmarks run sequentially. Keep the interactive driver and the
# installed entry point paired with the same training manifest.
BENCH_RESULTS ?= build/moonshot
BENCH_REPEAT ?= 3
BENCH_IDLE ?= 5
BENCH_BIN := $(CURDIR)/build/.optimized
BENCH_HEAP = $(if $(filter Darwin,$(shell uname -s)),--heap,)
BENCH_PAIR = --vamp "$(BENCH_BIN)/vamp" --driver "$(BENCH_BIN)/bench-native" --require-quiet

# The baseline is the release build before performance work. Put the core
# file last here so it wins for overlapping metrics, e.g. the zero-stream UI.
BENCH_PRIOR = bench/baselines/quiet-original-relink-m4.json bench/baselines/quiet-original-endurance-m4.json \
	bench/baselines/quiet-original-128-m4.json bench/baselines/quiet-original-m4.json
BENCH_COMPARE = $(PYTHON) bench/compare.py "$(BENCH_RESULTS)/core.json" --require-quiet \
	--build "$(BENCH_RESULTS)/build.json" --baseline $(BENCH_PRIOR) \
	--include "$(BENCH_RESULTS)/scale.json" "$(BENCH_RESULTS)/endurance.json" "$(BENCH_RESULTS)/relink.json"

.PHONY: bench-moonshot bench-reference bench-idle-day bench-scorecard

bench-moonshot: optimized
	mkdir -p "$(BENCH_RESULTS)"
	cp "$(BENCH_BIN)/build.json" "$(BENCH_RESULTS)/build.json"
	$(PYTHON) bench/run.py $(BENCH_PAIR) --suite all --repeat $(BENCH_REPEAT) --idle $(BENCH_IDLE) \
		$(BENCH_HEAP) --out "$(BENCH_RESULTS)/core.json"
	$(PYTHON) bench/run.py $(BENCH_PAIR) --suite admission tui --sizes 128 --repeat $(BENCH_REPEAT) \
		--out "$(BENCH_RESULTS)/scale.json"
	$(PYTHON) bench/endurance.py $(BENCH_PAIR) --suite all --repeat $(BENCH_REPEAT) \
		--out "$(BENCH_RESULTS)/endurance.json"
	$(PYTHON) bench/relink.py --require-quiet --repeat 5 --profile "$(BENCH_BIN)/vamp.profdata" \
		--out "$(BENCH_RESULTS)/relink.json"
	$(BENCH_COMPARE) --markdown > "$(BENCH_RESULTS)/scorecard.md"
	$(BENCH_COMPARE) --all --json > "$(BENCH_RESULTS)/metrics.json"

# Read existing results only. Never retrain or launch another idle test here.
bench-scorecard:
	@set -eu; dir="$(BENCH_RESULTS)"; \
	trap 'rm -f "$$dir/complete.md.tmp" "$$dir/complete.json.tmp"' EXIT; \
	$(BENCH_COMPARE) "$$dir/idle-day.json" --require-complete --markdown > "$$dir/complete.md.tmp"; \
	$(BENCH_COMPARE) "$$dir/idle-day.json" --require-complete --all --json > "$$dir/complete.json.tmp"; \
	mv "$$dir/complete.md.tmp" "$$dir/complete.md"; \
	mv "$$dir/complete.json.tmp" "$$dir/complete.json"

bench-reference: optimized
	@test -x "$(VAMPYRE_REFERENCE_BINARY)" || { echo "Set VAMPYRE_REFERENCE_BINARY to the absolute path of Pi 1.12.0"; exit 2; }
	$(PYTHON) bench/run.py $(BENCH_PAIR) --cases vamp pi cosmic --pi "$(VAMPYRE_REFERENCE_BINARY)" \
		--cosmic "$(VAMPYRE_COSMIC_REFERENCE_DIR)" --suite startup admission tui ui-memory large \
		--sizes 1 4 8 --strokes 48 --idle $(BENCH_IDLE) --repeat $(BENCH_REPEAT) \
		--out "$(BENCH_RESULTS)/comparison.json"

bench-idle-day: optimized
	$(PYTHON) bench/endurance.py $(BENCH_PAIR) --suite soak --interval 300 --out "$(BENCH_RESULTS)/idle-day.json"
